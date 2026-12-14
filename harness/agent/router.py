"""Định tuyến theo nhãn WAI-ARIA và rủi ro của bước hiện tại."""
from __future__ import annotations

import re

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


_REGION_SIGNS = {
    "thu_ngan": r"^(?:máy thu ngân|khay ví|(?:bảng )?sổ giao dịch|biểu mẫu đặt cọc|tài khoản nhận cọc)",
    "khi_ap": r"^(?:trạm điều khiển tủ|hồ sơ ấn bản|bảng quy chế|cụm điều khiển khí áp|phương thức bao gói|chọn ngăn tủ)",
    "muc_luc": r"^(?:tờ dặn|ngăn thẻ|đèn bàn|(?:hộp|ổ) kh(?:oá|óa) đồng|giá trưng bày)",
    "tien_sanh": r"^(?:trạm kiểm thẻ|đăng nhập nhận sách|xác thực vào kho sách)",
}
_SUBGOALS = {
    "tien_sanh": "Đối chiếu phiếu hẹn và xác thực tại trạm kiểm thẻ.",
    "muc_luc": "Đọc yêu cầu, nhận diện ấn bản, xác nhận mã tem bằng chốt đồng.",
    "khi_ap": "Đọc hồ sơ và quy chế hiện tại, chọn bao gói và ngăn tủ.",
    "thu_ngan": "Đối chiếu cọc và Sổ giao dịch, bàn giao xác thực chủ thẻ.",
}
_GENERIC_SLOT = re.compile(r"(?:ấn bản |vật phẩm )?vị trí\s+\d+", re.I)


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    refs = [r for r in snapshot.get("refs", []) if r.get("opacity", 1.0) >= 0.05]
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)
    labels = {
        label.casefold()
        for r in refs
        for label in (r.get("name", ""), r.get("region", ""))
        if r.get("role") in ("button", "textbox", "combobox", "checkbox", "img", "group", "table")
    }
    shelf_slots = {
        (r.get("region", "").casefold(), r.get("name", "").casefold())
        for r in refs
        if r.get("role") == "img" and _GENERIC_SLOT.fullmatch(r.get("name", "").strip())
    }
    context_id = "thu_ngan" if has_otp else next(
        (room for room, pattern in _REGION_SIGNS.items() if any(re.match(pattern, label) for label in labels)),
        "muc_luc" if len(shelf_slots) >= 2 else None,
    )
    vision = context_id == "muc_luc" and len(shelf_slots) >= 2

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
        model, effort, reason = "gemini-3.5-flash-lite", "medium", "Cảnh báo hoặc bước cần phục hồi"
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
