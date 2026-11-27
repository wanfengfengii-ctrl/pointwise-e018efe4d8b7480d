from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ProofPreview:
    edition: str
    revision: str
    direction: int
    size: list[int]
    zones: dict[str, list[list[int]]]

    def to_wire(self):
        return asdict(self)


def build_proof_preview(revision):
    return ProofPreview(**revision.to_wire())
