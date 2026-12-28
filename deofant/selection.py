"""Choose the most important people for a time window."""
import math

# Penalties on the log scale of the importance score.
CATEGORY_PENALTY = 0.18
REGION_PENALTY = 0.12
MAX_CROWDING_PENALTY = 2.5


def select(people, start, end, limit=12):
    """Greedy pick by score, spread over time, categories and regions."""
    width = max(end - start, 1)
    near = width / limit
    # Spreading people out matters across millennia, sheer importance within a century.
    crowding = min(MAX_CROWDING_PENALTY, 1 + width / 3000)
    pool = []
    for p in people:
        a, b = max(p["birth"], start), min(p["death"], end)
        if a >= b:
            continue
        # Someone barely reaching into the window matters less than someone who spans it.
        visible = (b - a) / min(p["death"] - p["birth"], width)
        pool.append([p["score"] + math.log(max(visible, 0.05)), (a + b) / 2, p])
    chosen = []
    while pool and len(chosen) < limit:
        best = max(pool, key=lambda x: (x[0], x[2]["qid"]))
        pool.remove(best)
        chosen.append(best[2])
        for x in pool:
            x[0] -= crowding * math.exp(-(((x[1] - best[1]) / near) ** 2))
            x[0] -= CATEGORY_PENALTY * (x[2]["category"] == best[2]["category"])
            x[0] -= REGION_PENALTY * (x[2]["region"] is not None and x[2]["region"] == best[2]["region"])
    return sorted(chosen, key=lambda p: (p["birth"], p["death"]))
