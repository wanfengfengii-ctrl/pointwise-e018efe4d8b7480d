from dataclasses import dataclass

from dispatch.eligibility import build_candidate_graph
from dispatch.jobs import BatchRequest, resolve_batch_request
from proof.previews import build_proof_preview


@dataclass(frozen=True)
class BatchPreview:
    batch: BatchRequest
    candidates: dict[str, list[str]]
    rejections: dict[str, dict[str, str]]

    def task_views(self):
        return {
            task_id: {
                "front_revision": task.front_revision,
                "back": build_proof_preview(task.back).to_wire(),
                "zone": task.zone,
            }
            for task_id, task in self.batch.tasks.items()
        }

    def to_wire(self):
        return {
            "class_id": self.batch.class_id,
            "tasks": self.task_views(),
            "candidates": self.candidates,
            "rejections": self.rejections,
        }


def build_batch_preview(database, value):
    batch = resolve_batch_request(database, value)
    candidates, rejections = build_candidate_graph(batch)
    return BatchPreview(batch, candidates, rejections)
