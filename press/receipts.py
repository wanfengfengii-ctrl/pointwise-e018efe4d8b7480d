from dataclasses import asdict, dataclass
from pathlib import Path

from press.impressions import ImpressionRecord, find_task_impression, read_impression
from protocol import connect


@dataclass(frozen=True)
class Receipt:
    operation: str
    release_id: str
    task_id: str
    class_id: str
    paper_id: str
    product_id: str
    front_revision: str
    back_revision: str
    press_order: int

    @classmethod
    def from_impression(cls, impression: ImpressionRecord):
        return cls(
            operation=impression.operation,
            release_id=impression.release_id,
            task_id=impression.task_id,
            class_id=impression.class_id,
            paper_id=impression.paper_id,
            product_id=impression.product_id,
            front_revision=impression.front_revision,
            back_revision=impression.back_revision,
            press_order=impression.press_order,
        )

    def to_wire(self):
        return asdict(self)


def get_receipt(database, operation):
    impression = read_impression(database, operation)
    return Receipt.from_impression(impression) if impression is not None else None


def locate_receipt_operation(database_path, release_id, task_id):
    if not Path(database_path).is_file():
        return None
    with connect(database_path, readonly=True) as database:
        table = database.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'impressions'"
        ).fetchone()
        if table is None:
            return None
        impression = find_task_impression(database, release_id, task_id)
        return impression.operation if impression is not None else None
