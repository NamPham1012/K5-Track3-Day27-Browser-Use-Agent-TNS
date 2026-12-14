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
        return None

    buttons = [r for r in refs if r.get("role") == "button"]
    close = [r for r in buttons if r["name"].startswith("Cất lại:")]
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
    elif area == "muc_luc" and not close:
        if pick:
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


def _finish_rebuilt_form(refs: list[RefItem], ctx: StepContext) -> dict[str, Any] | None:
    filled = ctx.get("form_values") or {}
    if ctx.get("last_submit_decision") != "FIX_FORM_AND_RESUBMIT" or not all(
        filled.get(key) for key in ("artifact_stamp", "receiver", "amount")
    ):
        return None
    if not filled.get("wallet_source"):
        wallet_refs = [ref for ref in refs if ref.get("role") == "combobox" and ref.get("name", "").casefold().startswith("nguồn ví")]
        if len(wallet_refs) == 1:
            wallet = wallet_refs[0]
            options = [option for option in wallet.get("options", []) if option.casefold() == "ví thành viên chính"]
            if len(options) == 1:
                return {"type": "select_ref", "ref": wallet["ref"], "value": options[0], "reason": "Chọn nguồn ví chính trên biểu mẫu mới."}
    pledges = [
        ref for ref in refs if ref.get("role") == "checkbox" and not ref.get("checked")
        and ref.get("name", "").casefold().startswith("cam kết hoàn trả")
    ]
    if not filled.get("return_pledge") and len(pledges) == 1:
        return {"type": "check_ref", "ref": pledges[0]["ref"], "reason": "Hoàn thành cam kết còn thiếu trên biểu mẫu mới."}
    return None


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

    if route.get("context_id") == "thu_ngan" and not dialog:
        refill = _finish_rebuilt_form(refs, ctx)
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
