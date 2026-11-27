from collections import deque


def _extend(graph, root, owners, assigned):
    queue = deque([root])
    reached = {root}
    parent = {}
    while queue:
        task = queue.popleft()
        for paper in sorted(graph[task]):
            if paper in parent:
                continue
            parent[paper] = task
            incumbent = owners.get(paper)
            if incumbent is None:
                # Reassign the tasks along the path back to the unmatched task.
                while paper is not None:
                    task = parent[paper]
                    previous = assigned.get(task)
                    assigned[task] = paper
                    owners[paper] = task
                    paper = previous
                return True
            if incumbent not in reached:
                reached.add(incumbent)
                queue.append(incumbent)
    return False


def find_complete_assignment(graph):
    """Return a matching for all task keys, or None when no such matching exists."""
    owners, assigned = {}, {}
    for task in sorted(graph):
        if not _extend(graph, task, owners, assigned):
            return None
    return assigned
