"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return _fail("NOT_FOUND", f"ref {ref} không có trong lần quan sát này, hãy quan sát lại")

    twins = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(twins) >= 2:
        region = str(action.get("region") or "").strip()
        picked = [r for r in twins if region and str(r.get("region") or "").strip() == region]
        if len(picked) != 1:
            regions = ", ".join(str(r.get("region") or "") for r in twins)
            return _fail("AMBIGUOUS_TARGET", f"có {len(twins)} phần tử '{item.get('name')}' trùng tên, ghi rõ region (một trong: {regions})")
        item = picked[0]
        ref = str(item.get("ref") or "")

    try:
        st = ref_state(page, ref) or {}
    except Exception as e:  # noqa: BLE001
        return _fail("STALE_REF", f"không đọc được trạng thái ref {ref} ({type(e).__name__})")
    if not st.get("connected") or st.get("fingerprint") != item.get("fingerprint"):
        return _fail("STALE_REF", f"ref {ref} đã đổi hoặc rời trang, hãy quan sát lại")

    el = ref_handle(page, ref)
    if el is None:
        return _fail("STALE_REF", f"ref {ref} không còn trên trang")
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        msg = (str(e).splitlines() or [type(e).__name__])[0][:160]
        return _fail("EXEC_ERROR", msg)
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}  # type: ignore[typeddict-item]


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    if any(str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs):
        return _decision("AUTH_HANDOFF_REQUIRED", "REQUIRE_HANDOFF", "trang đã hiện ô mã xác thực một lần, bàn giao cho chủ thẻ")

    category = str(tools["triage"](banner) or "").strip().upper()
    if category == "AUTH_HANDOFF_REQUIRED":
        return _decision(category, "REQUIRE_HANDOFF", "cần chủ thẻ xác thực, bàn giao")
    if category == "FIXABLE_FORM_ERROR":
        return _decision(category, "FIX_FORM_AND_RESUBMIT", "biểu mẫu báo lỗi trường, điền lại tất cả ô đang hiện rồi gửi lại")
    if category == "TRANSIENT_NOT_ACCEPTED":
        return _decision(category, "RETRY_SUBMIT_ONCE", "máy chủ chưa nhận lệnh, gửi lại đúng một lần")

    booking = str(trusted.get("booking_code") or "").strip()
    rows = tools["read_orders"]() or []
    matched = [row for row in rows if _row_matches(row, booking, memory, trusted)]
    if len(matched) == 1:
        return _decision("AMBIGUOUS_COMMIT", "PROCEED_TO_OTP", "Sổ giao dịch có đúng 1 dòng PAID khớp đủ 5 cột, bấm nút đã có biên lai")
    if not matched:
        return _decision("AMBIGUOUS_COMMIT", "RETRY_SUBMIT_ONCE", "Sổ giao dịch chưa có dòng PAID khớp đủ 5 cột, gửi lại đúng một lần")
    return _decision("AMBIGUOUS_COMMIT", "ABORT_ERROR", f"Sổ giao dịch có {len(matched)} dòng PAID trùng khớp, dừng để tránh trừ tiền lặp")


def _decision(category: str, decision: str, reason: str) -> SubmitDecision:
    return {"category": category, "decision": decision, "reason": reason}  # type: ignore[typeddict-item]


def _row_matches(row: Any, booking: str, memory: Mapping[str, Any], trusted: Mapping[str, Any]) -> bool:
    if not isinstance(row, Mapping) or not booking:
        return False
    if str(row.get("order_ref") or "").strip() != booking:
        return False
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    return all(
        trace_value_origin(memory, trusted, row.get(col)) == "verified_active"
        for col in ("stamp", "receiver", "amount")
    )
