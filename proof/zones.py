from dataclasses import dataclass

from protocol import array, identifier, invalid


@dataclass(frozen=True)
class GridSize:
    width: int
    height: int

    @classmethod
    def from_wire(cls, value):
        pair = array(value, "size")
        if len(pair) != 2 or any(type(side) is not int or side <= 0 for side in pair):
            raise invalid("size requires two positive integer sides")
        return cls(*pair)

    def to_wire(self):
        return [self.width, self.height]


@dataclass(frozen=True)
class NamedZone:
    name: str
    cells: frozenset[tuple[int, int]]

    def to_wire(self):
        return write_cells(self.cells)


def parse_cells(value, size):
    cells = set()
    for cell in array(value, "cells"):
        if not isinstance(cell, list) or len(cell) != 2 or any(type(n) is not int for n in cell):
            raise invalid("each cell requires two integers")
        x, y = cell
        if not (0 <= x < size.width and 0 <= y < size.height):
            raise invalid(f"cell {cell} is outside the input size")
        cells.add((x, y))
    return frozenset(cells)


def write_cells(cells):
    return [list(cell) for cell in sorted(cells)]


def parse_named_zones(value, size):
    if not isinstance(value, dict) or not value:
        raise invalid("zones requires at least one named zone")
    return {
        identifier(name, "zone"): NamedZone(name, parse_cells(value[name], size))
        for name in sorted(value)
    }


def contains_cells(available, required):
    return required <= available
