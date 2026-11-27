from dataclasses import dataclass

from paper.availability import describe_availability
from paper.orientation import normalize_cells, oriented_shape
from proof.zones import contains_cells


@dataclass(frozen=True)
class CandidateAssessment:
    paper_id: str
    reason: str | None

    @property
    def eligible(self):
        return self.reason is None


def assess_candidate(task, availability):
    back = task.back
    if task.front_revision != availability.front_revision:
        reason = "front_revision"
    elif oriented_shape(back.size, back.direction) != availability.basis_size:
        reason = "basis_size"
    else:
        required = normalize_cells(back.zones[task.zone].cells, back.size, back.direction)
        reason = None if contains_cells(availability.basis_cells, required) else "back_cells"
    return CandidateAssessment(availability.paper_id, reason)


def build_candidate_graph(batch):
    availability = [describe_availability(sheet) for sheet in batch.sheets.values()]
    candidates = {}
    rejections = {}
    for task_id, task in batch.tasks.items():
        assessments = [assess_candidate(task, sheet) for sheet in availability]
        candidates[task_id] = [entry.paper_id for entry in assessments if entry.eligible]
        rejections[task_id] = {entry.paper_id: entry.reason for entry in assessments if not entry.eligible}
    return candidates, rejections
