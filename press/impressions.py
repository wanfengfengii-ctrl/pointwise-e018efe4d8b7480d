from dataclasses import dataclass

from press.intake import load_received_release
from press.operations import OperationRequest, check_operation_replay
from press.selection import choose_sheet
from protocol import transaction


@dataclass(frozen=True)
class ImpressionRecord:
    press_order: int
    operation: str
    release_id: str
    task_id: str
    requested_paper: str | None
    class_id: str
    paper_id: str
    product_id: str
    front_revision: str
    back_revision: str

    def operation_request(self):
        return OperationRequest(self.operation, self.release_id, self.task_id, self.requested_paper)


def ensure_impression_schema(database):
    database.execute("""
        CREATE TABLE IF NOT EXISTS impressions (
            press_order INTEGER PRIMARY KEY,
            operation TEXT NOT NULL UNIQUE,
            release_id TEXT NOT NULL REFERENCES received_releases (release_id),
            task_id TEXT NOT NULL,
            requested_paper TEXT,
            class_id TEXT NOT NULL,
            paper_id TEXT NOT NULL UNIQUE,
            product_id TEXT NOT NULL UNIQUE,
            front_revision TEXT NOT NULL,
            back_revision TEXT NOT NULL,
            UNIQUE (release_id, task_id)
        )
    """)


def read_impression(database, operation):
    row = database.execute(
        "SELECT * FROM impressions WHERE operation = ?", (operation,)
    ).fetchone()
    return ImpressionRecord(**dict(row)) if row is not None else None


def find_task_impression(database, release_id, task_id):
    row = database.execute(
        "SELECT * FROM impressions WHERE release_id = ? AND task_id = ?", (release_id, task_id)
    ).fetchone()
    return ImpressionRecord(**dict(row)) if row is not None else None


def find_product_impression(database, product_id):
    row = database.execute(
        "SELECT * FROM impressions WHERE product_id = ?", (product_id,)
    ).fetchone()
    return ImpressionRecord(**dict(row)) if row is not None else None


def commit_impression(database, request):
    with transaction(database, write=True):
        previous = read_impression(database, request.operation)
        if previous is not None:
            check_operation_replay(previous.operation_request(), request)
            return previous

        snapshot = load_received_release(database, request.release_id)
        completed = {row["task_id"] for row in database.execute(
            "SELECT task_id FROM impressions WHERE release_id = ?", (request.release_id,)
        )}
        used = {row["paper_id"] for row in database.execute("SELECT paper_id FROM impressions")
                if row["paper_id"] in snapshot.papers}
        paper_id = choose_sheet(snapshot, request.task_id, request.requested_paper, completed, used)
        task = snapshot.tasks[request.task_id]
        product_id = f"copy-{request.operation}"
        row = database.execute("""
            INSERT INTO impressions (
                operation, release_id, task_id, requested_paper, class_id,
                paper_id, product_id, front_revision, back_revision
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING *
        """, (
            request.operation, request.release_id, request.task_id, request.requested_paper,
            snapshot.class_id, paper_id, product_id,
            snapshot.papers[paper_id]["front_revision"], task["back"]["revision"],
        )).fetchone()
        return ImpressionRecord(**dict(row))
