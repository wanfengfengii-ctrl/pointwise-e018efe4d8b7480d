from dataclasses import dataclass

from dispatch.releases import find_released_task
from protocol import Problem, array, fields, identifier, invalid


@dataclass(frozen=True)
class Reconciliation:
    items: list[dict]
    pending: list[dict]


def parse_task_refs(raw):
    refs = []
    for item in array(raw, "tasks"):
        fields(item, ("release_id", "task_id"))
        refs.append((identifier(item["release_id"], "release_id"), identifier(item["task_id"], "task_id")))
    if not refs or len(set(refs)) != len(refs):
        raise invalid("collection requires nonempty, distinct task references")
    return sorted(refs)


def _verify_receipt(receipt, snapshot, task_id, task):
    if not isinstance(receipt, dict):
        return None
    paper_id = receipt.get("paper_id")
    if not isinstance(paper_id, str) or paper_id not in snapshot.candidates[task_id]:
        return None
    origin = snapshot.papers[paper_id]
    expected = {
        "release_id": snapshot.release_id,
        "task_id": task_id,
        "class_id": snapshot.class_id,
        "paper_id": paper_id,
        "front_revision": origin["front_revision"],
        "back_revision": task["back"]["revision"],
    }
    if any(receipt.get(field) != value for field, value in expected.items()):
        return None
    product = receipt.get("product_id")
    operation = receipt.get("operation")
    order = receipt.get("press_order")
    if not isinstance(product, str) or not product or not isinstance(operation, str) or not operation:
        return None
    if type(order) is not int or order < 1:
        return None
    return {**expected, "paper_origin": origin, "product_id": product,
            "operation": operation, "press_order": order}


def reconcile_tasks(database, class_id, refs, lookup_receipt):
    items, pending = [], []
    for release_id, task_id in refs:
        snapshot, task = find_released_task(database, release_id, task_id)
        if snapshot.class_id != class_id:
            raise Problem(409, "wrong_class", f"task {task_id} belongs to a different reading class")
        receipt = lookup_receipt(release_id, task_id)
        verified = _verify_receipt(receipt, snapshot, task_id, task)
        if verified is None:
            pending.append({"release_id": release_id, "task_id": task_id})
        else:
            items.append(verified)
    return Reconciliation(items, pending)
