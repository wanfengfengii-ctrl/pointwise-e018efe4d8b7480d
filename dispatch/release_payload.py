from dataclasses import dataclass

from paper.fronts import SourceSheet
from proof.editions import EditionRevision
from proof.validation import validate_edition
from protocol import array, fields, identifier, invalid


@dataclass(frozen=True)
class ReleaseSnapshot:
    release_id: str
    class_id: str
    tasks: dict[str, dict]
    papers: dict[str, dict]
    candidates: dict[str, list[str]]
    delivery: str = "direct"

    @property
    def bagged(self):
        return self.delivery == "bag"


def encode_release(snapshot):
    encoded = {
        "version": 1,
        "release_id": snapshot.release_id,
        "class_id": snapshot.class_id,
        "tasks": snapshot.tasks,
        "papers": snapshot.papers,
        "candidates": snapshot.candidates,
    }
    # Direct releases keep the original V1 payload byte-for-byte.
    if snapshot.bagged:
        encoded["delivery"] = "bag"
    return encoded


def _decode_tasks(raw):
    if not isinstance(raw, dict) or not raw:
        raise invalid("a release requires a task map")
    tasks = {}
    for task_id, task in sorted(raw.items()):
        identifier(task_id, "task_id")
        fields(task, ("front_revision", "back", "zone"))
        front = identifier(task["front_revision"], "front_revision")
        back = EditionRevision(**validate_edition(task["back"]))
        zone = identifier(task["zone"], "zone")
        if zone not in back.zones:
            raise invalid(f"release task {task_id} refers to an unknown zone")
        tasks[task_id] = {"front_revision": front, "back": back.to_wire(), "zone": zone}
    return tasks


def _decode_papers(raw):
    if not isinstance(raw, dict) or not raw:
        raise invalid("a release requires a paper map")
    papers = {}
    for paper_id, paper in sorted(raw.items()):
        fields(paper, ("paper_id", "front_revision", "front_edition", "direction", "size", "available"))
        material = dict(paper)
        edition = identifier(material.pop("front_edition"), "front_edition")
        sheet = SourceSheet.from_wire(material)
        if paper_id != sheet.paper_id:
            raise invalid("release paper key differs from its original number")
        papers[paper_id] = {**sheet.to_wire(), "front_edition": edition}
    return papers


def decode_release(value):
    fields(value, ("version", "release_id", "class_id", "tasks", "papers", "candidates"), ("delivery",))
    if type(value["version"]) is not int or value["version"] != 1:
        raise invalid("unsupported release version")
    delivery = value.get("delivery", "direct")
    if delivery not in ("direct", "bag"):
        raise invalid("delivery must be direct or bag")
    release_id = identifier(value["release_id"], "release_id")
    class_id = identifier(value["class_id"], "class_id")
    tasks = _decode_tasks(value["tasks"])
    papers = _decode_papers(value["papers"])
    raw = value["candidates"]
    if not isinstance(raw, dict) or raw.keys() != tasks.keys():
        raise invalid("candidate map must cover precisely the release tasks")

    candidates = {}
    for task_id, task in tasks.items():
        names = [identifier(item, "candidate paper") for item in array(raw[task_id], "candidates")]
        if len(set(names)) != len(names):
            raise invalid(f"repeated candidate for task {task_id}")
        for name in names:
            if name not in papers or papers[name]["front_revision"] != task["front_revision"]:
                raise invalid(f"invalid candidate reference {name} for task {task_id}")
        candidates[task_id] = sorted(names)
    return ReleaseSnapshot(release_id, class_id, tasks, papers, candidates, delivery)
