from protocol import fields, identifier, invalid
from proof.zones import GridSize, parse_named_zones


SUPPORTED_DIRECTIONS = (0, 1, 2, 3)


def normalize_direction(value):
    if type(value) is not int or value not in SUPPORTED_DIRECTIONS:
        raise invalid("direction must be 0, 1, 2 or 3 clockwise quarter-turns")
    return value


def validate_edition(value):
    fields(value, ("edition", "revision", "direction", "size", "zones"))
    size = GridSize.from_wire(value["size"])
    return {
        "edition": identifier(value["edition"], "edition"),
        "revision": identifier(value["revision"], "revision"),
        "direction": normalize_direction(value["direction"]),
        "size": size,
        "zones": parse_named_zones(value["zones"], size),
    }
