import json

from dispatch.release_payload import decode_release, encode_release
from protocol import Problem, canonical


def ensure_intake_schema(database):
    database.execute("""
        CREATE TABLE IF NOT EXISTS received_releases (
            release_id TEXT PRIMARY KEY,
            snapshot TEXT NOT NULL
        )
    """)


def receive_release(database, snapshot):
    encoded = canonical(encode_release(snapshot))
    row = database.execute(
        "SELECT snapshot FROM received_releases WHERE release_id = ?", (snapshot.release_id,)
    ).fetchone()
    if row is not None:
        if row["snapshot"] != encoded:
            raise Problem(409, "received_conflict", "the press already holds another copy of this release")
        return
    database.execute("INSERT INTO received_releases VALUES (?, ?)", (snapshot.release_id, encoded))


def load_received_release(database, release_id):
    row = database.execute(
        "SELECT snapshot FROM received_releases WHERE release_id = ?", (release_id,)
    ).fetchone()
    if row is None:
        raise Problem(404, "release_not_received", f"release {release_id} is not installed at the press")
    return decode_release(json.loads(row["snapshot"]))
