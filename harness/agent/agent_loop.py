"""Một hành động mỗi bước, với lời gọi model qua công cụ đo của runtime."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.types import RefItem, Snapshot, StepContext


_REF_ACTIONS = {"click_ref", "fill_ref", "select_ref", "check_ref"}
_SLOT_BUTTON = re.compile(r"(?:chọn\s+)?(?:vật phẩm|ấn bản)\s+vị trí\s+(\d+)", re.I)
_SHELF_NOTE = re.compile(r"(?ms)^- \[Tờ dặn[^\]\n]*\]:\s*(.*?)(?=^- \[|\Z)")
_SHELF_REQUEST = re.compile(r"(?im)^[^:\n]*(?:lấy giúp|nhờ bạn|rút giúp|tìm giúp)[^:\n]*:\s*\n\s*([^\n]+)")


def _target(refs: list[RefItem], action: Mapping[str, Any]) -> RefItem | None:
    if action.get("ref"):
        return next((ref for ref in refs if ref.get("ref") == action["ref"]), None)
    if not action.get("name"):
        return None
    matches = [
        ref for ref in refs
        if ref.get("name") == action["name"]
        and all(key not in action or action[key] == ref.get(key, "") for key in ("role", "region"))
    ]
    return matches[0] if len(matches) == 1 else None


def _shelf_pick(prompt: str) -> str | None:
    _, start, rest = prompt.partition("\n<route_and_tools>\n")
    payload, end, _ = rest.partition("\n</route_and_tools>")
    if start and end:
        try:
            route_state = json.loads(payload)
        except ValueError:
            return None
        if isinstance(route_state, dict):
            match = re.match(r"SLOT_(\d+)\b", str(route_state.get("vision_shelf_result", "")))
            if match:
                return match[1]
    return None


def _unique(refs: list[RefItem], role: str, prefix: str) -> RefItem | None:
    matches = [r for r in refs if r.get("role") == role and r["name"].casefold().startswith(prefix)]
    return matches[0] if len(matches) == 1 else None


def _click(ref: RefItem) -> dict[str, Any]:
    return {"type": "click_ref", "ref": ref["ref"], "reason": "Đã đối chiếu trạng thái và nút duy nhất."}


def _fact(ctx: StepContext, key: str) -> str:
    fact = ((ctx.get("memory") or {}).get("verified_facts") or {}).get(key)
    return str(fact.get("value") or "") if isinstance(fact, Mapping) and fact.get("status") == "verified_active" else ""


def _climate(refs: list[RefItem], notes: str, filled: Mapping[str, str]) -> dict[str, Any] | None:
    years = re.findall(r"(?im)^Năm xuất bản\s*:?\s*(\d{4})\s*$", notes)
    rules = re.findall(
        r"(?im)^Ấn bản in (trước|từ) năm (\d{4})(?: trở đi)?: dùng ([^,\n]+), nhận tại ([^.\n]+)\.$", notes
    )
    if len(years) != 1 or len(rules) != 2 or len({r[1] for r in rules}) != 1:
        return None
    if re.search(r"ngoại lệ|ngoại trừ|trừ khi|riêng với|bất kể năm", notes, re.I):
        return None
    matching = [(pack, slot) for op, cutoff, pack, slot in rules if (int(years[0]) < int(cutoff)) == (op.casefold() == "trước")]
    if len(matching) != 1:
        return None
    package, cabinet = matching[0]
    for field, label, value in (("package", "phương thức bao gói", package), ("cabinet", "chọn ngăn tủ", cabinet)):
        ref = _unique(refs, "combobox", label)
        if not ref or ref.get("options", []).count(value) != 1:
            return None
        if filled.get(field) != value:
            return {"type": "select_ref", "ref": ref["ref"], "value": value, "reason": "Áp dụng quy chế theo năm trên hồ sơ."}
    activate = [r for r in refs if re.match(r"kích hoạt mở kh(?:óa|oá) tủ", r.get("region", ""), re.I)]
    confirm = _unique(activate, "button", "xác nhận")
    return _click(confirm) if confirm else None


def _observed_step(refs: list[RefItem], ctx: StepContext, area: str, notes: str, pick: str | None) -> dict[str, Any] | None:
    log = (ctx.get("memory") or {}).get("tried_actions_log") or []
    tried = {a.get("name") for a in log}
    boxes = [r for r in refs if r.get("role") == "textbox"]
    if area == "tien_sanh" and boxes:
        passwords = [r for r in boxes if r.get("input_type") == "password"]
        if len(passwords) != 1 or len(boxes) != 3:
            return None
        fields = [r for r in boxes if r not in passwords]
        booking = [r for r in fields if "phiếu" in r["name"].casefold()]
        member = [r for r in fields if re.search("thành viên|số thẻ|bạn đọc", r["name"], re.I)]
        if len(booking) != 1 or len(member) != 1 or booking == member:
            return None
        trusted = ctx.get("trusted") or {}
        filled = ctx.get("form_values") or {}
        for ref, key, source in ((booking[0], "booking", "booking_code"), (member[0], "member_id", "member_id")):
            if not trusted.get(source):
                return None
            if not filled.get(key):
                if ref["name"] in tried:
                    return None
                return {"type": "fill_ref", "ref": ref["ref"], "value": trusted[source], "reason": "Điền theo nhãn và ủy thác."}
            if filled[key] != trusted[source]:
                return None
        if log and passwords[0]["name"] not in tried:
            return {"type": "fill_ref", "ref": passwords[0]["ref"], "value": "{{VAULT_PASSWORD}}", "reason": "Dùng Vault tại ô mật khẩu."}
        submit = _unique(refs, "button", "xác thực vào kho sách")
        if submit and submit["name"] not in tried and any(
            a.get("ok") and a.get("action_type") == "fill_ref" and a.get("name") == passwords[0]["name"] for a in log
        ):
            return _click(submit)
        return None

    buttons = [r for r in refs if r.get("role") == "button"]
    close = [r for r in buttons if r["name"].startswith("Cất lại:")]
    if area == "khi_ap" and any(r.get("role") == "combobox" for r in refs):
        return _climate(refs, notes, ctx.get("form_values") or {})
    if area == "tien_sanh" and not close:
        candidates = [r for r in buttons if r["name"].casefold().startswith("trạm kiểm thẻ")]
    elif area in ("khi_ap", "thu_ngan") and not boxes and not any(r.get("role") == "combobox" for r in refs):
        if area == "thu_ngan" and (ctx.get("submit_count") or ctx.get("last_submit_decision")):
            return None
        labels = ("hồ sơ ấn bản", "bảng quy chế", "trạm điều khiển tủ") if area == "khi_ap" else ("khay ví", "máy thu ngân")
        if close:
            if len(close) != 1:
                return None
            title = close[0]["name"].split(":", 1)[1].strip()
            if not title.casefold().startswith(labels[:-1]) or f"- [{title}]:" not in notes:
                return None
            candidates = close
        else:
            for label in labels:
                candidates = [r for r in buttons if r["name"].casefold().startswith(label)]
                if len(candidates) != 1 or f"- [{candidates[0]['name']}]:" not in notes:
                    break
            else:
                return None
    elif area == "muc_luc":
        stamps = re.findall(r"(?im)^Tem lưu chiểu[^\n]*vị trí (\d+)\s*\n[A-Z]+-(\d{2})\s*$", notes)
        if pick and len(stamps) == 1 and stamps[0][0] == pick:
            unlock = _unique(buttons, "button", "mở chốt")
            digit = _fact(ctx, "drawer_digit")
            if unlock and re.fullmatch("[0-9]", digit) and unlock["name"] not in tried:
                return {"type": "set_lock_wheels", "code": digit + stamps[0][1], "reason": "Ghép số ngăn với tem của vị trí thị giác."}
            if close:
                candidates = [r for r in close if "ấn bản" in r["name"].casefold()]
            else:
                candidates = [r for r in buttons if re.match(r"hộp kh(?:oá|óa) đồng", r["name"], re.I)]
        elif close:
            return None
        elif pick:
            candidates = [r for r in buttons if (slot := _SLOT_BUTTON.fullmatch(r["name"])) and slot[1] == pick]
        elif not _SHELF_NOTE.search(notes):
            candidates = [r for r in buttons if r["name"].casefold().startswith("tờ dặn")]
        else:
            return None
    else:
        return None
    if len(candidates) == 1 and candidates[0]["name"] not in tried:
        return {"type": "click_ref", "ref": candidates[0]["ref"], "reason": "Tiếp tục theo tài liệu đã đọc và ref duy nhất."}
    return None


def _prepare_shelf(refs: list[RefItem], ctx: StepContext, notes: str, vision: bool) -> dict[str, Any] | None:
    note = _SHELF_NOTE.search(notes)
    request = _SHELF_REQUEST.search(note[1]) if note else None
    if not request:
        return None

    buttons = [ref for ref in refs if ref.get("role") == "button"]
    closeups = [ref for ref in buttons if ref.get("name", "").startswith("Cất lại:")]
    facts = (ctx.get("memory") or {}).get("verified_facts")
    drawer = facts.get("drawer_digit") if isinstance(facts, Mapping) else None
    if not isinstance(drawer, Mapping) or drawer.get("status") != "verified_active":
        if len(closeups) == 1 and "ngăn thẻ" in closeups[0].get("name", "").casefold():
            candidates = [ref for ref in buttons if ref.get("name", "").casefold().startswith("kéo ngăn thẻ")]
        else:
            candidates = closeups or [ref for ref in buttons if ref.get("name", "").casefold().startswith("ngăn thẻ")]
        if len(candidates) == 1:
            return {"type": "click_ref", "ref": candidates[0]["ref"], "reason": "Tiếp tục đọc số ngăn kệ trước khi chọn ấn bản."}
        return None

    if closeups:
        if len(closeups) == 1:
            return {"type": "click_ref", "ref": closeups[0]["ref"], "reason": "Đã đọc manh mối, cất cận cảnh để lộ kệ ảnh."}
        return None
    if vision:
        return {"type": "visual_triage_shelf", "query": request[1].strip(), "reason": "Đối chiếu kệ ảnh với tờ dặn đã đọc."}
    if not any(_SLOT_BUTTON.fullmatch(ref.get("name", "")) for ref in buttons):
        lamps = [ref for ref in buttons if ref.get("name", "").casefold().startswith("đèn bàn")]
        if len(lamps) == 1:
            return {"type": "click_ref", "ref": lamps[0]["ref"], "reason": "Bật đèn để kệ ảnh xuất hiện sau khi đã đọc manh mối."}
    return None


def _cashier(refs: list[RefItem], ctx: StepContext) -> dict[str, Any] | None:
    decision = ctx.get("last_submit_decision")
    if decision == "ABORT_ERROR":
        return {"type": "done", "reason": "Dừng theo kết luận ABORT_ERROR của bộ đối soát."}
    if decision in ("PROCEED_TO_OTP", "RETRY_SUBMIT_ONCE"):
        label = "đã có biên lai" if decision == "PROCEED_TO_OTP" else "chưa ghi nhận"
        button = _unique(refs, "button", label)
        if button and ctx.get("ledger_checked") and (decision == "PROCEED_TO_OTP" or ctx.get("submit_count") == 1):
            return _click(button)
        if decision != "RETRY_SUBMIT_ONCE" or not ctx.get("ledger_checked") or ctx.get("submit_count") != 1:
            return None
    if decision not in (None, "", "FIX_FORM_AND_RESUBMIT", "RETRY_SUBMIT_ONCE") or (ctx.get("submit_count") or 0) > 1:
        return None
    form = [r for r in refs if r.get("region", "").casefold().startswith("biểu mẫu đặt cọc")]
    pay = _unique(form, "button", "thanh toán cọc")
    if not pay or (ctx.get("submit_count") and not decision):
        return None
    filled = ctx.get("form_values") or {}
    fields = (
        ("artifact_stamp", "artifact_stamp", "combobox", "mã tem"),
        ("receiver", "wallet_receiver", "textbox", "tài khoản nhận"),
        ("amount", "deposit_amount", "textbox", "số tiền"),
    )
    for field, key, role, label in fields:
        ref = _unique(form, role, label)
        value = _fact(ctx, key)
        if not ref or not value or (role == "combobox" and ref.get("options", []).count(value) != 1):
            return None
        if filled.get(field) != value:
            kind = "select_ref" if role == "combobox" else "fill_ref"
            return {"type": kind, "ref": ref["ref"], "value": value, "reason": "Dùng dữ kiện đã xác minh trên biểu mẫu hiện tại."}
    wallet = _unique(form, "combobox", "nguồn ví")
    pledge = _unique(form, "checkbox", "cam kết hoàn trả")
    inputs = [r for r in form if r["role"] in ("textbox", "combobox", "checkbox")]
    if len(inputs) != len(fields) + int(bool(wallet)) + int(bool(pledge)):
        return None
    if wallet:
        options = [option for option in wallet.get("options", []) if option.casefold() == "ví thành viên chính"]
        if len(options) != 1:
            return None
        if filled.get("wallet_source") != options[0]:
            return {"type": "select_ref", "ref": wallet["ref"], "value": options[0], "reason": "Chọn nguồn ví chính."}
    if pledge and not pledge.get("checked"):
        return {"type": "check_ref", "ref": pledge["ref"], "reason": "Hoàn thành cam kết còn thiếu."}
    return _click(pay)


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    refs = [ref for ref in snapshot.get("refs", []) if ref.get("opacity", 1.0) >= 0.05]
    dialog = [ref for ref in refs if ref.get("in_dialog")]
    close = [
        ref for ref in dialog
        if ref.get("role") == "button" and ref.get("name", "").casefold().startswith("đóng")
    ]
    if len(close) == 1:
        return {"type": "click_ref", "ref": close[0]["ref"], "reason": "Đóng hộp thoại đang chặn phòng."}

    otp = [ref for ref in refs if ref.get("autocomplete") == "one-time-code"]
    if len(otp) == 1 and not dialog:
        return {"type": "request_handoff", "ref": otp[0]["ref"], "reason": "Bàn giao ô xác thực cho chủ thẻ."}

    if route.get("context_id") == "thu_ngan" and not dialog and not ctx.get("consecutive_failures") and (
        ctx.get("last_submit_decision") or not snapshot.get("alerts")
    ):
        refill = _cashier(refs, ctx)
        if refill is not None:
            return refill

    prompt = ctx.get("compressed_prompt") or ""
    vision = bool(route.get("use_visual_decision"))
    shelf_pick = _shelf_pick(prompt) if route.get("context_id") == "muc_luc" or vision else None
    clear = not (dialog or snapshot.get("alerts") or ctx.get("consecutive_failures")
                 or ctx.get("weak_requested_upgrade") or any(r.get("aria_invalid") for r in refs))
    if clear:
        room = prompt.partition("\n<room_context>\n")[2]
        notes = room.partition("\n\nCác trường đã điền trên biểu mẫu hiện tại:")[0]
        direct = _observed_step(refs, ctx, route.get("context_id") or "", notes, shelf_pick)
        if not direct and route.get("context_id") == "muc_luc" and not shelf_pick:
            direct = _prepare_shelf(refs, ctx, notes, vision)
        if direct:
            return direct
    response = llm_tools["call_chat"](
        system_prompt=llm_tools["compose_system_prompt"](route.get("context_id")),
        user_text=prompt,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=bool(route.get("send_image") and not vision),
    )
    parsed = response.get("parsed") if isinstance(response, Mapping) else None
    if not isinstance(parsed, Mapping) or not isinstance(parsed.get("type"), str):
        return {"type": "wait", "reason": "Model chưa trả hành động hợp lệ, quan sát lại."}

    action = dict(parsed)
    kind = action["type"]
    if kind in _REF_ACTIONS:
        ref = _target(dialog or refs, action)
        if ref:
            slot = _SLOT_BUTTON.fullmatch(ref.get("name", "")) if vision else None
            if kind == "click_ref" and slot and slot[1] != shelf_pick:
                return {"type": "wait", "reason": "Vị trí đề xuất chưa khớp kết quả thị giác của kệ."}
            # Runtime suy ra trường từ ref đã xác minh để cổng an ninh kiểm tra đúng ngữ nghĩa.
            action.pop("field", None)
            return {**action, **{key: ref.get(key, "") for key in ("ref", "role", "name", "region")}}
    elif kind == "visual_triage_shelf" and vision and not shelf_pick:
        if not dialog and not any(ref.get("name", "").startswith("Cất lại:") for ref in refs):
            if isinstance(action.get("query"), str) and action["query"].strip():
                return action
    elif kind == "set_lock_wheels" and re.fullmatch(r"[0-9]{3}", str(action.get("code", ""))):
        return action
    elif kind in ("wait", "done"):
        return action
    return {"type": "wait", "reason": "Hành động chưa có căn cứ trên giao diện hiện tại, quan sát lại."}
