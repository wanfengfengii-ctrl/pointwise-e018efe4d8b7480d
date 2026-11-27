import json
from dataclasses import dataclass

from press.impressions import find_product_impression
from press.intake import load_received_release
from press.receipts import Receipt
from protocol import Problem, array, canonical, fields, identifier, invalid, transaction


@dataclass(frozen=True)
class BagRecord:
    bag_id: str
    release_id: str
    class_id: str
    items: list[dict]

    def to_wire(self):
        return {
            "bag_id": self.bag_id,
            "release_id": self.release_id,
            "class_id": self.class_id,
            "items": self.items,
        }


@dataclass(frozen=True)
class BagDecisionRecord:
    decision_id: str
    bag_id: str
    class_id: str
    accepted: tuple[str, ...]
    returned: tuple[str, ...]
    confirmed: bool


def ensure_bag_schema(database):
    database.executescript("""
        CREATE TABLE IF NOT EXISTS bags (
            bag_id TEXT PRIMARY KEY,
            release_id TEXT NOT NULL,
            class_id TEXT NOT NULL,
            items TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bag_items (
            bag_id TEXT NOT NULL REFERENCES bags (bag_id),
            position INTEGER NOT NULL,
            product_id TEXT NOT NULL,
            PRIMARY KEY (bag_id, position)
        );
        CREATE TABLE IF NOT EXISTS bag_decisions (
            decision_id TEXT PRIMARY KEY,
            bag_id TEXT NOT NULL UNIQUE REFERENCES bags (bag_id),
            class_id TEXT NOT NULL,
            accepted TEXT NOT NULL,
            returned TEXT NOT NULL,
            confirmed INTEGER NOT NULL DEFAULT 0
        );
    """)


def parse_products(raw, label):
    names = [identifier(item, label) for item in array(raw, label)]
    if len(set(names)) != len(names):
        raise invalid(f"{label} contains a repeated product")
    return names


def parse_decision_request(value):
    fields(value, ("decision_id", "bag_id", "class_id", "accepted", "returned"))
    decision_id = identifier(value["decision_id"], "decision_id")
    bag_id = identifier(value["bag_id"], "bag_id")
    class_id = identifier(value["class_id"], "class_id")
    accepted = parse_products(value["accepted"], "accepted")
    returned = parse_products(value["returned"], "returned")
    if set(accepted) & set(returned):
        raise invalid("accepted and returned must be disjoint")
    return decision_id, bag_id, class_id, accepted, returned


def _read_bag(database, bag_id):
    row = database.execute(
        "SELECT release_id, class_id, items FROM bags WHERE bag_id = ?", (bag_id,)
    ).fetchone()
    if row is None:
        return None
    return BagRecord(bag_id, row["release_id"], row["class_id"], json.loads(row["items"]))


def get_bag(database, bag_id):
    return _read_bag(database, bag_id)


def _load_decision(row):
    return BagDecisionRecord(
        row["decision_id"], row["bag_id"], row["class_id"],
        tuple(json.loads(row["accepted"])), tuple(json.loads(row["returned"]),),
        bool(row["confirmed"]),
    )


def get_decision(database, decision_id):
    row = database.execute(
        "SELECT decision_id, bag_id, class_id, accepted, returned, confirmed "
        "FROM bag_decisions WHERE decision_id = ?", (decision_id,)
    ).fetchone()
    return _load_decision(row) if row is not None else None


def decision_for_bag(database, bag_id):
    row = database.execute(
        "SELECT decision_id, bag_id, class_id, accepted, returned, confirmed "
        "FROM bag_decisions WHERE bag_id = ?", (bag_id,)
    ).fetchone()
    return _load_decision(row) if row is not None else None


def decision_payload(database, decision_id):
    decision = get_decision(database, decision_id)
    if decision is None:
        raise Problem(404, "decision_not_found", f"unknown bag decision {decision_id}")
    bag = _read_bag(database, decision.bag_id)
    return {
        "decision_id": decision.decision_id,
        "class_id": decision.class_id,
        "bag_id": decision.bag_id,
        "release_id": bag.release_id,
        "items": [
            {**item, "outcome": "accepted" if item["product_id"] in decision.accepted else "returned"}
            for item in bag.items
        ],
    }


def _bags_holding(database, product_id):
    rows = database.execute(
        "SELECT bag_id FROM bag_items WHERE product_id = ? ORDER BY bag_id", (product_id,)
    ).fetchall()
    return [row["bag_id"] for row in rows]


def _blocking_reason(database, product_id):
    for bag_id in _bags_holding(database, product_id):
        decision = decision_for_bag(database, bag_id)
        if decision is not None and product_id in decision.accepted:
            return "product_already_accepted", bag_id
        if decision is None or not decision.confirmed:
            return "product_in_open_bag", bag_id
    return None


def seal_bag(database, value):
    fields(value, ("bag_id", "release_id", "product_ids"))
    bag_id = identifier(value["bag_id"], "bag_id")
    release_id = identifier(value["release_id"], "release_id")
    product_ids = parse_products(value["product_ids"], "product_ids")
    if not product_ids:
        raise invalid("product_ids must not be empty")

    with transaction(database, write=True):
        snapshot = load_received_release(database, release_id)
        if not snapshot.bagged:
            raise Problem(409, "direct_release_not_baggable",
                          "products from a direct-delivery release cannot enter a bag")
        previous = _read_bag(database, bag_id)
        if previous is not None:
            if (previous.release_id != release_id
                    or {item["product_id"] for item in previous.items} != set(product_ids)):
                raise Problem(409, "bag_conflict", "bag number already identifies different members")
            return previous.to_wire()

        receipts = []
        for product_id in product_ids:
            impression = find_product_impression(database, product_id)
            if impression is None:
                raise Problem(409, "product_not_pressed", f"product {product_id} has no committed impression")
            if impression.release_id != release_id:
                raise Problem(409, "product_mismatch", f"product {product_id} belongs to another release")
            if impression.class_id != snapshot.class_id:
                raise Problem(409, "wrong_class", f"product {product_id} belongs to another class")
            receipts.append(Receipt.from_impression(impression).to_wire())

        for product_id in product_ids:
            blocker = _blocking_reason(database, product_id)
            if blocker is not None:
                code, holder = blocker
                raise Problem(409, code, f"product {product_id} is still held by bag {holder}")

        database.execute("INSERT INTO bags VALUES (?, ?, ?, ?)",
                         (bag_id, release_id, snapshot.class_id, canonical(receipts)))
        database.executemany("INSERT INTO bag_items VALUES (?, ?, ?)", (
            (bag_id, position, receipt["product_id"])
            for position, receipt in enumerate(receipts)
        ))
        return BagRecord(bag_id, release_id, snapshot.class_id, receipts).to_wire()


def record_decision(database, value):
    decision_id, bag_id, class_id, accepted, returned = parse_decision_request(value)
    with transaction(database, write=True):
        bag = _read_bag(database, bag_id)
        if bag is None:
            raise Problem(404, "bag_not_found", f"unknown bag {bag_id}")
        if bag.class_id != class_id:
            raise Problem(409, "wrong_class", "decision class differs from the bag class")
        members = {item["product_id"] for item in bag.items}
        if set(accepted) | set(returned) != members:
            raise Problem(409, "member_mismatch", "decision must partition the bag members")

        existing = get_decision(database, decision_id)
        if existing is not None:
            if (existing.bag_id != bag_id or existing.class_id != class_id
                    or set(existing.accepted) != set(accepted)
                    or set(existing.returned) != set(returned)):
                raise Problem(409, "decision_conflict", "decision number already identifies another result")
            return existing
        if decision_for_bag(database, bag_id) is not None:
            raise Problem(409, "bag_already_decided", "the bag already has a formal decision")

        database.execute("INSERT INTO bag_decisions VALUES (?, ?, ?, ?, ?, 0)", (
            decision_id, bag_id, class_id,
            canonical(sorted(set(accepted))), canonical(sorted(set(returned))))
        )
        return get_decision(database, decision_id)


def confirm_return(database, decision_id):
    with transaction(database, write=True):
        decision = get_decision(database, decision_id)
        if decision is None:
            raise Problem(404, "decision_not_found", f"unknown bag decision {decision_id}")
        if not decision.confirmed:
            database.execute("UPDATE bag_decisions SET confirmed = 1 WHERE decision_id = ?", (decision_id,))
        return {"decision_id": decision_id, "returned": list(decision.returned)}
