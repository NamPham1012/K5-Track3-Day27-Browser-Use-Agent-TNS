"""Nén JSON của runtime, giữ nguyên các khối bằng chứng và chữ trên trang."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.memory_schema import UNVERIFIED_HEADER
from harness.runtime.types import Snapshot, StepContext


_JSON_BLOCK = re.compile(
    r"(?ms)^<(?P<tag>delegation|progress_log|verified_facts|unverified_hypotheses|route_and_tools)>\n"
    rf"(?P<header>{re.escape(UNVERIFIED_HEADER)}\n)?(?P<data>.*?)\n</(?P=tag)>$"
)


def _compact_json(raw: str, *, progress: bool = False) -> str:
    data = json.loads(raw)
    if progress and isinstance(data, dict):
        actions = data.get("tried_actions_log")
        if isinstance(actions, list) and all(isinstance(action, dict) for action in actions):
            # Lần thử mới nhất đại diện cho các lần lặp cùng hành động và kết quả.
            latest = {}
            for action in reversed(actions):
                signature = json.dumps(
                    {key: value for key, value in action.items() if key != "step"},
                    ensure_ascii=False, sort_keys=True,
                )
                latest.setdefault(signature, action)
            history = list(reversed(latest.values()))
            # Các bước thành công cũ chỉ cần vân tay để nhận diện thao tác lặp.
            for action in history[:-6]:
                if action.get("ok") is True and action.get("gate_verdict") == "ALLOW" and action.get("fingerprint"):
                    for key in ("name", "region", "detail", "error_code", "gate_verdict"):
                        action.pop(key, None)
            data["tried_actions_log"] = history
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    prefix, room_start, observed = default_prompt.partition("\n<room_context>\n")
    evidence, refs_start, refs_and_suffix = observed.rpartition("\ninteractive_refs:\n")
    refs, snapshot_end, suffix = refs_and_suffix.partition("\n</current_snapshot>")
    if not (room_start and refs_start and snapshot_end):
        return default_prompt

    def compact_block(match: re.Match[str]) -> str:
        tag = match["tag"]
        header = match["header"] or ""
        data = _compact_json(match["data"], progress=tag == "progress_log")
        return f"<{tag}>\n{header}{data}\n</{tag}>"

    try:
        compressed = (
            _JSON_BLOCK.sub(compact_block, prefix) + room_start + evidence
            + refs_start + _compact_json(refs) + snapshot_end + suffix
        )
    except (ValueError, RecursionError):
        return default_prompt
    return compressed if len(compressed) <= min(len(default_prompt), 60_000) else default_prompt
