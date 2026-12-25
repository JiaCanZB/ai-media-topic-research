"""独立离线入口：采集交接 → 五维研究 → 原创选题建议（无发布权限）。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import VERSION
from .artifacts import (CONTRACT, ContractError, canonical, check, digest, envelope, load_handoff,
                        parse_json, read, render_md, write_once)
from .creative import IDEAS
from .planning import write_plan
from .radar import LABELS, render_radar
from .scoring import AXES, WEIGHTS, evaluate, load_context

LABEL_STATUS = {"ready_for_ops": "有可交接的原创候选",
                "awaiting_evidence": "待补证，不推荐、不打断人",
                "isolated": "隔离本次交接，随结果汇总"}
REASONS = {
    "ambiguous_target": "主号同范围有多组完整基线", "missing_target": "缺少本次主号的同源增长基线",
    "small_target_sample": "本次主号独立观众少于 100", "collector_isolation": "采集交接含未解隔离记录",
    "no_qualified_topic": "没有通过全部证据和执行闸门的题", "tied_topics": "前两名同分，暂不选中",
    "missing_publication_age": "缺发布时间，无法比较累积曝光年龄", "different_platform_or_cohort": "平台或经营流量不适配",
    "different_audience": "受众契合度低于 60%", "no_rights": "素材权利不可用",
    "execution_unconfirmed": "素材授权、成本或拍摄时间待核", "assets_not_ready": "素材不可用",
    "over_budget_or_time": "超预算或时间", "incomplete_or_small_sample": "缺证、观察量不足或可比组不足",
    "below_threshold": "加权评分低于 3.40",
}
COMMENT_HINTS = {"lighting": "用一盏固定灯做自摄对照", "steps": "把可复现步骤压成三个动作",
                 "tools": "先交代观众能复现的工具", "comparison": "对比只改变一个观察变量",
                 "quality": "只描述可见差异，不代替鉴定"}


def rows_table(rows):
    lines = ["| 原创题型 | 受众 | 点赞/收藏 | 评论 | 播放/触达 | 执行 | 综合/5 | 处理 |",
             "|---|---:|---:|---:|---:|---:|---:|---|"]
    for row in rows:
        axes = " | ".join("缺证" if row["scores"][k] is None else str(row["scores"][k]) for k in AXES)
        total = "缺证" if row["score"] is None else f'{row["score"]:.2f}'
        why = "通过候选闸门" if not row["issues"] else "、".join(REASONS[x] for x in row["issues"])
        lines.append(f'| {IDEAS[row["prototype"]]["title"]} | {axes} | {total} | {why} |')
    return "\n".join(lines)


def report(target, rows, baseline, status, reason):
    p = (f'{LABEL_STATUS[status]}。{REASONS[reason] + "。" if reason else ""}\n\n'
         f'范围：{target["platform"]}，UTC {target["start"]} 至 {target["end"]}，{target["cohort"]}。\n\n'
         '比较只在同组、同口径中进行；相对 1–5 分不是占比。缺失不当作零，也不把热度当涨粉或成交。'
         '常规缺证只记录随结果汇总；本工具不发通知、不发布。')
    if baseline is not None:
        p += (f'\n\n目标基线：{baseline["follows"]}/{baseline["viewers"]}，'
              f'每千独立观众新增关注 {baseline["follows_per_1000_unique_viewers"]:g}。')
    return p + "\n\n" + rows_table(rows)


def run(transfer_path: Path, context_path: Path, out: Path, *, compare_limits=None) -> dict:
    transfer, snapshot, transfer_ref, snapshot_ref = load_handoff(transfer_path)
    ctx = load_context(parse_json(read(context_path)), transfer, snapshot_ref)
    if compare_limits is not None:
        return write_plan(snapshot["data"], ctx, transfer_ref, compare_limits, out, REASONS)
    project, revision = transfer["project"], transfer["revision"]
    mode = snapshot["data"]["mode"]
    target = ctx["target"]
    rows, baseline, selected, status, reason = evaluate(snapshot["data"], ctx)
    context_digest = digest(canonical(ctx))
    directory = out / project / revision / ("topic-" + digest(canonical(
        [CONTRACT, context_digest, transfer_ref["sha256"]]
    )))
    common = {"contract": CONTRACT, "mode": mode, "snapshot": snapshot_ref, "transfer": transfer_ref}
    first = selected or (rows[0] if rows else None)
    if selected:
        radar_title = IDEAS[selected["prototype"]]["title"]
    else:
        radar_title = "诊断参考，未推荐"
    radar = write_once(
        directory, "topic-radar.svg",
        render_radar(first["scores"] if first else dict.fromkeys(AXES), radar_title).encode()
    )
    ranking_data = {**common, "status": status, "hold_reason": reason, "context_sha256": context_digest,
                    "weights_percent": WEIGHTS, "baseline": baseline, "ranked": rows, "radar": radar,
                    "publish": False}
    ranking = write_once(directory, "topic-ranking.md", render_md(
        "topic-ranking", project, revision, ranking_data, report(target, rows, baseline, status, reason)))
    winner, card = None, None
    if selected:
        idea = IDEAS[selected["prototype"]]
        known = {r["evidence"] for r in snapshot["data"]["records"] if type(r.get("value")) is int}
        winning_refs = sorted((set(selected["comparison_evidence"]) & known) | set(baseline["evidence"]))
        check(set(selected["evidence"]) <= set(winning_refs), "winning_reference_is_missing")
        winner = {**{k: target[k] for k in ("platform", "account", "start", "end", "cohort")},
                  "topic_id": selected["topic_id"], "score": selected["score"],
                  "title": idea["title"], "angle": idea["angle"],
                  "objective": "follows_per_1000_unique_viewers", "evidence": winning_refs}
        signals = [COMMENT_HINTS[x] for x in selected["comment_themes"]]
        body = "\n".join([
            f'## {idea["title"]}', "", idea["angle"], "", "### 自有或获许可的素材",
            *(f'- {x}' for x in idea["assets"]), "", "### 拍摄计划",
            *(f'- {x}' for x in idea["shots"]), "",
            "### 下期验证", idea["experiment"], "",
            *(["### 去标识的讨论方向", *(f'- {x}' for x in signals), ""] if signals else []),
            "建议只供内部创作，未通过发布授权。不要使用对标素材、原话或个人信息。",
        ])
        card_data = {**common, "winner": winner, "radar": radar, "assets": idea["assets"],
                     "shots": idea["shots"], "experiment": idea["experiment"], "ranking": rows,
                     "ranking_ref": ranking, "publish": False}
        card = write_once(directory, "topic-card.md", render_md("topic-card", project, revision, card_data, body))
    body = f'{LABEL_STATUS[status]}。绑定采集快照与回执；不授权发布。'
    handoff_data = {**common, "status": status, "winner": winner, "card": card}
    handoff = write_once(directory, "topic-handoff.md", render_md("topic-handoff", project, revision, handoff_data, body))
    checked = envelope(read(directory / handoff["file"]), "topic-handoff")
    check((checked["project"], checked["revision"], checked["data"]) ==
          (project, revision, handoff_data), "topic_handoff_readback_mismatch")
    return {"status": status, "project": project, "revision": revision, "directory": str(directory),
            "handoff": handoff, "ranking": ranking, "card": card, "radar": radar, "hold_reason": reason, "publish": False}


def limit_value(raw):
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 6:
        raise argparse.ArgumentTypeError("预算与分钟请填写非负整数")
    return int(raw)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version="v" + VERSION)
    p.add_argument("--transfer", required=True, type=Path, help="采集仓的一对匿名 Markdown 中的 02-transfer.md")
    p.add_argument("--evidence", required=True, type=Path, help="同项目、同修订的白名单聚合上下文 JSON")
    p.add_argument("--authorized-evidence", action="store_true",
                   help="声明输入仅含可用的授权或合成聚合数据，不授予其它权限")
    p.add_argument("--out", required=True, type=Path, help="本地输出目录（不提交实际运行产物）")
    p.add_argument("--compare-limits", type=limit_value, nargs=2, metavar=("元", "分钟"), action="append",
                   help="仅比较收紧预算和工时后的选题，最多 8 组，不生成 Ops 交接")
    args = p.parse_args()
    if not args.authorized_evidence:
        p.error("需要 --authorized-evidence，确认附带画像与讨论标签为授权或合成聚合信息。")
    try:
        output = run(args.transfer, args.evidence, args.out, compare_limits=args.compare_limits)
    except ContractError as exc:
        p.exit(2, f"选题交接已安全停止：{exc}。\n")
    except (OSError, ValueError, KeyError, TypeError, UnicodeError, OverflowError, RecursionError):
        p.exit(2, "选题交接已安全停止：无法读取或校验输入产物。\n")
    print(json.dumps(output, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
