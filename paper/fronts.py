import json
from dataclasses import dataclass

from paper.orientation import oriented_shape
from proof.editions import get_revision
from proof.validation import normalize_direction
from proof.zones import GridSize, parse_cells, write_cells
from protocol import Problem, canonical, fields, identifier


@dataclass(frozen=True)
class SourceSheet:
    paper_id: str
    front_revision: str
    size: GridSize
    direction: int
    available: frozenset[tuple[int, int]]

    @classmethod
    def from_wire(cls, value):
        fields(value, ("paper_id", "front_revision", "size", "direction", "available"))
        size = GridSize.from_wire(value["size"])
        return cls(
            paper_id=identifier(value["paper_id"], "paper_id"),
            front_revision=identifier(value["front_revision"], "front_revision"),
            size=size,
            direction=normalize_direction(value["direction"]),
            available=parse_cells(value["available"], size),
        )

    def to_wire(self):
        return {
            "paper_id": self.paper_id,
            "front_revision": self.front_revision,
            "size": self.size.to_wire(),
            "direction": self.direction,
            "available": write_cells(self.available),
        }


def ensure_sheet_schema(database):
    database.execute("""
        CREATE TABLE IF NOT EXISTS source_sheets (
            paper_id TEXT PRIMARY KEY,
            front_revision TEXT NOT NULL REFERENCES revisions (revision),
            data TEXT NOT NULL
        )
    """)


def register_sheet(database, value):
    sheet = SourceSheet.from_wire(value)
    front = get_revision(database, sheet.front_revision)
    if oriented_shape(sheet.size, sheet.direction) != oriented_shape(front.size, front.direction):
        raise Problem(409, "paper_orientation", "oriented paper size differs from its front proof")

    encoded = canonical(sheet.to_wire())
    previous = database.execute(
        "SELECT data FROM source_sheets WHERE paper_id = ?", (sheet.paper_id,)
    ).fetchone()
    if previous is not None:
        if previous["data"] != encoded:
            raise Problem(409, "paper_conflict", "paper number already identifies another registration")
        return sheet

    database.execute("INSERT INTO source_sheets VALUES (?, ?, ?)",
                     (sheet.paper_id, sheet.front_revision, encoded))
    return sheet


def get_sheet(database, paper_id):
    row = database.execute(
        "SELECT data FROM source_sheets WHERE paper_id = ?", (paper_id,)
    ).fetchone()
    if row is None:
        raise Problem(404, "paper_not_found", f"unknown paper {paper_id}")
    return SourceSheet.from_wire(json.loads(row["data"]))
