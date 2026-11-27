from dataclasses import dataclass

from paper.fronts import SourceSheet, get_sheet
from proof.editions import EditionRevision, get_current_revision, get_revision
from protocol import Problem, array, fields, identifier, invalid


@dataclass(frozen=True)
class PrintTask:
    task_id: str
    front_revision: str
    back: EditionRevision
    zone: str


@dataclass(frozen=True)
class BatchRequest:
    class_id: str
    tasks: dict[str, PrintTask]
    sheets: dict[str, SourceSheet]


def _resolve_task(database, value):
    fields(value, ("task_id", "front_revision", "zone"), ("back_revision", "back_edition"))
    task = identifier(value["task_id"], "task_id")
    front_id = identifier(value["front_revision"], "front_revision")
    zone = identifier(value["zone"], "zone")
    if ("back_revision" in value) == ("back_edition" in value):
        raise invalid("supply one of back_revision and back_edition")
    if "back_revision" in value:
        back = get_revision(database, identifier(value["back_revision"], "back_revision"))
    else:
        back = get_current_revision(database, identifier(value["back_edition"], "back_edition"))
    if zone not in back.zones:
        raise Problem(404, "zone_not_found", f"unknown zone {zone} on revision {back.revision}")
    get_revision(database, front_id)
    return PrintTask(task, front_id, back, zone)


def resolve_batch_request(database, value):
    fields(value, ("class_id", "tasks", "paper_ids"))
    class_id = identifier(value["class_id"], "class_id")
    raw_tasks = array(value["tasks"], "tasks")
    paper_ids = [identifier(item, "paper_id") for item in array(value["paper_ids"], "paper_ids")]
    if not raw_tasks or not paper_ids:
        raise invalid("a batch requires at least one task and one original sheet")
    if len(set(paper_ids)) != len(paper_ids):
        raise invalid("duplicate paper_id in a batch")

    tasks = {}
    for raw in raw_tasks:
        task = _resolve_task(database, raw)
        if task.task_id in tasks:
            raise invalid(f"duplicate task_id {task.task_id}")
        tasks[task.task_id] = task
    sheets = {paper_id: get_sheet(database, paper_id) for paper_id in sorted(paper_ids)}
    return BatchRequest(class_id, dict(sorted(tasks.items())), sheets)
