import json
from dataclasses import dataclass

from proof.validation import validate_edition
from proof.zones import GridSize, NamedZone
from protocol import Problem, canonical


@dataclass(frozen=True)
class EditionRevision:
    edition: str
    revision: str
    direction: int
    size: GridSize
    zones: dict[str, NamedZone]

    def to_wire(self):
        return {
            "edition": self.edition,
            "revision": self.revision,
            "direction": self.direction,
            "size": self.size.to_wire(),
            "zones": {name: zone.to_wire() for name, zone in self.zones.items()},
        }


def ensure_revision_schema(database):
    database.executescript("""
        CREATE TABLE IF NOT EXISTS revisions (
            revision TEXT PRIMARY KEY,
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS current_editions (
            edition TEXT PRIMARY KEY,
            revision TEXT NOT NULL REFERENCES revisions (revision)
        );
    """)


def import_revision(database, value):
    """Register a revision within the caller's write transaction."""
    revision = EditionRevision(**validate_edition(value))
    encoded = canonical(revision.to_wire())
    previous = database.execute(
        "SELECT data FROM revisions WHERE revision = ?", (revision.revision,)
    ).fetchone()
    if previous is not None:
        if previous["data"] != encoded:
            raise Problem(409, "revision_conflict", "revision already identifies a different proof")
        return revision

    database.execute("INSERT INTO revisions VALUES (?, ?)", (revision.revision, encoded))
    database.execute("""
        INSERT INTO current_editions VALUES (?, ?)
        ON CONFLICT(edition) DO UPDATE SET revision = excluded.revision
    """, (revision.edition, revision.revision))
    return revision


def get_revision(database, revision_id):
    row = database.execute(
        "SELECT data FROM revisions WHERE revision = ?", (revision_id,)
    ).fetchone()
    if row is None:
        raise Problem(404, "revision_not_found", f"unknown revision {revision_id}")
    return EditionRevision(**validate_edition(json.loads(row["data"])))


def get_current_revision(database, edition):
    row = database.execute(
        "SELECT revision FROM current_editions WHERE edition = ?", (edition,)
    ).fetchone()
    if row is None:
        raise Problem(404, "edition_not_found", f"unknown edition {edition}")
    return get_revision(database, row["revision"])
