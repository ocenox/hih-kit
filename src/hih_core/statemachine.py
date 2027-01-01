"""Status machine and typed messages (rules/status-machine.yaml, rules/messages.yaml).

Transitions, actors, states, checks and effects come from the YAML files at runtime.
Only the semantics of each named guard and check live here, keyed by the name used in YAML.
"""

from __future__ import annotations

from collections.abc import Callable

from . import spec, validate

Guard = Callable[[dict, list[dict], dict | None], bool]


def _acceptance_criteria_present(hih: dict, adl: list[dict], message: dict | None) -> bool:
    return bool(hih.get("acceptance_criteria"))


def _falsification_criteria_present(hih: dict, adl: list[dict], message: dict | None) -> bool:
    return bool(hih.get("falsification_criteria"))


def _open_questions_resolved(hih: dict, adl: list[dict], message: dict | None) -> bool:
    return all(q.get("resolved") for q in hih.get("open_questions", []))


def _lint_clean(hih: dict, adl: list[dict], message: dict | None) -> bool:
    return message is not None and (message.get("report") or {}).get("lint", {}).get("errors") == 0


def _base_commit_present(hih: dict, adl: list[dict], message: dict | None) -> bool:
    return bool(hih.get("base_commit"))


# Outcomes of a `verification_result` that need a reason: someone has to know what to change (since v0.7.2).
REASON_REQUIRED = {"rejected", "falsified", "rework"}

GUARDS: dict[str, Guard] = {
    "acceptance_criteria_present": _acceptance_criteria_present,
    "falsification_criteria_present": _falsification_criteria_present,
    "open_questions_resolved": _open_questions_resolved,
    "lint_clean": _lint_clean,
    "base_commit_present": _base_commit_present,
}


def guard_ok(name: str, hih: dict, adl: list[dict], message: dict | None) -> bool:
    try:
        fn = GUARDS[name]
    except KeyError:
        raise ValueError(f"unknown guard {name!r} in rules/status-machine.yaml") from None
    return fn(hih, adl, message)


def eval_transition(
    name: str,
    hih: dict,
    actor: dict,
    adl: list[dict] | None = None,
    message: dict | None = None,
) -> dict:
    """Evaluate a transition in the check order of status-machine.yaml."""
    sm = spec.status_machine()
    t = sm["transitions"].get(name)
    if t is None:
        return {"allowed": False, "error": "unknown_transition"}
    if hih["status"] not in t["from"]:
        return {"allowed": False, "error": "transition_not_allowed"}
    if actor["kind"] not in t["actors"]:
        return {"allowed": False, "error": "actor_not_allowed"}
    if t.get("requires_unblocked") and hih.get("blocked", False):
        return {"allowed": False, "error": "blocked"}
    for g in t.get("guards", []):
        if not guard_ok(g, hih, adl or [], message):
            return {"allowed": False, "error": "guard_failed", "guard": g}
    return {"allowed": True, "to": t["to"]}


def takes_reason(name: str) -> bool:
    """The transition is a decision recorded as a `verification_result`, which can carry a reason."""
    trigger = (spec.status_machine()["transitions"].get(name) or {}).get("trigger") or {}
    return trigger.get("message") == "verification_result"


def needs_reason(name: str) -> bool:
    """The transition is rejected without a reason; for approvals it is optional."""
    return takes_reason(name) and spec.status_machine()["transitions"][name]["trigger"]["outcome"] in REASON_REQUIRED


def blocking_types() -> set[str]:
    """Message types that set the side state `blocked` (effect.set_blocked)."""
    return {n for n, t in spec.message_rules()["types"].items() if (t.get("effect") or {}).get("set_blocked")}


def open_items(thread: list[dict]) -> set[str]:
    """IDs of unresolved blocking messages (question/deviation)."""
    types = spec.message_rules()["types"]
    blocking = blocking_types()
    kind_of: dict[str, str] = {}
    open_ids: set[str] = set()
    for m in thread:
        kind_of[m["id"]] = m["type"]
        if m["type"] in blocking:
            open_ids.add(m["id"])
        resolve = ((types.get(m["type"]) or {}).get("effect") or {}).get("resolve")
        if resolve == "in_reply_to":
            open_ids.discard(m.get("in_reply_to"))
        elif resolve == "open_deviations":
            open_ids = {i for i in open_ids if kind_of.get(i) != "deviation"}
    return open_ids


def minimum_change_kind(changed_sections: list[str]) -> str:
    return "content" if set(changed_sections) & set(spec.revision_rules()["content_sections"]) else "editorial"


def _check(name: str, hih: dict, by_id: dict[str, dict], msg: dict) -> bool:
    if name == "reply_target_exists":
        return msg.get("in_reply_to") in by_id
    if name == "reply_target_is_question_or_deviation":
        return by_id[msg["in_reply_to"]]["type"] in blocking_types()
    if name == "revision_follows_current_version":
        rv = msg["revision"]
        return rv["from_version"] == hih["version"] and rv["to_version"] == rv["from_version"] + 1
    if name == "change_kind_matches_sections":
        rv = msg["revision"]
        return not (minimum_change_kind(rv["changed_sections"]) == "content" and rv["change_kind"] == "editorial")
    if name == "revision_content_matches_sections":
        rv = msg["revision"]
        return "content" not in rv or set(rv["content"]) == set(rv["changed_sections"])
    if name == "phase_matches_state":
        phase = msg["verification"]["phase"]
        return any(
            phase == t.get("trigger", {}).get("phase") and hih["status"] in t["from"]
            for t in spec.status_machine()["transitions"].values()
        )
    raise ValueError(f"unknown check {name!r} in rules/messages.yaml")


def message_transition(hih: dict, msg: dict) -> str | None:
    """Transition a message triggers according to its type's `effect`."""
    eff = spec.message_rules()["types"][msg["type"]].get("effect") or {}
    transition = eff.get("transition")
    if "transition_by_outcome" in eff:
        transition = eff["transition_by_outcome"][msg["verification"]["outcome"]]
    ti = eff.get("transition_if")
    if ti and msg["revision"]["change_kind"] == ti["change_kind"] and hih["status"] in ti["state"]:
        transition = ti["transition"]
    return transition


def eval_message(hih: dict, thread: list[dict], adl: list[dict] | None, msg: dict) -> dict:
    """Evaluate a new message in the check order of messages.yaml."""
    types = spec.message_rules()["types"]
    if validate.errors("ticket-message", msg):
        return {"accepted": False, "error": "invalid_message"}
    if msg["hih_version"] != hih["version"]:
        return {"accepted": False, "error": "stale_version"}
    r = types[msg["type"]]
    if msg["author"]["kind"] not in r["authors"]:
        return {"accepted": False, "error": "author_not_allowed"}
    if hih["status"] not in r["states"]:
        return {"accepted": False, "error": "state_not_allowed"}
    by_id = {m["id"]: m for m in thread}
    for check in r.get("checks", []):
        if not _check(check, hih, by_id, msg):
            return {"accepted": False, "error": check}

    transition = message_transition(hih, msg)
    status = hih["status"]
    if transition:
        res = eval_transition(transition, hih, msg["author"], adl or [], msg)
        if not res["allowed"]:
            return {"accepted": False, **{k: v for k, v in res.items() if k != "allowed"}}
        status = res["to"]

    eff = r.get("effect") or {}
    version = hih["version"] + (1 if eff.get("increment_version") else 0)
    remaining = open_items([*thread, msg])
    blocked = bool(remaining) and status in spec.status_machine()["blocked_flag"]["allowed_in"]
    out = {
        "accepted": True,
        "transition": transition,
        "status_after": status,
        "blocked_after": blocked,
        "version_after": version,
    }
    return out


def describe_error(result: dict) -> str:
    """Text for a rejected transition or message (descriptions from the spec)."""
    code = result.get("error", "")
    text = spec.error_text(code)
    if result.get("guard"):
        guard = spec.status_machine()["guards"].get(result["guard"], {}).get("description", "")
        return f"{code}: {text} Guard `{result['guard']}`: {guard}"
    return f"{code}: {text}"
