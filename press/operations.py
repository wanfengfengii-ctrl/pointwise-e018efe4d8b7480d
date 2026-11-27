from dataclasses import dataclass

from protocol import Problem, fields, identifier, invalid


@dataclass(frozen=True)
class OperationRequest:
    operation: str
    release_id: str
    task_id: str
    requested_paper: str | None


def normalize_operation(value, snapshot_id=None):
    fields(value, ("operation", "task_id"), ("release_id", "release", "paper_id"))
    if ("release" in value) == ("release_id" in value):
        raise invalid("supply one of release and release_id")
    release_id = snapshot_id if "release" in value else value["release_id"]
    paper = value.get("paper_id")
    return OperationRequest(
        operation=identifier(value["operation"], "operation"),
        release_id=identifier(release_id, "release_id"),
        task_id=identifier(value["task_id"], "task_id"),
        requested_paper=None if paper is None else identifier(paper, "paper_id"),
    )


def check_operation_replay(original, request):
    if original != request:
        raise Problem(409, "operation_conflict", "operation number already has different parameters")
