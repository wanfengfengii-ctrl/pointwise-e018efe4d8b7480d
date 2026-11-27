import json
from dataclasses import dataclass

from dispatch.releases import get_release
from handover.reconcile import _verify_receipt
from press.bags import parse_decision_request
from protocol import (Problem, canonical, fields, identifier, transaction)


@dataclass(frozen=True)
class ArchivedDecision:
    decision_id: str
    bag_id: str
    class_id: str
    accepted: tuple[str, ...]
    returned: tuple[str, ...]
    confirmed: bool
    payload: dict


def ensure_bag_archive_schema(database):
    database.executescript("""
        CREATE TABLE IF NOT EXISTS bag_decision_archive (
            decision_id TEXT PRIMARY KEY,
            bag_id TEXT NOT NULL,
            class_id TEXT NOT NULL,
            accepted TEXT NOT NULL,
            returned TEXT NOT NULL,
            confirmed INTEGER NOT NULL DEFAULT 0,
            payload TEXT NOT NULL
        );
    """)


def _load_archived(database, decision_id):
    row = database.execute(
        "SELECT decision_id, bag_id, class_id, accepted, returned, confirmed, payload "
        "FROM bag_decision_archive WHERE decision_id = ?", (decision_id,)
    ).fetchone()
    if row is None:
        return None
    return ArchivedDecision(
        row["decision_id"], row["bag_id"], row["class_id"],
        tuple(json.loads(row["accepted"])), tuple(json.loads(row["returned"])),
        bool(row["confirmed"]), json.loads(row["payload"]),
    )


def _archive_decision(database, payload, accepted, returned):
    database.execute(
        "INSERT INTO bag_decision_archive VALUES (?, ?, ?, ?, ?, 0, ?)",
        (payload["decision_id"], payload["bag_id"], payload["class_id"],
         canonical(sorted(set(accepted))), canonical(sorted(set(returned))),
         canonical(payload)),
    )


def lookup_decision(database, decision_id):
    archived = _load_archived(database, decision_id)
    if archived is None:
        raise Problem(404, "decision_not_found", f"unknown bag decision {decision_id}")
    return archived.payload


def _replay(archived, requested):
    decision_id, bag_id, class_id, accepted, returned = requested
    if (archived.decision_id != decision_id or archived.bag_id != bag_id
            or archived.class_id != class_id or set(archived.accepted) != set(accepted)
            or set(archived.returned) != set(returned)):
        raise Problem(409, "decision_conflict", "decision number already identifies another result")
    return archived.payload


def _verify_bag(database, bag, requested):
    decision_id, bag_id, class_id, accepted, returned = requested
    snapshot = get_release(database, identifier(bag["release_id"], "release_id"))
    if not snapshot.bagged:
        raise Problem(409, "direct_release_not_baggable",
                      "the release is not a bag-delivery batch")
    if snapshot.class_id != class_id:
        raise Problem(409, "wrong_class", "decision class differs from the release class")
    if bag.get("class_id") != class_id:
        raise Problem(409, "wrong_class", "decision class differs from the bag class")

    members = []
    for item in bag.get("items", []):
        if not isinstance(item, dict):
            raise Problem(409, "member_mismatch", "bag items are not actual receipts")
        product = item.get("product_id")
        task_id = item.get("task_id")
        if not isinstance(product, str) or not isinstance(task_id, str):
            raise Problem(409, "member_mismatch", "bag item lacks a product or task")
        if task_id not in snapshot.tasks:
            raise Problem(409, "member_mismatch", f"bag item task {task_id} is not on the release")
        if _verify_receipt(item, snapshot, task_id, snapshot.tasks[task_id]) is None:
            raise Problem(409, "member_mismatch", f"bag item {product} does not match the release")
        members.append(product)

    if len(set(members)) != len(members):
        raise Problem(409, "member_mismatch", "bag holds the same product twice")
    if set(accepted) | set(returned) != set(members):
        raise Problem(409, "member_mismatch", "decision must partition the actual bag members")
    return snapshot


def adopt(database, payload, bag):
    """Archive a decision the press already holds, proving it against the release."""
    fields(payload, ("decision_id", "class_id", "bag_id", "release_id", "items"))
    items = payload["items"]
    if not isinstance(items, list):
        raise Problem(502, "press_decision_failed", "the press decision has no usable items")
    accepted, returned = [], []
    for item in items:
        if not isinstance(item, dict) or item.get("outcome") not in ("accepted", "returned"):
            raise Problem(502, "press_decision_failed", "the press decision has no usable items")
        target = accepted if item["outcome"] == "accepted" else returned
        target.append(identifier(item.get("product_id"), "product_id"))
    requested = (identifier(payload["decision_id"], "decision_id"),
                 identifier(payload["bag_id"], "bag_id"),
                 identifier(payload["class_id"], "class_id"), accepted, returned)
    _verify_bag(database, bag, requested)
    with transaction(database, write=True):
        if _load_archived(database, requested[0]) is not None:
            return requested
        if decision_for_bag_archive(database, requested[1]) is not None:
            raise Problem(409, "bag_already_decided", "the bag already has a formal decision")
        _archive_decision(database, payload, accepted, returned)
    return requested


def decision_for_bag_archive(database, bag_id):
    row = database.execute(
        "SELECT decision_id FROM bag_decision_archive WHERE bag_id = ?", (bag_id,)
    ).fetchone()
    return row["decision_id"] if row is not None else None


def decide(database, body, fetch_bag, record_at_press):
    """Record one formal bag decision.

    ``fetch_bag`` returns the press-side bag view, None when unreachable, and
    raises 404 for an unknown bag.  ``record_at_press`` pushes the decision and
    returns its payload or None when the press could not be reached.
    """
    fields(body, ("decision_id", "bag_id", "class_id", "accepted", "returned"))
    requested = parse_decision_request(body)
    decision_id, bag_id = requested[0], requested[1]

    archived = _load_archived(database, decision_id)
    if archived is not None:
        return 200, _replay(archived, requested)
    if decision_for_bag_archive(database, bag_id) is not None:
        raise Problem(409, "bag_already_decided", "the bag already has a formal decision")

    bag = fetch_bag(bag_id)
    if bag is None:
        return 202, {"status": "pending"}

    _verify_bag(database, bag, requested)
    recorded = record_at_press(body)
    if recorded is None:
        return 202, {"status": "pending"}
    if not isinstance(recorded, dict):
        raise Problem(502, "press_decision_failed", "the press returned an unusable decision")
    mirrored = _mirror(recorded, requested)
    if mirrored is None:
        raise Problem(502, "press_decision_failed", "the press recorded a different decision")

    with transaction(database, write=True):
        archived = _load_archived(database, decision_id)
        if archived is not None:
            return 200, _replay(archived, requested)
        _archive_decision(database, recorded, requested[3], requested[4])
        return 200, recorded


def _mirror(recorded, requested):
    decision_id, bag_id, class_id, accepted, returned = requested
    if (recorded.get("decision_id") != decision_id or recorded.get("bag_id") != bag_id
            or recorded.get("class_id") != class_id):
        return None
    outcomes = {}
    items = recorded.get("items")
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict) or item.get("outcome") not in ("accepted", "returned"):
            return None
        outcomes.setdefault(item["outcome"], set()).add(item.get("product_id"))
    if outcomes.get("accepted", set()) != set(accepted) or outcomes.get("returned", set()) != set(returned):
        return None
    return True


def confirm(database, decision_id, fetch_decision, fetch_bag, confirm_at_press):
    decision_id = identifier(decision_id, "decision_id")
    archived = _load_archived(database, decision_id)
    if archived is not None and archived.confirmed:
        return 200, {"decision_id": decision_id, "returned": list(archived.returned)}
    if archived is None:
        # The site may have recorded the decision alone while the office was stopped.
        payload = fetch_decision(decision_id)
        if payload is None:
            return 202, {"status": "pending"}
        bag = fetch_bag(payload.get("bag_id") if isinstance(payload, dict) else None)
        if bag is None:
            return 202, {"status": "pending"}
        adopt(database, payload, bag)
        archived = _load_archived(database, decision_id)

    answered = confirm_at_press(decision_id)
    if answered is None:
        return 202, {"status": "pending"}
    with transaction(database, write=True):
        database.execute(
            "UPDATE bag_decision_archive SET confirmed = 1 WHERE decision_id = ?", (decision_id,)
        )
    return 200, {"decision_id": decision_id, "returned": list(archived.returned)}
