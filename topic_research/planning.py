"""Re-score a frozen batch under tighter limits, without generating a handoff."""
from .artifacts import canonical, check, digest, render_md, write_once
from .creative import IDEAS
from .scoring import evaluate


def compare(snapshot, context, limits):
    original = context["limits"]
    check(1 <= len(limits) <= 8, "invalid_scenario_count")
    pairs = [(original["max_cost_cny"], original["max_minutes"])]
    for cost, minutes in limits:
        check(type(cost) is int and type(minutes) is int
              and 0 <= cost <= pairs[0][0] and 1 <= minutes <= pairs[0][1],
              "scenario_outside_original_limits")
        check((cost, minutes) not in pairs, "duplicate_scenario")
        pairs.append((cost, minutes))

    cases = []
    for cost, minutes in pairs:
        caps = {"max_cost_cny": cost, "max_minutes": minutes}
        rows, _, winner, _, reason = evaluate(snapshot, {**context, "limits": caps})
        candidates = []
        for row in rows:
            execution = row["details"]["execution"]
            price, duration = execution["cost_cny"], execution["minutes"]
            candidates.append({
                "topic_id": row["topic_id"], "title": IDEAS[row["prototype"]]["title"],
                "score": row["score"], "issues": row["issues"],
                "cost_cny": price, "minutes": duration,
                "remaining_cny": None if price is None else cost - price,
                "remaining_minutes": None if duration is None else minutes - duration,
            })
        cases.append({"limits": caps, "selection": winner["topic_id"] if winner else None,
                      "hold_reason": reason, "candidates": candidates})
    return cases


def report(cases, reasons):
    original = cases[0]["selection"]
    lines = ["仅用于拍摄排期。每次只选一题，余量为负表示超限。没有生成选题交接或发布授权。"]
    for index, case in enumerate(cases):
        caps = case["limits"]
        label = f"方案 {index}" if index else "原定方案"
        lines += ["", f'## {label} · {caps["max_cost_cny"]} 元 / {caps["max_minutes"]} 分钟', ""]
        selected = case["selection"]
        if not selected:
            lines.append("暂不选题。" + reasons[case["hold_reason"]] + "。")
        else:
            title = next(c["title"] for c in case["candidates"] if c["topic_id"] == selected)
            verdict = "首选" if not index else ("保留原题" if selected == original else "调整首选")
            lines.append(f"{verdict}《{title}》（{selected}）。")
        lines += ["", "| 题型与编号 | 综合分 | 预计元 / 分钟 | 剩余元 / 分钟 | 单题检查 |",
                  "|---|---:|---:|---:|---|"]
        for c in case["candidates"]:
            score = "缺证" if c["score"] is None else f'{c["score"]:.2f}'
            why = "、".join(reasons[x] for x in c["issues"]) or "通过"
            cost, duration, money, time = ["未知" if c[k] is None else str(c[k]) for k in
                                            ("cost_cny", "minutes", "remaining_cny", "remaining_minutes")]
            lines.append(f'| {c["title"]} ({c["topic_id"]}) | {score} | {cost} / {duration} | '
                         f'{money} / {time} | {why} |')
    return "\n".join(lines)


def write_plan(snapshot, context, transfer_ref, limits, out, reasons):
    cases = compare(snapshot, context, limits)
    data = {"contract": "topic-budget-comparison/v1", "publish": False, "planning_only": True,
            "transfer": transfer_ref, "snapshot": context["snapshot"],
            "context_sha256": digest(canonical(context)), "scenarios": cases}
    project, revision = context["project"], context["revision"]
    raw = render_md("topic-budget", project, revision, data, report(cases, reasons))
    directory = out / project / revision / ("plan-" + digest(raw))
    ref = write_once(directory, "topic-budget.md", raw)
    return {"directory": str(directory), "report": ref, "status": "planning_only", "publish": False}
