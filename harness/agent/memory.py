from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

FORM_ROLES = ("textbox", "combobox", "checkbox")
FILL_TYPES = ("fill_ref", "select_ref", "check_ref")
WALLET_RE = re.compile(
    r"(TK-[A-Z0-9-]+?)(?=[A-Z][a-z]|[^A-Z0-9-])(?:(?!TK-).)*?((?i:mức cọc(?:\s+quy định)?)\s*:?\s*(\d[\d.,]*)\s*(?i:đ|vnd)?)",
    re.DOTALL,
)
DRAWER_RE = re.compile(r"ngăn kệ số\s*:\s*(\d)", re.IGNORECASE)
WHEEL_RE = re.compile(r'"Bánh số [123]": "?(\d)')
STAMP_RE = re.compile(r"\bLC-\d{2,}")
LOCKED_RE = re.compile(r"đang kh[óo][aá]|chưa mở", re.IGNORECASE)
UNLOCKED_RE = re.compile(r"đã mở|thẻ kho xác nhận", re.IGNORECASE)


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    channel: str,
    step: int,
    exact_text: str = "",
    durability: str = "durable",
    status: str = "verified_active",
) -> None:
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": {"channel": channel, "step": step, "exact_text": exact_text or value},
    }


def _update_wallet_and_drawer(memory: dict[str, Any], text: str, step: int) -> None:
    wallet = WALLET_RE.search(text)
    if wallet:
        receiver, amount_text, amount = wallet.groups()
        _put_verified(memory, "wallet_receiver", receiver, channel="dom_text", step=step)
        _put_verified(
            memory, "deposit_amount", re.sub(r"\D", "", amount), channel="dom_text", step=step, exact_text=amount_text
        )
    drawer = DRAWER_RE.search(text)
    if drawer:
        _put_verified(
            memory, "drawer_digit", drawer.group(1), channel="dom_text", step=step, exact_text=drawer.group(0)
        )


def _promote_stamp(memory: dict[str, Any], stamp: str, *, channel: str, step: int) -> None:
    _put_verified(memory, "artifact_stamp", stamp, channel=channel, step=step)
    memory["selected_stamp"] = stamp
    memory["unverified_hypotheses"] = [
        h for h in memory["unverified_hypotheses"] if not str(h.get("key") or "").startswith("artifact_stamp")
    ]


def _update_stamp(memory: dict[str, Any], snapshot: Snapshot, text: str, step: int) -> None:
    if memory.get("selected_stamp"):
        if "artifact_stamp" not in memory["verified_facts"]:
            _promote_stamp(memory, str(memory["selected_stamp"]), channel="harness_resume", step=step)
        return

    rooms_done = len(memory["progress_log"].get("rooms_completed") or [])
    hypotheses = memory["unverified_hypotheses"]
    candidates = [h for h in hypotheses if str(h.get("key") or "").startswith("artifact_stamp")]
    passed_shelf_room = [h for h in candidates if rooms_done > h["evidence"].get("rooms_completed", rooms_done)]
    if passed_shelf_room:
        code = str(memory.get("_lock_code") or "")
        opened = [h for h in passed_shelf_room if code and h["value"][3:].startswith(code[1:])]
        _promote_stamp(memory, (opened or passed_shelf_room)[-1]["value"], channel="action_result", step=step)
        return

    wheels = WHEEL_RE.findall(str(snapshot.get("ax_tree") or ""))
    if len(wheels) == 3:
        memory["_lock_code"] = "".join(wheels)

    stamps = set(STAMP_RE.findall(text))
    if len(stamps) != 1:
        return
    stamp = stamps.pop()
    state = text + "\n" + "\n".join(snapshot.get("statuses") or [])
    if UNLOCKED_RE.search(state) and not LOCKED_RE.search(state):
        _promote_stamp(memory, stamp, channel="dom_text", step=step)
        return
    key = f"artifact_stamp_{stamp}"
    hypotheses[:] = [h for h in hypotheses if h.get("key") != key]
    hypotheses.append({
        "key": key,
        "value": stamp,
        "status": "unverified",
        "evidence": {"channel": "dom_text", "exact_text": stamp, "step": step, "rooms_completed": rooms_done},
    })


def _refilled_since_last_submit(memory: Mapping[str, Any], controls: list[Any]) -> bool:
    regions = {c.get("region") for c in controls}
    filled = set()
    for entry in reversed(memory["tried_actions_log"]):
        if not entry.get("ok"):
            continue
        fingerprint = str(entry.get("fingerprint") or "")
        if entry.get("action_type") in FILL_TYPES:
            filled.add(fingerprint)
        elif fingerprint.rpartition("|")[2] in regions:
            break
    return all(c.get("fingerprint") in filled for c in controls)


def _update_form_state(
    memory: dict[str, Any], snapshot: Snapshot, ctx: Mapping[str, Any], step: int
) -> None:
    controls = [
        r for r in snapshot.get("refs") or []
        if r.get("role") in FORM_ROLES and r.get("autocomplete") != "one-time-code"
    ]
    if not controls:
        return
    sources = (memory["page_events"], ctx.get("page_events") or {}, ctx)
    has_problem = (
        any(s.get("form_rebuilt") or s.get("alert_appeared") for s in sources)
        or bool(snapshot.get("alerts"))
        or any(c.get("aria_invalid") for c in controls)
    )
    dirty = has_problem and not _refilled_since_last_submit(memory, controls)
    if dirty or "form_submission_state" in memory["verified_facts"]:
        _put_verified(
            memory,
            "form_submission_state",
            "cần điền lại toàn bộ biểu mẫu" if dirty else "biểu mẫu đã sẵn sàng",
            channel="action_result",
            step=step,
            durability="ephemeral",
            status="needs_reverify" if dirty else "verified_active",
        )


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_memory_structure(memory)
    ctx = ctx or {}
    text = str(snapshot.get("text") or "")
    step = int(ctx.get("step_index") or 0)

    _update_wallet_and_drawer(memory, text, step)
    _update_stamp(memory, snapshot, text, step)
    _update_form_state(memory, snapshot, ctx, step)
    return memory
