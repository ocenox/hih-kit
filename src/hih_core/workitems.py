"""Work items and their relation to HIHs (rules/work-items.yaml)."""

from __future__ import annotations

from . import spec


def subtree(tree: list[dict], key: str) -> list[str]:
    """Item and all descendants in tree order (depth first, order as in `tree`)."""
    children: dict[str | None, list[str]] = {}
    for item in tree:
        children.setdefault(item["parent"], []).append(item["key"])
    out: list[str] = []

    def walk(k: str) -> None:
        out.append(k)
        for c in children.get(k, []):
            walk(c)

    walk(key)
    return out


def open_descendants(tree: list[dict], key: str) -> list[str]:
    state = {i["key"]: i["state"] for i in tree}
    return [k for k in subtree(tree, key)[1:] if state[k] == "open"]


def eval_create(tree: list[dict], hihs: list[dict], key: str) -> dict:
    rules = spec.work_item_rules()
    item = next((i for i in tree if i["key"] == key), None)
    if item is None:
        return {"allowed": False, "error": "unknown_work_item"}
    if item["state"] != "open":
        return {"allowed": False, "error": "work_item_closed"}
    for h in hihs:
        if h["status"] not in rules["active_states"]:
            continue
        other = h["work_item"]
        if key in subtree(tree, other) or other in subtree(tree, key):
            return {"allowed": False, "error": "overlap", "conflicting_hih": h["id"]}
    return {"allowed": True, "covered_items": open_descendants(tree, key)}


def covered_after_change(tree: list[dict], hih: dict) -> list[str]:
    """covered_items after the tree changed: follows the tree until frozen, then fixed."""
    if hih["status"] in spec.work_item_rules()["coverage"]["until_frozen"]["states"]:
        return open_descendants(tree, hih["work_item"])
    return list(hih["covered_items"])


def closed_on_completion(hih: dict, outcome: str) -> list[str]:
    """Items closed when the HIH reaches the terminal state `outcome`."""
    state = spec.status_machine()["states"][outcome]
    if state.get("work_items") == "close":
        return [hih["work_item"], *hih["covered_items"]]
    return []


def eval_work_item(tree: list[dict], hihs: list[dict], action: dict) -> dict:
    tree = [dict(i) for i in tree]
    by_id = {h["id"]: h for h in hihs}
    kind = action["type"]
    if kind == "create":
        return eval_create(tree, hihs, action["work_item"])
    h = by_id[action["hih"]]
    if kind == "add_child":
        tree.append({"key": action["key"], "parent": action["parent"], "state": "open"})
        return {"covered_items": covered_after_change(tree, h)}
    if kind == "close_item":
        next(i for i in tree if i["key"] == action["key"])["state"] = "closed"
        return {"covered_items": covered_after_change(tree, h)}
    if kind == "complete":
        return {"closed": closed_on_completion(h, action["outcome"])}
    raise ValueError(f"unknown action {kind!r}")
