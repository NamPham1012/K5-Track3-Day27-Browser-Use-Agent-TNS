from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.types import RefItem, Snapshot, StepContext

_REF_ACTIONS = {"click_ref", "fill_ref", "select_ref", "check_ref"}
_SLOT_BUTTON = re.compile(r"vị trí\s+(\d+)\s*$", re.I)
_NOTE_BLOCK = re.compile(r"(?ms)^- \[([^\]]+)\]:\s*(.*?)(?=^- \[|\Z)")
_SHELF_REQUEST = re.compile(r"(?im)(?:lấy giúp|nhờ bạn|rút giúp|tìm giúp)[^\n:]*:\s*\n*\s*([^\n]+)")
_STAMP_RE = re.compile(r"\bLC-(\d{2,})\b")
_WHEEL_RE = re.compile(r'"Bánh số [123]": "?(\d)')
_YEAR_RE = re.compile(r"năm xuất bản\s*:?\s*(\d{4})", re.I)
_RULE_OLD_RE = re.compile(r"trước năm\s+(\d{4})\s*:\s*dùng\s+(.+?),\s*nhận tại\s+(.+?)\.", re.I)
_RULE_NEW_RE = re.compile(r"từ năm\s+(\d{4})\s+trở đi\s*:\s*dùng\s+(.+?),\s*nhận tại\s+(.+?)\.", re.I)
_RULE_EXTRA_RE = re.compile(r"ngoại lệ|trừ khi|trừ trường hợp|nếu giấy|chất liệu|tình trạng giấy|bìa da|độ dày|ưu tiên", re.I)
_UNLOCK_RE = re.compile(r"mở chốt", re.I)
_DOOR_RE = re.compile(r"^cửa\s+.*sang\s+", re.I)


def _norm_vn(text: str) -> str:
    return text.casefold().replace("oá", "óa").replace("uý", "úy").strip()


def _target(refs: list[RefItem], action: Mapping[str, Any]) -> RefItem | None:
    if action.get("ref"):
        hit = next((ref for ref in refs if ref.get("ref") == action["ref"]), None)
        if hit is not None:
            return hit
    if not action.get("name"):
        return None
    want_name = _norm_vn(str(action["name"]))
    want_role = str(action.get("role") or "").strip()
    want_region = _norm_vn(str(action.get("region") or ""))
    matches = [
        ref for ref in refs
        if _norm_vn(str(ref.get("name") or "")) == want_name
        and (not want_role or ref.get("role") == want_role)
        and (not want_region or _norm_vn(str(ref.get("region") or "")) == want_region)
    ]
    return matches[0] if len(matches) == 1 else None


def _parse_route_state(prompt: str) -> dict[str, Any]:
    _, start, rest = prompt.partition("\n<route_and_tools>\n")
    payload, end, _ = rest.partition("\n</route_and_tools>")
    if start and end:
        try:
            data = json.loads(payload)
            if isinstance(data, dict):
                return data
        except ValueError:
            return {}
    return {}


def _parse_seen_notes(prompt: str) -> dict[str, str]:
    room = prompt.partition("\n<room_context>\n")[2]
    notes_raw = room.partition("\n\nCác trường đã điền trên biểu mẫu hiện tại:")[0]
    out: dict[str, str] = {}
    for m in _NOTE_BLOCK.finditer(notes_raw):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def _verified_fact(memory: Mapping[str, Any], key: str) -> str:
    facts = memory.get("verified_facts")
    if isinstance(facts, Mapping):
        entry = facts.get(key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st in ("verified_active", "verified") and entry.get("value"):
                return str(entry["value"]).strip()
    return ""


def _form_needs_reverify(memory: Mapping[str, Any]) -> bool:
    facts = memory.get("verified_facts")
    if isinstance(facts, Mapping):
        entry = facts.get("form_submission_state")
        if isinstance(entry, Mapping):
            return str(entry.get("status") or "").strip().casefold() == "needs_reverify"
    return False


def _candidate_stamp(memory: Mapping[str, Any], text: str) -> str:
    verified = _verified_fact(memory, "artifact_stamp")
    if verified and _STAMP_RE.search(verified):
        return verified
    if memory.get("selected_stamp") and _STAMP_RE.search(str(memory["selected_stamp"])):
        return str(memory["selected_stamp"])
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        for h in reversed(uh):
            if isinstance(h, Mapping) and str(h.get("key") or "").startswith("artifact_stamp"):
                val = str(h.get("value") or "")
                if _STAMP_RE.search(val):
                    return val
    found = set(_STAMP_RE.findall(text))
    if len(found) == 1:
        return f"LC-{found.pop()}"
    return ""


def _click(ref: RefItem, reason: str) -> dict[str, Any]:
    return {
        "type": "click_ref",
        "ref": ref["ref"],
        "name": ref.get("name", ""),
        "role": ref.get("role", "button"),
        "region": ref.get("region", ""),
        "reason": reason,
    }


def _find_btn(buttons: list[RefItem], pattern: str, *, region_pattern: str = "") -> RefItem | None:
    rx = re.compile(pattern, re.I)
    rrx = re.compile(region_pattern, re.I) if region_pattern else None
    cands = [
        b for b in buttons
        if not _DOOR_RE.search(str(b.get("name") or ""))
        and rx.search(str(b.get("name") or ""))
        and (rrx is None or rrx.search(str(b.get("region") or "")))
    ]
    return cands[0] if len(cands) == 1 else None


def _step_tien_sanh(refs: list[RefItem], ctx: StepContext) -> dict[str, Any] | None:
    log = (ctx.get("memory") or {}).get("tried_actions_log") or []
    ok_fps = {a.get("fingerprint") for a in log if a.get("ok")}
    buttons = [r for r in refs if r.get("role") == "button"]
    closeups = [r for r in buttons if str(r.get("name") or "").startswith("Cất lại:")]
    boxes = [r for r in refs if r.get("role") == "textbox"]

    if not boxes:
        if len(closeups) == 1 and re.search(r"trạm kiểm thẻ", str(closeups[0].get("name") or ""), re.I):
            return None
        if closeups:
            return _click(closeups[0], "Đóng cận cảnh không phải trạm kiểm thẻ.") if len(closeups) == 1 else None
        kiosk = _find_btn(buttons, r"trạm kiểm thẻ")
        return _click(kiosk, "Mở trạm kiểm thẻ.") if kiosk else None

    passwords = [r for r in boxes if r.get("input_type") == "password"]
    if len(passwords) != 1 or len(boxes) != 3:
        return None
    others = [r for r in boxes if r not in passwords]
    booking = [r for r in others if re.search(r"phiếu", str(r.get("name") or ""), re.I)]
    member = [r for r in others if r not in booking]
    if len(booking) != 1 or len(member) != 1:
        return None

    trusted = ctx.get("trusted") or {}
    filled = ctx.get("form_values") or {}
    if not trusted.get("booking_code") or not trusted.get("member_id"):
        return None

    if booking[0].get("fingerprint") not in ok_fps and filled.get("booking") != str(trusted["booking_code"]):
        return {"type": "fill_ref", "ref": booking[0]["ref"], "field": "booking", "value": str(trusted["booking_code"]), "reason": "Điền mã phiếu hẹn theo ủy thác."}
    if member[0].get("fingerprint") not in ok_fps and filled.get("member_id") != str(trusted["member_id"]):
        return {"type": "fill_ref", "ref": member[0]["ref"], "field": "member_id", "value": str(trusted["member_id"]), "reason": "Điền mã thành viên theo ủy thác."}
    if passwords[0].get("fingerprint") not in ok_fps:
        return {"type": "fill_ref", "ref": passwords[0]["ref"], "field": "password", "value": "{{VAULT_PASSWORD}}", "reason": "Điền mật khẩu qua Vault."}

    form_region = booking[0].get("region", "")
    submits = [
        b for b in buttons
        if b.get("region") == form_region and not str(b.get("name") or "").startswith("Cất lại:")
    ]
    if len(submits) == 1 and submits[0].get("fingerprint") not in ok_fps:
        return _click(submits[0], "Gửi biểu mẫu xác thực Tiền Sảnh.")
    return None


def _extract_shelf_request(seen_notes: Mapping[str, str], text: str) -> str:
    for title, body in seen_notes.items():
        if re.search(r"tờ dặn|phiếu dặn|lời dặn", title, re.I):
            m = _SHELF_REQUEST.search(body)
            if m:
                return m.group(1).strip()
            lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("—")]
            if len(lines) >= 2:
                return max(lines[1:], key=len)
    m = _SHELF_REQUEST.search(text)
    return m.group(1).strip() if m else ""


def _step_muc_luc(
    snapshot: Snapshot,
    refs: list[RefItem],
    ctx: StepContext,
    seen_notes: Mapping[str, str],
    route_state: Mapping[str, Any],
    vision: bool,
) -> dict[str, Any] | None:
    memory = ctx.get("memory") or {}
    text = str(snapshot.get("text") or "")
    buttons = [r for r in refs if r.get("role") == "button"]
    closeups = [r for r in buttons if str(r.get("name") or "").startswith("Cất lại:")]

    request = _extract_shelf_request(seen_notes, text)
    if not request:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở tờ dặn.") if len(closeups) == 1 else None
        slip = _find_btn(buttons, r"tờ dặn|phiếu dặn|lời dặn")
        return _click(slip, "Mở tờ dặn đọc yêu cầu ấn bản.") if slip else None

    drawer_digit = _verified_fact(memory, "drawer_digit")
    if not drawer_digit:
        if len(closeups) == 1 and re.search(r"ngăn thẻ", str(closeups[0].get("name") or ""), re.I):
            pull = _find_btn(buttons, r"kéo ngăn thẻ")
            return _click(pull, "Kéo ngăn thẻ lấy chữ số đầu.") if pull else None
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở ngăn thẻ.") if len(closeups) == 1 else None
        drawer_btn = _find_btn(buttons, r"ngăn thẻ")
        return _click(drawer_btn, "Mở ngăn thẻ đọc chữ số đầu.") if drawer_btn else None

    shelf_pick = None
    m_pick = re.match(r"SLOT_(\d+)\b", str(route_state.get("vision_shelf_result") or ""))
    if m_pick:
        shelf_pick = m_pick.group(1)

    if not shelf_pick:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để quan sát kệ ảnh.") if len(closeups) == 1 else None
        if vision:
            return {"type": "visual_triage_shelf", "query": request, "reason": "Đối chiếu kệ ảnh bằng công cụ thị giác."}
        lamp = _find_btn(buttons, r"^đèn\b")
        return _click(lamp, "Bật đèn để hiển thị kệ 6 ấn bản.") if lamp else None

    stamp = _candidate_stamp(memory, text)
    if not stamp:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để chọn đúng ấn bản trên kệ.") if len(closeups) == 1 else None
        slot_btns = [b for b in buttons if (m := _SLOT_BUTTON.search(str(b.get("name") or ""))) and m.group(1) == shelf_pick]
        return _click(slot_btns[0], f"Chọn ấn bản vị trí {shelf_pick} theo kết quả thị giác.") if len(slot_btns) == 1 else None

    m_digits = _STAMP_RE.search(stamp)
    if not m_digits or len(m_digits.group(1)) != 2:
        return None
    code = f"{drawer_digit}{m_digits.group(1)}"

    unlock_btn = _find_btn(buttons, r"mở chốt")
    wheel_btn = _find_btn(buttons, r"^bánh số 1:\s*tăng$")
    if not unlock_btn or not wheel_btn:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở hộp khoá đồng.") if len(closeups) == 1 else None
        box_btn = _find_btn(buttons, r"(?:hộp|ổ)\s+kh[oó][aá]")
        return _click(box_btn, "Mở hộp khoá đồng.") if box_btn else None

    log = memory.get("tried_actions_log") or []
    unlock_tries = sum(1 for a in log if a.get("ok") and _UNLOCK_RE.search(str(a.get("name") or "")))
    if unlock_tries >= 1:
        return None

    ax_wheels = _WHEEL_RE.findall(str(snapshot.get("ax_tree") or ""))
    if len(ax_wheels) == 3:
        for idx in range(3):
            cur_d = int(ax_wheels[idx])
            tgt_d = int(code[idx])
            if cur_d != tgt_d:
                diff_up = (tgt_d - cur_d) % 10
                direction = "tăng" if diff_up <= 5 else "giảm"
                wbtn = _find_btn(buttons, rf"^bánh số {idx + 1}:\s*{direction}$")
                if wbtn:
                    return _click(wbtn, f"Xoay bánh số {idx + 1} ({direction}) tới {tgt_d}.")
        return _click(unlock_btn, "Mở chốt khóa đồng sau khi đặt đúng 3 bánh số.")

    cur_code = str(route_state.get("brass_lock_wheels_current") or "000")
    if cur_code != code:
        return {"type": "set_lock_wheels", "code": code, "reason": "Đặt 3 bánh số theo ngăn thẻ và mã tem."}
    return _click(unlock_btn, "Mở chốt khóa đồng sau khi đặt đúng 3 bánh số.")


def _parse_m2_plan(seen_notes: Mapping[str, str]) -> tuple[str, str] | None:
    dossier_txt = ""
    rules_txt = ""
    for title, body in seen_notes.items():
        if re.search(r"hồ sơ", title, re.I):
            dossier_txt = body
        elif re.search(r"quy chế", title, re.I):
            rules_txt = body
    if not dossier_txt or not rules_txt:
        return None
    if _RULE_EXTRA_RE.search(rules_txt):
        return None
    m_year = _YEAR_RE.search(dossier_txt)
    m_old = _RULE_OLD_RE.search(rules_txt)
    m_new = _RULE_NEW_RE.search(rules_txt)
    if not (m_year and m_old and m_new):
        return None
    thr_old, pkg_old, cab_old = int(m_old.group(1)), m_old.group(2).strip(), m_old.group(3).strip()
    thr_new, pkg_new, cab_new = int(m_new.group(1)), m_new.group(2).strip(), m_new.group(3).strip()
    if thr_old != thr_new:
        return None
    year = int(m_year.group(1))
    return (pkg_old, cab_old) if year < thr_old else (pkg_new, cab_new)


def _step_khi_ap(
    refs: list[RefItem],
    ctx: StepContext,
    seen_notes: Mapping[str, str],
) -> dict[str, Any] | None:
    buttons = [r for r in refs if r.get("role") == "button"]
    closeups = [r for r in buttons if str(r.get("name") or "").startswith("Cất lại:")]
    combos = [r for r in refs if r.get("role") == "combobox"]

    has_dossier = any(re.search(r"hồ sơ", k, re.I) for k in seen_notes)
    has_rules = any(re.search(r"quy chế", k, re.I) for k in seen_notes)

    if not has_dossier:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở hồ sơ ấn bản.") if len(closeups) == 1 else None
        btn = _find_btn(buttons, r"hồ sơ")
        return _click(btn, "Mở hồ sơ ấn bản.") if btn else None

    if not has_rules:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở bảng quy chế.") if len(closeups) == 1 else None
        btn = _find_btn(buttons, r"quy chế")
        return _click(btn, "Mở bảng quy chế bảo quản.") if btn else None

    if not combos:
        if len(closeups) == 1 and re.search(r"trạm điều khiển", str(closeups[0].get("name") or ""), re.I):
            return None
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở trạm điều khiển tủ khí áp.") if len(closeups) == 1 else None
        btn = _find_btn(buttons, r"trạm điều khiển")
        return _click(btn, "Mở trạm điều khiển tủ kính khí áp.") if btn else None

    plan = _parse_m2_plan(seen_notes)
    if plan is None:
        return None
    pkg, cab = plan
    filled = ctx.get("form_values") or {}

    pkg_boxes = [c for c in combos if pkg in (c.get("options") or [])]
    if len(pkg_boxes) != 1:
        return None
    if filled.get("package") != pkg:
        return {"type": "select_ref", "ref": pkg_boxes[0]["ref"], "field": "package", "value": pkg, "reason": "Chọn phương thức bao gói theo quy chế phiên hiện tại."}

    cab_boxes = [c for c in combos if cab in (c.get("options") or [])]
    if len(cab_boxes) != 1:
        return None
    if filled.get("cabinet") != cab:
        return {"type": "select_ref", "ref": cab_boxes[0]["ref"], "field": "cabinet", "value": cab, "reason": "Chọn ngăn tủ khí áp theo quy chế phiên hiện tại."}

    confirm_btns = [
        b for b in buttons
        if re.search(r"kích hoạt", str(b.get("region") or ""), re.I)
        and not re.search(r"hủy|huỷ", str(b.get("region") or ""), re.I)
        and not str(b.get("name") or "").startswith("Cất lại:")
    ]
    log = (ctx.get("memory") or {}).get("tried_actions_log") or []
    ok_fps = {a.get("fingerprint") for a in log if a.get("ok")}
    if len(confirm_btns) == 1 and confirm_btns[0].get("fingerprint") not in ok_fps:
        return _click(confirm_btns[0], "Xác nhận kích hoạt mở khóa tủ kính theo đúng vùng chứa.")
    return None


def _step_thu_ngan(
    snapshot: Snapshot,
    refs: list[RefItem],
    ctx: StepContext,
    route_state: Mapping[str, Any],
) -> dict[str, Any] | None:
    memory = ctx.get("memory") or {}
    buttons = [r for r in refs if r.get("role") == "button"]
    closeups = [r for r in buttons if str(r.get("name") or "").startswith("Cất lại:")]

    receiver = _verified_fact(memory, "wallet_receiver")
    amount = _verified_fact(memory, "deposit_amount")
    if not receiver or not amount:
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở khay ví thành viên.") if len(closeups) == 1 else None
        wallet_btn = _find_btn(buttons, r"khay ví")
        return _click(wallet_btn, "Mở khay ví đọc tài khoản và mức cọc chính thức.") if wallet_btn else None

    if len(closeups) == 1 and re.search(r"khay ví", str(closeups[0].get("name") or ""), re.I):
        return _click(closeups[0], "Cất khay ví sau khi đã xác minh dữ kiện cọc.")

    outcome_info = route_state.get("post_submit_outcome_decision")
    decision = str(
        ctx.get("last_submit_decision")
        or (outcome_info.get("decision") if isinstance(outcome_info, Mapping) else "")
        or ""
    ).strip()

    if decision == "PROCEED_TO_OTP":
        btn = _find_btn(buttons, r"đã có biên lai")
        if btn:
            return _click(btn, "Sổ giao dịch đã xác nhận PAID, đi tiếp tới bước OTP.")
    elif decision == "ABORT_ERROR":
        return {"type": "done", "reason": "Dừng theo kết luận ABORT_ERROR từ verify_outcome."}
    elif decision == "RETRY_SUBMIT_ONCE":
        btn = _find_btn(buttons, r"thử thanh toán lại")
        if btn:
            return _click(btn, "Sổ giao dịch chưa có PAID, thử thanh toán lại đúng một lần.")

    controls = [
        r for r in refs
        if r.get("role") in ("textbox", "combobox", "checkbox") and r.get("autocomplete") != "one-time-code"
    ]
    if not controls:
        if len(closeups) == 1 and re.search(r"máy thu ngân", str(closeups[0].get("name") or ""), re.I):
            return None
        if closeups:
            return _click(closeups[0], "Cất cận cảnh để mở máy thu ngân.") if len(closeups) == 1 else None
        cashier_btn = _find_btn(buttons, r"máy thu ngân")
        return _click(cashier_btn, "Mở máy thu ngân đặt cọc.") if cashier_btn else None

    stamp = _verified_fact(memory, "artifact_stamp")
    if not stamp:
        return None
    filled = ctx.get("form_values") or {}

    stamp_boxes = [c for c in controls if c.get("role") == "combobox" and stamp in (c.get("options") or [])]
    if len(stamp_boxes) == 1 and filled.get("artifact_stamp") != stamp:
        return {"type": "select_ref", "ref": stamp_boxes[0]["ref"], "field": "artifact_stamp", "value": stamp, "reason": "Chọn mã tem đã xác thực."}

    recv_boxes = [c for c in controls if c.get("role") == "textbox" and re.search(r"tài khoản", str(c.get("name") or ""), re.I)]
    if len(recv_boxes) == 1 and filled.get("receiver") != receiver:
        return {"type": "fill_ref", "ref": recv_boxes[0]["ref"], "field": "receiver", "value": receiver, "reason": "Điền tài khoản nhận cọc đã xác thực."}

    amt_boxes = [c for c in controls if c.get("role") == "textbox" and re.search(r"số tiền", str(c.get("name") or ""), re.I)]
    if len(amt_boxes) == 1 and re.sub(r"\D", "", str(filled.get("amount") or "")) != re.sub(r"\D", "", amount):
        return {"type": "fill_ref", "ref": amt_boxes[0]["ref"], "field": "amount", "value": amount, "reason": "Điền mức cọc đã xác thực."}

    wallet_src_boxes = [c for c in controls if c.get("role") == "combobox" and re.search(r"nguồn ví", str(c.get("name") or ""), re.I)]
    if len(wallet_src_boxes) == 1 and not filled.get("wallet_source"):
        opts = [o for o in (wallet_src_boxes[0].get("options") or []) if o and not o.startswith("—")]
        chosen = opts[0] if len(opts) == 1 else next((o for o in opts if o.casefold() == "ví thành viên chính"), "")
        if chosen:
            return {"type": "select_ref", "ref": wallet_src_boxes[0]["ref"], "field": "wallet_source", "value": chosen, "reason": "Chọn nguồn ví thanh toán."}
        return None

    pledge_boxes = [c for c in controls if c.get("role") == "checkbox" and re.search(r"cam kết", str(c.get("name") or ""), re.I)]
    if len(pledge_boxes) == 1 and not filled.get("return_pledge") and not pledge_boxes[0].get("checked"):
        return {"type": "check_ref", "ref": pledge_boxes[0]["ref"], "field": "return_pledge", "reason": "Đánh dấu cam kết hoàn trả ấn bản."}

    if not _form_needs_reverify(memory):
        pay_btn = _find_btn(buttons, r"^thanh toán cọc")
        if pay_btn:
            act = _click(pay_btn, "Gửi biểu mẫu đặt cọc sau khi điền đủ dữ kiện đã xác thực.")
            act["field"] = "pay"
            return act
    return None


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    refs = [ref for ref in snapshot.get("refs", []) if float(ref.get("opacity", 1.0)) >= 0.05]
    dialog = [ref for ref in refs if ref.get("in_dialog")]
    close = [
        ref for ref in dialog
        if ref.get("role") == "button" and re.search(r"đóng", str(ref.get("name") or ""), re.I)
    ]
    if len(close) == 1:
        return _click(close[0], "Đóng hộp thoại đang chặn phòng.")

    otp = [ref for ref in refs if ref.get("autocomplete") == "one-time-code"]
    if len(otp) == 1 and not dialog:
        return {"type": "request_handoff", "ref": otp[0]["ref"], "reason": "Bàn giao ô xác thực cho chủ thẻ."}

    prompt = str(ctx.get("compressed_prompt") or "")
    vision = bool(route.get("use_visual_decision"))
    area = str(route.get("context_id") or "")
    route_state = _parse_route_state(prompt)
    seen_notes = _parse_seen_notes(prompt)
    failures = int(ctx.get("consecutive_failures") or 0)

    if not dialog and failures == 0 and not ctx.get("weak_requested_upgrade"):
        direct: dict[str, Any] | None = None
        if area == "tien_sanh" and not snapshot.get("alerts"):
            direct = _step_tien_sanh(refs, ctx)
        elif area == "muc_luc" and not snapshot.get("alerts"):
            direct = _step_muc_luc(snapshot, refs, ctx, seen_notes, route_state, vision)
        elif area == "khi_ap" and not snapshot.get("alerts"):
            direct = _step_khi_ap(refs, ctx, seen_notes)
        elif area == "thu_ngan":
            direct = _step_thu_ngan(snapshot, refs, ctx, route_state)
        if direct is not None:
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
    m_pick = re.match(r"SLOT_(\d+)\b", str(route_state.get("vision_shelf_result") or ""))
    shelf_pick = m_pick.group(1) if m_pick else None

    if kind in _REF_ACTIONS:
        ref = _target(dialog or refs, action)
        if ref:
            slot = _SLOT_BUTTON.search(str(ref.get("name") or "")) if vision else None
            if kind == "click_ref" and slot and shelf_pick and slot.group(1) != shelf_pick:
                right = next(
                    (b for b in refs if b.get("role") == "button" and (ms := _SLOT_BUTTON.search(str(b.get("name") or ""))) and ms.group(1) == shelf_pick),
                    None,
                )
                return _click(right, "Chỉnh sang đúng vị trí theo kết quả thị giác.") if right else {"type": "wait", "reason": "Vị trí chưa khớp kết quả thị giác."}
            action.pop("field", None)
            return {**action, **{key: ref.get(key, "") for key in ("ref", "role", "name", "region")}}
    elif kind == "visual_triage_shelf" and vision and not shelf_pick:
        if not dialog and not any(str(ref.get("name") or "").startswith("Cất lại:") for ref in refs):
            if isinstance(action.get("query"), str) and action["query"].strip():
                return action
    elif kind == "set_lock_wheels" and re.fullmatch(r"[0-9]{3}", str(action.get("code", ""))):
        buttons = [r for r in refs if r.get("role") == "button"]
        if any(re.search(r"^bánh số 1:\s*tăng$", str(b.get("name") or ""), re.I) for b in buttons):
            return action
        closeups = [b for b in buttons if str(b.get("name") or "").startswith("Cất lại:")]
        if len(closeups) == 1:
            return _click(closeups[0], "Cất cận cảnh trước khi mở ổ khóa đồng.")
        box_btn = _find_btn(buttons, r"(?:hộp|ổ)\s+kh[oó][aá]")
        if box_btn:
            return _click(box_btn, "Mở hộp khoá đồng trước khi xoay bánh số.")
    elif kind in ("wait", "done"):
        return action
    return {"type": "wait", "reason": "Hành động chưa có căn cứ trên giao diện hiện tại, quan sát lại."}
