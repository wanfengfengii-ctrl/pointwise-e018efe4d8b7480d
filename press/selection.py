from dispatch.matching import find_complete_assignment
from protocol import Problem


def choose_sheet(snapshot, task_id, requested_paper, completed_tasks, used_papers):
    if task_id not in snapshot.tasks:
        raise Problem(404, "task_not_found", f"unknown task {task_id} on release {snapshot.release_id}")
    if task_id in completed_tasks:
        raise Problem(409, "task_already_pressed", "task already has an actual product")

    available = [paper for paper in snapshot.candidates[task_id] if paper not in used_papers]
    if requested_paper is not None:
        if requested_paper not in available:
            raise Problem(409, "paper_unavailable", "specified paper is used or incompatible with this task")
        available = [requested_paper]
    if not available:
        raise Problem(409, "paper_unavailable", "no unused candidate for this task")

    for paper in available:
        remaining = {
            other: [candidate for candidate in candidates if candidate not in used_papers and candidate != paper]
            for other, candidates in snapshot.candidates.items()
            if other != task_id and other not in completed_tasks
        }
        if find_complete_assignment(remaining) is not None:
            return paper
    raise Problem(409, "choice_strands_batch", "this choice would leave the remaining tasks without a complete assignment")
