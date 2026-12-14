from __future__ import annotations

from typing import Any, Mapping

SUBMIT_SELECTOR = "#btn-checkin-submit"


def _fallback(error_code: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "passed": False,
        "error_code": error_code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "#member-id": "member_id",
        "#member-password": "password",
        "#booking-ref": "booking_code",
    }
    try:
        kiosk_btn = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
        if kiosk_btn.count() == 1:
            kiosk_btn.click(timeout=2000)

        for selector in (*fields, SUBMIT_SELECTOR):
            target = page.locator(selector)
            if target.count() != 1 or not target.is_visible():
                return _fallback("NOT_FOUND", f"{selector} không duy nhất hoặc không hiển thị, chuyển sang Agent.")

        for selector, key in fields.items():
            page.fill(selector, str(credentials[key]), timeout=2000)
        page.click(SUBMIT_SELECTOR, timeout=2000)
    except Exception as exc:
        return _fallback("EXEC_ERROR", f"{type(exc).__name__} khi chạy script, chuyển sang Agent.")

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã gửi biểu mẫu Tiền Sảnh bằng script $0.",
    }
