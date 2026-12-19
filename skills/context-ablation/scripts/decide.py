"""Apply the default two-point rule to unblinded, valid trials only."""

import json
import sys
from statistics import median


def decide(tasks):
    if not isinstance(tasks, dict) or not tasks:
        raise ValueError("expected scores by task")
    medians = {}
    for task, groups in tasks.items():
        if not isinstance(groups, dict) or set(groups) != {"A", "B", "C"}:
            raise ValueError(f"{task}: expected A, B and C")
        medians[task] = {}
        for group, row in groups.items():
            if not isinstance(row, dict) or set(row) != {"scores", "failures"}:
                raise ValueError(f"{task}/{group}: expected scores and failures")
            scores, failures = row["scores"], row["failures"]
            if not (
                isinstance(scores, list)
                and len(scores) == 3
                and all(type(s) in (int, float) and 0 <= s <= 10 for s in scores)
                and type(failures) is int
                and 0 <= failures <= 3
            ):
                raise ValueError(
                    f"{task}/{group}: need three scores (0–10) and a failure count (0–3)"
                )
            medians[task][group] = median(scores)

    keep = "C"
    for group in ("B", "A"):
        if all(
            medians[t][group] >= medians[t][keep] + 2
            and rows[group]["failures"] <= rows[keep]["failures"]
            for t, rows in tasks.items()
        ):
            keep = group
    return {"medians": medians, "keep": keep}


if __name__ == "__main__":
    try:
        print(json.dumps(decide(json.load(sys.stdin)), ensure_ascii=False))
    except ValueError as error:
        sys.exit(str(error))
