import json

from dispatch.matching import find_complete_assignment
from dispatch.preview import build_batch_preview
from dispatch.release_payload import ReleaseSnapshot, decode_release, encode_release
from paper.history import read_sheet_origin
from protocol import Problem, canonical, identifier


def ensure_release_schema(database):
    database.execute("""
        CREATE TABLE IF NOT EXISTS releases (
            release_id TEXT PRIMARY KEY,
            snapshot TEXT NOT NULL
        )
    """)


def issue_release(database, release_id, value, delivery="direct"):
    release_id = identifier(release_id, "release_id")
    preview = build_batch_preview(database, value)
    if find_complete_assignment(preview.candidates) is None:
        raise Problem(409, "no_complete_assignment", "the batch cannot be completed on distinct sheets")

    snapshot = ReleaseSnapshot(
        release_id=release_id,
        class_id=preview.batch.class_id,
        tasks=preview.task_views(),
        papers={paper_id: read_sheet_origin(database, paper_id).to_wire()
                for paper_id in preview.batch.sheets},
        candidates=preview.candidates,
        delivery=delivery,
    )
    encoded = canonical(encode_release(snapshot))
    previous = database.execute(
        "SELECT snapshot FROM releases WHERE release_id = ?", (release_id,)
    ).fetchone()
    if previous is not None:
        if previous["snapshot"] != encoded:
            raise Problem(409, "release_conflict", "release number already identifies a different batch")
        return snapshot

    database.execute("INSERT INTO releases VALUES (?, ?)", (release_id, encoded))
    return snapshot


def get_release(database, release_id):
    row = database.execute(
        "SELECT snapshot FROM releases WHERE release_id = ?", (release_id,)
    ).fetchone()
    if row is None:
        raise Problem(404, "release_not_found", f"unknown release {release_id}")
    return decode_release(json.loads(row["snapshot"]))


def find_released_task(database, release_id, task_id):
    snapshot = get_release(database, release_id)
    if task_id not in snapshot.tasks:
        raise Problem(404, "task_not_found", f"unknown task {task_id} on release {release_id}")
    return snapshot, snapshot.tasks[task_id]
