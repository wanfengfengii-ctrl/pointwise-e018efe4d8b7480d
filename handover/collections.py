from dataclasses import dataclass

from dispatch.releases import find_released_task
from handover.archive import ArchivedCollection, find_collection_for_product, get_archive, store_archive
from handover.reconcile import parse_task_refs, reconcile_tasks
from protocol import Problem, fields, identifier, transaction


@dataclass(frozen=True)
class CollectionResult:
    http_status: int
    payload: dict


def _replay(archive, class_id, refs):
    original = [(item["release_id"], item["task_id"]) for item in archive.items]
    if archive.class_id != class_id or original != refs:
        raise Problem(409, "collection_conflict", "collection number already has a different request")
    return CollectionResult(200, archive.to_wire())


def confirm_collection(database, value, lookup_receipt):
    fields(value, ("collection_id", "class_id", "tasks"))
    collection_id = identifier(value["collection_id"], "collection_id")
    class_id = identifier(value["class_id"], "class_id")
    refs = parse_task_refs(value["tasks"])
    previous = get_archive(database, collection_id)
    if previous is not None:
        return _replay(previous, class_id, refs)

    for release_id, task_id in refs:
        snapshot, _task = find_released_task(database, release_id, task_id)
        if snapshot.bagged:
            raise Problem(409, "bag_release_not_collectable",
                          "bag-delivery tasks cannot be collected directly")

    confirmed = reconcile_tasks(database, class_id, refs, lookup_receipt)
    with transaction(database, write=True):
        # Receipt calls run outside this transaction. Check for a competing archive now.
        previous = get_archive(database, collection_id)
        if previous is not None:
            return _replay(previous, class_id, refs)
        if confirmed.pending:
            return CollectionResult(202, {"status": "pending", "pending": confirmed.pending})

        seen = set()
        for item in confirmed.items:
            product = item["product_id"]
            if product in seen:
                raise Problem(409, "product_conflict", "multiple tasks claim the same actual product")
            previous_collection = find_collection_for_product(database, product)
            if previous_collection is not None:
                raise Problem(409, "product_already_collected", f"product is already on collection {previous_collection}")
            seen.add(product)
        archive = ArchivedCollection(collection_id, class_id, confirmed.items)
        store_archive(database, archive)
        return CollectionResult(200, archive.to_wire())
