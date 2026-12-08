"""Who counts together, and which groups may be shown (NFR-PRV-14, AD-33). Pure functions.

Two protections work together. When a survey is published, departments with fewer than k people are joined with their
parent department, so already the stored group of a response never stands for a handful of people. When results are
shown, groups with fewer than k responses are hidden, and one more group if the hidden ones could be calculated by
subtracting the visible ones from the total.
"""

from collections import defaultdict


def subtree(departments, roots) -> set[int]:
    """The departments and all their sub-departments."""
    children = defaultdict(list)
    for d in departments:
        children[d.parent_id].append(d.id)
    found, stack = set(), list(roots)
    while stack:
        current = stack.pop()
        if current not in found:
            found.add(current)
            stack.extend(children[current])
    return found


def build_groups(departments, audience: set[int], people: dict[int, int], k: int) -> dict[int, int | None]:
    """{department: group}. A group is named after its top department and has at least k people. ``None`` is the group
    of everyone who fits nowhere else; it is either empty or has at least k people too."""
    parent = {d.id: d.parent_id if d.parent_id in audience else None for d in departments if d.id in audience}

    def depth(department_id) -> int:
        steps = 0
        while (department_id := parent[department_id]) is not None:
            steps += 1
        return steps

    members = {d: [d] for d in parent}
    size = {d: people.get(d, 0) for d in parent}
    rest: list[int] = []
    for d in sorted(parent, key=lambda x: (-depth(x), x)):  # from the leaves to the top
        if size[d] >= k:
            continue
        if parent[d] is None:
            rest += members.pop(d)
        else:
            members[parent[d]] += members.pop(d)
            size[parent[d]] += size[d]
    left = sum(people.get(d, 0) for d in rest)
    while members and 0 < left < k:
        smallest = min(members, key=lambda g: (size[g], g))
        rest += members.pop(smallest)
        left += size[smallest]
    return {d: g for g, ds in members.items() for d in ds} | {d: None for d in rest}


def visible(counts: dict[int | None, int], k: int, among: set[int] | None = None) -> set[int]:
    """The groups whose figures may be shown next to the total of ``counts``."""
    shown = {g for g, n in counts.items() if g is not None and n >= k and (among is None or g in among)}
    hidden = sum(n for g, n in counts.items() if g not in shown)
    while shown and 0 < hidden < k:
        smallest = min(shown, key=lambda g: (counts[g], g))
        shown.remove(smallest)
        hidden += counts[smallest]
    return shown
