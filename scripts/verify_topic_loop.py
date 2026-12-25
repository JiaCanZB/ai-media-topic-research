"""真实 CLI 的离线闭环验收；仅生成合成数据，不使用外部服务。"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from xml.etree import ElementTree


PROJECT = "topic-acceptance"
START = "2026-12-10T00:00:00Z"
END = "2026-12-11T00:00:00Z"
OBSERVED = "2026-12-11T00:10:00Z"
PUBLISHED = "2026-12-09T00:00:00Z"
TARGET_AUDIENCE = {"newcomer": 80, "practitioner": 10, "enthusiast": 10}
THEME = "visual_comparison"
EXPECTED_PROTOTYPE = "light_comparison"
ROOT = Path(__file__).resolve().parents[1]
VIEWS = (200, 300, 400, 500, 700, 1000, 1800)
PROTOTYPES = ("making_of", "shot_checklist", "question_hook", "making_of",
              EXPECTED_PROTOTYPE, "shot_checklist", "question_hook")
FIELD_PLAY = "video_views_snapshot"
CANDIDATE_METRICS = {FIELD_PLAY, "video_likes_snapshot", "video_favorites_snapshot", "video_comments_snapshot"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def command(cwd, module, *args, reject=False):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "TZ": "UTC",
           "OPS_TOOL": "mock", "OPS_FALLBACK_TOOL": "mock", "DEEPSEEK_ALLOW_REMOTE": "0",
           "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(
        [sys.executable, "-B", "-m", module, *(str(x) for x in args)],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=90,
    )
    if reject:
        require(result.returncode == 2, f"{module} 未拒绝无效输入")
        return None
    require(result.returncode == 0, f"{module} 未通过（{result.returncode}）：{result.stderr.strip()}")
    return json.loads(result.stdout)


def reference(path):
    return {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def artifact(directory, ref, kind, revision):
    path = directory / ref["file"]
    require(reference(path) == ref, f"{kind} 摘要不符")
    envelope = document(path)
    require(
        (envelope["schema"], envelope["kind"], envelope["project"], envelope["revision"])
        == (1, kind, PROJECT, revision),
        f"{kind} 项目或修订不符",
    )
    return envelope["data"]


def document(path):
    text = path.read_text(encoding="utf-8")
    marker = "\n```json\n"
    suffix = "\n```\n"
    require(text.count(marker) == 1 and text.endswith(suffix), "Markdown 缺少唯一数据区")
    return json.loads(text.split(marker)[1][:-len(suffix)])


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def batch():
    def timed(scope, metrics, **extra):
        return {"scope": scope, "observed": OBSERVED, "start": START, "end": END,
                "metrics": metrics, **extra}

    def page(entry, suffix):
        return [{"id": f"synthetic-page-{suffix}", "state": "ok", "entries": [entry]}]

    target = {
        "platform": "douyin", "account": "synthetic-main", "source_id": "synthetic-main-scope",
        "route": "official_authorized",
        "pages": page(timed("account", {"owner_unique_viewers_period": 400, "owner_new_follows_period": 8},
                            cohort="organic"), "main"),
    }
    sources = [target]
    for index, views in enumerate(VIEWS):
        metrics = {"visible_plays": views, "visible_likes": views * (index + 2) // 20,
                   "visible_favorites": views * (index + 1) // 50,
                   "visible_comments": views * (index + 1) // 100}
        if index == 0:
            metrics["visible_comments"] = 0
        sources.append({
            "platform": "douyin", "account": f"synthetic-reference-account-{index}",
            "source_id": f"synthetic-reference-source-{index}", "route": "manual_public",
            "pages": page(timed("post", metrics, id=f"synthetic-reference-post-{index}",
                                published=PUBLISHED, format="video"), str(index)),
        })
    return {"schema": 1, "sources": sources}


def prepare(collector, workspace, payload, *, name):
    source = workspace / f"{name}-collector.json"
    write_json(source, payload)
    imported = command(collector, "feedback.pipeline", "--public-import", source, "--authorized",
                       "--project", PROJECT, "--out", workspace / "collection")
    collected = Path(imported["directory"])
    revision = imported["revision"]
    transfer = artifact(collected, imported["transfer"], "02-transfer", revision)
    snapshot = artifact(collected, transfer["snapshot"], "01-snapshot", revision)
    require(transfer["status"] == "ready_for_ops" and snapshot["privacy"] == "project_aliases_v1",
            "合成交接未启用项目内匿名代号")
    return collected, revision, transfer, snapshot


def context(revision, transfer, snapshot):
    rows = snapshot["records"]
    owned = [r for r in rows if r["role"] == "owned"]
    require({r["definition"] for r in owned} == {"unique_viewers_window", "new_follows_window"},
            "主号基线证据不完整")
    projects = {}
    for row in rows:
        if row["role"] == "benchmark" and row["definition"] in CANDIDATE_METRICS:
            key = (row["account"], row["content_id"])
            projects.setdefault(key, {})[row["definition"]] = row
    by_views = {project[FIELD_PLAY]["value"]: project for project in projects.values() if FIELD_PLAY in project}
    require(set(by_views) == set(VIEWS), "对照内容未按合成观看量逐条匹配")
    candidates = []
    for index, views in enumerate(VIEWS):
        project = by_views[views]
        require(set(project) == CANDIDATE_METRICS, "同来源证据不全")
        candidates.append({
            "prototype": PROTOTYPES[index], "theme": THEME, "content_format": "vlog",
            "evidence": sorted(row["evidence"] for row in project.values()),
            "audience": ({"newcomer": 0, "practitioner": 20, "enthusiast": 80}
                         if index == 5 else dict(TARGET_AUDIENCE)),
            "comment_themes": ["lighting", "comparison"],
            "execution": {"rights": "pending" if index == 6 else "owned_or_cleared",
                          "assets_ready": True, "cost_cny": 0, "minutes": 15},
        })
    return {"contract": "ai-media-topic-evidence/v1", "project": PROJECT, "revision": revision,
            "snapshot": transfer["snapshot"], "candidates": candidates,
            "target": {**{k: owned[0][k] for k in ("platform", "account", "start", "end", "cohort")},
                       "audience": dict(TARGET_AUDIENCE)},
            "limits": {"max_cost_cny": 100, "max_minutes": 120}}


def run_topic(workspace, collection, context_file, case, *, reject=False):
    return command(ROOT, "topic_research", "--transfer", collection / "02-transfer.md",
                   "--evidence", context_file, "--authorized-evidence", "--out", workspace / case, reject=reject)


def inspect_topic(result, collected, expected, revision):
    folder = Path(result["directory"])
    handoff_ref = result["handoff"]
    handoff = artifact(folder, handoff_ref, "topic-handoff", revision)
    require(handoff["status"] == "ready_for_ops", "完整证据没有进入待交接")
    require(handoff["transfer"] == reference(collected / "02-transfer.md"), "采集回执摘要未绑定")
    require(handoff["snapshot"] == reference(collected / "01-snapshot.md"), "快照摘要未绑定")
    winner = handoff["winner"]
    require(set(expected["candidates"][4]["evidence"]).issubset(winner["evidence"]),
            "画像不合或权利未核实的高热内容发生错误晋级")
    previous_path = sys.path[:]
    try:
        sys.path.insert(0, str(ROOT))
        from topic_research.creative import IDEAS
    finally:
        sys.path[:] = previous_path
    require(winner["title"] == IDEAS[EXPECTED_PROTOTYPE]["title"],
            "热度高但受众不合或版权未核实作品成为胜出选题")
    require(3.4 <= winner["score"] <= 5 and winner["objective"] == "follows_per_1000_unique_viewers",
            "胜出方案评分或目标失配")
    require(all(winner[k] == expected["target"][k] for k in ("platform", "account", "start", "end", "cohort")),
            "胜出方案未绑定指定主号")
    card = artifact(folder, handoff["card"], "topic-card", revision)
    require(card["winner"] == winner and card["assets"] and card["shots"] and card["experiment"],
            "原创素材清单、镜头计划及实验缺失")
    require(reference(folder / card["radar"]["file"]) == card["radar"], "雷达图摘要未绑定")
    svg = ElementTree.parse(folder / card["radar"]["file"]).getroot()
    namespace = "{http://www.w3.org/2000/svg}"
    require(svg.tag == namespace + "svg" and len(svg.findall(".//" + namespace + "polygon")) >= 5,
            "雷达图没有五级多边形")
    combined = "\n".join(p.read_text(encoding="utf-8") for p in folder.iterdir() if p.is_file())
    require("synthetic-main" not in combined and "synthetic-reference-" not in combined,
            "选题产物包含了未经匿名的原始标识")
    return folder / handoff_ref["file"], handoff


def inspect_ops(ops, workspace, collection, handoff, expected, revision):
    selector = [item for key in ("platform", "account", "start", "end", "cohort")
                for item in ("--target-" + key, expected["target"][key])]
    output = command(ops, "app.hub.feedback_ingest", "--transfer", collection / "02-transfer.md",
                     "--topic-handoff", handoff, "--out", workspace / "ops", *selector)
    require(output["status"] == "brief_ready_for_review", "选题交接未进入 Ops 创作流程")
    folder = Path(output["directory"])
    analysis = artifact(folder, output["analysis"], "analysis", revision)
    feedback = artifact(folder, output["feedback"], "feedback", revision)
    brief = artifact(folder, output["brief"], "creative-brief", revision)
    draft = artifact(folder, output["draft"], "creative-draft", revision)
    require(analysis["snapshot"] == reference(collection / "01-snapshot.md") and
            feedback["analysis"] == output["analysis"] and brief["feedback"] == output["feedback"] and
            draft["brief"] == output["brief"] and draft["publish"] is False,
            "Ops 摘要链断裂，或草稿越过发布闸")
    require(brief["baseline"]["value"] == 20 and brief["topic_handoff"] == reference(handoff) and
            brief["topic"] == document(handoff)["data"]["winner"],
            "Ops 创作没用确切主号基线及胜出选题")
    return output


def verify(collector, ops):
    require(not any((repo / ".env").exists() for repo in (ROOT, collector, ops)),
            "验收必须在三仓无 .env 的干净目录运行")
    with tempfile.TemporaryDirectory(prefix="topic-loop-") as tmp:
        workspace = Path(tmp)
        original = batch()
        collected, revision, transfer, snapshot = prepare(collector, workspace, original, name="baseline")
        expected = context(revision, transfer, snapshot)
        evidence = workspace / "topic-evidence.json"
        write_json(evidence, expected)
        plan_args = ("--transfer", collected / "02-transfer.md", "--evidence", evidence,
                     "--authorized-evidence", "--out", workspace / "topic",
                     "--compare-limits", 0, 60, "--compare-limits", 0, 10)
        plan = command(ROOT, "topic_research", *plan_args)
        plan_dir = Path(plan["directory"])
        budget = artifact(plan_dir, plan["report"], "topic-budget", revision)
        require(plan["status"] == "planning_only" and budget["publish"] is False and
                budget["scenarios"][1]["selection"] and not budget["scenarios"][2]["selection"] and
                list(plan_dir.iterdir()) == [plan_dir / "topic-budget.md"], "预算试算越权或遗漏时间限制")
        require(command(ROOT, "topic_research", *plan_args) == plan, "预算复跑不一致")
        result = run_topic(workspace, collected, evidence, "topic")
        handoff_path, handoff = inspect_topic(result, collected, expected, revision)
        require(run_topic(workspace, collected, evidence, "topic") == result, "相同输入重跑交接发生漂移")
        ops_result = inspect_ops(ops, workspace, collected, handoff_path, expected, revision)
        card_path = handoff_path.parent / handoff["card"]["file"]
        frozen_card = card_path.read_bytes()
        try:
            card_path.write_bytes(frozen_card + b"\nchanged\n")
            command(ops, "app.hub.feedback_ingest", "--transfer", collected / "02-transfer.md",
                    "--topic-handoff", handoff_path, "--out", workspace / "reject-card", reject=True)
        finally:
            card_path.write_bytes(frozen_card)

        held = copy.deepcopy(expected)
        held["candidates"] = held["candidates"][:2]
        held_file = workspace / "topic-evidence-small.json"
        write_json(held_file, held)
        held_result = run_topic(workspace, collected, held_file, "topic-small")
        held_folder = Path(held_result["directory"])
        held_doc = artifact(held_folder, held_result["handoff"], "topic-handoff", revision)
        require(held_doc["status"] != "ready_for_ops" and held_doc["winner"] is None,
                "同组小样本不能自动推荐")
        held_path = held_folder / held_result["handoff"]["file"]
        held_output = command(ops, "app.hub.feedback_ingest", "--transfer", collected / "02-transfer.md",
                              "--topic-handoff", held_path, "--out", workspace / "ops-held")
        require(held_output["status"] == "awaiting_evidence" and held_output["brief"] is None and
                held_output["feedback"] is not None, "小样本不应出稿，分析和反馈仍应保留")

        injected = copy.deepcopy(expected)
        injected["candidates"][4]["source_title"] = "SYNTHETIC-DISALLOWED-TEXT"
        write_json(held_file, injected)
        run_topic(workspace, collected, held_file, "topic-no-raw-text", reject=True)

        snapshot_path = collected / "01-snapshot.md"
        frozen = snapshot_path.read_bytes()
        try:
            snapshot_path.write_bytes(frozen + b"\nchanged\n")
            run_topic(workspace, collected, evidence, "topic-tampered", reject=True)
        finally:
            snapshot_path.write_bytes(frozen)

        supplement = copy.deepcopy(original)
        page = supplement["sources"][5]["pages"][0]
        page["entries"].append(copy.deepcopy(page["entries"][0]))
        next_dir, next_rev, next_transfer, next_snapshot = prepare(collector, workspace, supplement,
                                                                  name="duplicate")
        require(next_rev != revision and len(next_snapshot["records"]) == len(snapshot["records"]),
                "同源重复补采应产生新输入修订而不能叠加指标")
        run_topic(workspace, next_dir, evidence, "topic-old-revision", reject=True)
        recycled = context(next_rev, next_transfer, next_snapshot)
        write_json(evidence, recycled)
        refreshed = run_topic(workspace, next_dir, evidence, "topic-supplement")
        _, second = inspect_topic(refreshed, next_dir, recycled, next_rev)
        require({k: v for k, v in second["winner"].items() if k != "topic_id"} ==
                {k: v for k, v in handoff["winner"].items() if k != "topic_id"},
                "重复补采改变选题证据或评分")
        return {"status": "passed_offline", "real_model_called": False, "published": False,
                "collector": {"records": len(snapshot["records"]), "main_baseline": 20},
                "topic": {"score": handoff["winner"]["score"], "candidates": len(expected["candidates"])},
                "ops": {"status": ops_result["status"], "markdown_verified": 4},
                "checks": ["budget_comparison", "eligible_winner", "audience_mismatch", "uncleared_rights", "true_zero",
                           "small_sample", "repeat_consistency", "reject_raw_text", "reject_tampered_snapshot", "reject_tampered_card",
                           "duplicate_supplement", "reject_old_revision"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collector", type=Path, required=True)
    parser.add_argument("--ops", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = verify(args.collector.resolve(), args.ops.resolve())
    except (KeyError, ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"选题离线闭环未通过：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
