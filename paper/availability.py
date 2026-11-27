from dataclasses import dataclass

from paper.orientation import normalize_cells, oriented_shape
from proof.zones import GridSize, write_cells


@dataclass(frozen=True)
class SheetAvailability:
    paper_id: str
    front_revision: str
    basis_size: GridSize
    basis_cells: frozenset[tuple[int, int]]

    def to_wire(self):
        return {
            "basis_size": self.basis_size.to_wire(),
            "basis_cells": write_cells(self.basis_cells),
        }


def describe_availability(sheet):
    return SheetAvailability(
        paper_id=sheet.paper_id,
        front_revision=sheet.front_revision,
        basis_size=oriented_shape(sheet.size, sheet.direction),
        basis_cells=normalize_cells(sheet.available, sheet.size, sheet.direction),
    )
