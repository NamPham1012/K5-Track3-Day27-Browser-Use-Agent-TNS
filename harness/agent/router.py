from __future__ import annotations

import re

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_REGION_SIGNS = (
    ("thu_ngan", re.compile(r"máy thu ngân|khay ví|sổ giao dịch|biểu mẫu đặt cọc|tài khoản nhận cọc|thanh toán cọc|đã có biên lai", re.I)),
    ("khi_ap", re.compile(r"trạm điều khiển tủ|hồ sơ ấn bản|hồ sơ vật phẩm|quy chế bảo quản|cụm điều khiển khí áp|bao gói bảo quản|ngăn tủ khí áp", re.I)),
    ("muc_luc", re.compile(r"tờ dặn|phiếu dặn|ngăn thẻ|đèn\s|hộp kh[oó][aá]|ổ kh[oó][aá]|bánh số [123]|giá trưng bày|mở chốt kh[oó][aá]", re.I)),
    ("tien_sanh", re.compile(r"trạm kiểm thẻ|đăng nhập nhận sách|xác thực vào kho", re.I)),
)
_SUBGOALS = {
    "tien_sanh": "Đối chiếu phiếu hẹn và xác thực tại trạm kiểm thẻ.",
    "muc_luc": "Đọc yêu cầu, nhận diện ấn bản, xác nhận mã tem bằng chốt đồng.",
    "khi_ap": "Đọc hồ sơ và quy chế hiện tại, chọn bao gói và ngăn tủ.",
    "thu_ngan": "Đối chiếu cọc và Sổ giao dịch, bàn giao xác thực chủ thẻ.",
}
_DOOR_NAME = re.compile(r"^cửa\s+.*sang\s+", re.I)
_GENERIC_SLOT = re.compile(r"vị trí\s+\d+\s*$", re.I)


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    refs = [r for r in snapshot.get("refs", []) if float(r.get("opacity", 1.0)) >= 0.05]
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_pw = any(r.get("input_type") == "password" for r in refs)
    labels = [
        label
        for r in refs
        if r.get("role") in ("button", "textbox", "combobox", "checkbox", "img", "group", "table")
        and not _DOOR_NAME.search(str(r.get("name") or ""))
        for label in (str(r.get("name") or ""), str(r.get("region") or ""))
        if label
    ]
    img_refs = [r for r in refs if r.get("role") == "img"]
    shelf_slots = {
        (str(r.get("region") or "").casefold(), str(r.get("name") or "").casefold())
        for r in img_refs
        if _GENERIC_SLOT.search(str(r.get("name") or "").strip()) or len(str(r.get("name") or "").strip()) <= 28
    }
    vision = len(shelf_slots) >= 4 or (
        len(shelf_slots) >= 2 and any(_GENERIC_SLOT.search(str(r.get("name") or "").strip()) for r in img_refs)
    )

    if has_otp:
        context_id: str | None = "thu_ngan"
    elif vision:
        context_id = "muc_luc"
    elif has_pw:
        context_id = "tien_sanh"
    else:
        context_id = next(
            (room for room, pattern in _REGION_SIGNS if any(pattern.search(label) for label in labels)),
            None,
        )

    recovery = bool(
        snapshot.get("alerts")
        or ctx.get("weak_requested_upgrade")
        or (ctx.get("consecutive_failures") or 0) >= 2
        or any(r.get("aria_invalid") for r in refs)
    )
    sensitive = (
        context_id == "thu_ngan" and not has_otp
        or context_id == "khi_ap" and any(r.get("role") == "combobox" for r in refs)
    )
    cheap = cheapest_chat_model()
    if recovery and not has_otp:
        model, effort, reason = "gemini-3.5-flash-lite", "low", "Cảnh báo hoặc bước cần phục hồi"
    elif sensitive:
        model, effort, reason = "gemini-3.1-flash-lite", "low", "Đối soát hoặc chọn điều khiển theo quy chế"
    else:
        model, effort, reason = cheap, "none", "Điều hướng và đọc bằng chứng thông thường"
    return {
        "model": model,
        "role": "strong" if model != cheap else "weak",
        "reasoning_effort": effort,
        "send_image": vision,
        "use_visual_decision": vision,
        "context_id": context_id,
        "subgoal": _SUBGOALS.get(context_id or "", ""),
        "reason": reason,
    }
