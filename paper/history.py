from dataclasses import dataclass

from paper.fronts import SourceSheet, get_sheet
from proof.editions import get_revision


@dataclass(frozen=True)
class SheetOrigin:
    sheet: SourceSheet
    front_edition: str

    def to_wire(self):
        return {**self.sheet.to_wire(), "front_edition": self.front_edition}


def read_sheet_origin(database, paper_id):
    sheet = get_sheet(database, paper_id)
    revision = get_revision(database, sheet.front_revision)
    return SheetOrigin(sheet, revision.edition)
