from proof.validation import normalize_direction
from proof.zones import GridSize


def oriented_shape(size, direction):
    if normalize_direction(direction) in (1, 3):
        return GridSize(size.height, size.width)
    return size


def normalize_cells(cells, size, direction):
    direction = normalize_direction(direction)
    if direction == 0:
        return frozenset(cells)
    if direction == 1:
        return frozenset((size.height - 1 - y, x) for x, y in cells)
    if direction == 2:
        return frozenset((size.width - 1 - x, size.height - 1 - y) for x, y in cells)
    return frozenset((y, size.width - 1 - x) for x, y in cells)
