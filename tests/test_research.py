"""合成上下文契约与评分规则：不需要任何凭证或联网。"""
from __future__ import annotations

import copy
import hashlib
import unittest
from xml.etree import ElementTree

from topic_research.artifacts import CONTEXT, ContractError, parse_json
from topic_research.planning import compare
from topic_research.radar import render_radar
from topic_research.scoring import (
    AXES, COMMENTS, ENGAGEMENT, REACH, evaluate, execute_score, load_context,
    original_prototype, percentile, similarity,
)

START, END, OBS = ("2026-12-10T00:00:00Z", "2026-12-11T00:00:00Z", "2026-12-11T00:10:00Z")
AUDIENCE = {"newcomer": 80, "practitioner": 10, "enthusiast": 10}
NS = "{http://www.w3.org/2000/svg}"


def alias(prefix, number):
    return f"{prefix}-{number:040x}"


def reading(number, definition, value, *, platform="douyin", role="benchmark",
            source=None, observed=OBS, published="2026-12-09T00:00:00Z"):
    key = hashlib.sha256(f"{number}:{definition}:{platform}:{source}:{observed}".encode()).hexdigest()
    r = {"platform": platform, "account": alias("acct", number), "role": role,
         "kind": "public_observation" if role == "benchmark" else "authorized_export",
         "provenance": {"source": alias("src", number if source is None else source),
                        "capture_route": "manual_public" if role == "benchmark" else "official_authorized"},
         "start": START, "end": END, "observed": observed,
         "cohort": "public" if role == "benchmark" else "organic",
         "key": key, "evidence": "metric-" + key, "definition": definition,
         "value": value, "missing": None if value is not None else "not_reported",
         "unit": "次" if role == "benchmark" else "人"}
    if role == "benchmark":
        r.update(content_id=alias("post", number), public_detail={"format": "video", "scope": "post",
                 "source_field": definition, "published": published})
    return r


def sample():
    snapshot = {"mode": "import", "records": [
        reading(99, "new_follows_window", 8, role="owned"),
        reading(99, "unique_viewers_window", 400, role="owned"),
    ], "isolated": []}
    ctx = {"target": {"platform": "douyin", "account": alias("acct", 99), "start": START, "end": END,
                      "cohort": "organic", "audience": dict(AUDIENCE)},
           "candidates": [], "limits": {"max_cost_cny": 100, "max_minutes": 90}}
    return snapshot, ctx


def append(snapshot, ctx, number, views, likes, saves, comments, *, platform="douyin", reach=REACH[0], **extras):
    rows = [reading(number, d, n, platform=platform, **extras)
            for d, n in ((reach, views), (ENGAGEMENT[0], likes), (ENGAGEMENT[1], saves), (COMMENTS, comments))]
    meta = {"theme": "visual_comparison", "content_format": "vlog",
            "evidence": [r["evidence"] for r in rows], "audience": dict(AUDIENCE),
            "comment_themes": ["comparison"],
            "execution": {"rights": "owned_or_cleared", "assets_ready": True, "cost_cny": 0, "minutes": 20}}
    snapshot["records"].extend(rows)
    ctx["candidates"].append(meta)
    return rows, meta


def three():
    snapshot, ctx = sample()
    for i in range(1, 4):
        append(snapshot, ctx, i, 100 * (i + 1), 20 * i * i, 4 * i * i, (i - 1) * 7)
    return snapshot, ctx


class BudgetTests(unittest.TestCase):
    def test_reselect_or_hold_without_mutating_context(self):
        snapshot, ctx = three()
        ctx["candidates"][-1]["execution"]["cost_cny"] = 80
        inputs = copy.deepcopy((snapshot, ctx))
        original, lean, short = compare(snapshot, ctx, [(0, 60), (0, 10)])
        self.assertEqual((snapshot, ctx), inputs)
        self.assertEqual(lean["selection"], original["candidates"][1]["topic_id"])
        self.assertNotEqual(original["selection"], lean["selection"])
        blocked = next(c for c in lean["candidates"] if c["topic_id"] == original["selection"])
        self.assertEqual(blocked["remaining_cny"], -80)
        self.assertIn("over_budget_or_time", blocked["issues"])
        self.assertIsNone(short["selection"])
        self.assertEqual(short["hold_reason"], "no_qualified_topic")

    def test_no_relaxation_or_repetition(self):
        snapshot, ctx = three()
        for pairs in ([], [(100, 90)], [(0, 60)] * 2, [(100, 91)], [(101, 45)],
                      [(-1, 30)], [(0, 0)], [(True, 30)], [(i, 30) for i in range(9)]):
            with self.subTest(pairs=pairs), self.assertRaises(ContractError):
                compare(snapshot, ctx, pairs)

    def test_unknown_cost_and_rights_stay_blocked(self):
        snapshot, ctx = three()
        ctx["candidates"][-1]["execution"]["cost_cny"] = None
        ctx["candidates"][1]["execution"]["rights"] = "unavailable"
        for case in compare(snapshot, ctx, [(0, 30)]):
            self.assertIsNone(case["selection"])
            unknown = next(c for c in case["candidates"] if c["cost_cny"] is None)
            self.assertIsNone(unknown["remaining_cny"])
            self.assertIn("execution_unconfirmed", unknown["issues"])

    def test_isolation_and_missing_baseline_override_scores(self):
        snapshot, ctx = three()
        snapshot["isolated"] = [{}]
        self.assertEqual(compare(snapshot, ctx, [(0, 20)])[1]["hold_reason"], "collector_isolation")
        snapshot["isolated"] = []
        snapshot["records"] = snapshot["records"][2:]
        self.assertIsNone(compare(snapshot, ctx, [(0, 30)])[1]["selection"])


class ResearchTests(unittest.TestCase):
    def test_true_zero_is_a_scored_counter_and_missing_is_not(self):
        self.assertEqual(percentile(0, [0, 5, 10]), 1)
        self.assertIsNone(percentile(None, [0, 5, 10]))
        snapshot, ctx = three()
        rows, baseline, winner, state, why = evaluate(snapshot, ctx)
        self.assertEqual((baseline["follows_per_1000_unique_viewers"], state, why), (20, "ready_for_ops", None))
        self.assertEqual(winner["prototype"], "light_comparison")
        zero = next(x for x in rows if x["details"]["metrics"]["comments"] == 0)
        self.assertEqual(zero["scores"]["comments"], 1)
        self.assertEqual(zero["details"]["rates_per_1000"][COMMENTS], 0)
        missing_row = next(r for r in snapshot["records"] if r["definition"] == COMMENTS and r["value"] == 0)
        missing_row.update(value=None, missing="not_reported")
        rows, _, winner, state, why = evaluate(snapshot, ctx)
        self.assertIsNone(winner)
        self.assertEqual((state, why), ("awaiting_evidence", "no_qualified_topic"))
        self.assertTrue(all(x["scores"]["comments"] is None for x in rows))

    def test_no_reported_metrics_or_audience_yields_partial_not_fake_polygon(self):
        snapshot, ctx = sample()
        ctx["target"]["audience"] = None
        for i in (1, 2, 3):
            append(snapshot, ctx, i, None, None, None, None)
        rows, _, winner, status, _ = evaluate(snapshot, ctx)
        self.assertEqual(status, "awaiting_evidence")
        self.assertIsNone(winner)
        self.assertEqual(rows[0]["scores"], {"audience": None, "engagement": None,
                                           "comments": None, "reach": None, "execution": 5})
        root = ElementTree.fromstring(render_radar(rows[0]["scores"], "缺证"))
        self.assertEqual(len(root.findall(".//" + NS + "polygon")), 5)
        self.assertEqual(len(root.findall(".//" + NS + "circle")), 1)
        self.assertIn("缺失", root.find(NS + "desc").text)

    def test_true_zero_follow_is_retained_with_same_scope(self):
        snapshot, ctx = three()
        snapshot["records"][0]["value"] = 0
        _, baseline, winner, state, _ = evaluate(snapshot, ctx)
        self.assertEqual(baseline["follows_per_1000_unique_viewers"], 0)
        self.assertIsNotNone(winner)
        self.assertEqual(state, "ready_for_ops")
        snapshot["records"][1]["value"] = 0
        _, baseline, winner, state, why = evaluate(snapshot, ctx)
        self.assertIsNone(baseline)
        self.assertIsNone(winner)
        self.assertEqual((state, why), ("awaiting_evidence", "missing_target"))

    def test_different_platform_and_denominator_cannot_pad_sample(self):
        snapshot, ctx = sample()
        append(snapshot, ctx, 1, 200, 20, 5, 4)
        append(snapshot, ctx, 2, 300, 30, 8, 7)
        append(snapshot, ctx, 3, 9000, 300, 60, 100, platform="x", reach=REACH[1])
        rows, _, winner, status, _ = evaluate(snapshot, ctx)
        self.assertEqual(status, "awaiting_evidence")
        self.assertIsNone(winner)
        self.assertEqual({row["details"]["same_group_posts"] for row in rows}, {1, 2})
        self.assertTrue(all(row["scores"]["reach"] is None for row in rows))
        x = next(row for row in rows if row["details"]["scope"]["platform"] == "x")
        self.assertIn("different_platform_or_cohort", x["issues"])
        self.assertEqual(x["details"]["metrics"]["reach_definition"], REACH[1])

    def test_cannot_splice_post_metrics_across_observation_or_source(self):
        snapshot, ctx = three()
        snapshot["records"][2]["provenance"]["source"] = alias("src", 455)
        with self.assertRaisesRegex(ContractError, "cross_observation_candidate"):
            evaluate(snapshot, ctx)

    def test_duplicate_content_and_anonymous_scope_checks(self):
        snapshot, ctx = three()
        ctx["candidates"].append(copy.deepcopy(ctx["candidates"][0]))
        with self.assertRaisesRegex(ContractError, "duplicate_candidate_content"):
            evaluate(snapshot, ctx)
        ctx["candidates"].pop()
        snapshot["records"][2]["account"] = "SYNTHETIC-NOTALIASED"
        with self.assertRaisesRegex(ContractError, "unaliased"):
            evaluate(snapshot, ctx)

    def test_missing_publication_time_cannot_fill_age_group_or_be_assumed(self):
        snapshot, ctx = sample()
        append(snapshot, ctx, 1, 200, 20, 5, 4)
        append(snapshot, ctx, 2, 300, 30, 8, 7)
        append(snapshot, ctx, 3, 9000, 300, 60, 100, published=None)
        rows, _, winner, status, _ = evaluate(snapshot, ctx)
        self.assertEqual(status, "awaiting_evidence")
        self.assertIsNone(winner)
        self.assertTrue(any("missing_publication_age" in r["issues"] for r in rows))

    def test_high_heat_cannot_override_rights_and_audience(self):
        snapshot, ctx = three()
        append(snapshot, ctx, 10, 1000, 400, 60, 80)[1]["audience"] = {
            "newcomer": 0, "practitioner": 50, "enthusiast": 50}
        highest, profile = append(snapshot, ctx, 11, 2000, 900, 600, 500)
        profile["execution"]["rights"] = "unavailable"
        rows, _, winner, status, _ = evaluate(snapshot, ctx)
        self.assertEqual(status, "ready_for_ops")
        self.assertNotIn("no_rights", winner["issues"])
        self.assertTrue(set(r["evidence"] for r in highest).isdisjoint(winner["evidence"]))
        self.assertTrue(any("different_audience" in r["issues"] for r in rows))

    def test_execution_rights_cost_and_sparse_groups(self):
        execution = {"rights": "pending", "assets_ready": True, "cost_cny": 0, "minutes": 12}
        limits = {"max_cost_cny": 0, "max_minutes": 90}
        self.assertEqual(execute_score(execution, limits), (None, "execution_unconfirmed"))
        self.assertEqual(execute_score(dict(execution, rights="owned_or_cleared", cost_cny=1), limits),
                         (1, "over_budget_or_time"))
        self.assertEqual(execute_score(dict(execution, rights="owned_or_cleared"), limits), (5, None))
        self.assertIsNone(similarity(AUDIENCE, {"newcomer": 50, "practitioner": 2, "enthusiast": 0}))
        self.assertIsNone(similarity(AUDIENCE, {"newcomer": 20, "practitioner": 2, "enthusiast": 0}))
        self.assertEqual(original_prototype({"theme": "process", "comment_themes": ["steps"]}), "making_of")

    def test_collector_isolation_does_not_issue_a_winner(self):
        snapshot, ctx = three()
        snapshot["isolated"].append({"reason": "rate_limited"})
        _, baseline, winner, status, why = evaluate(snapshot, ctx)
        self.assertIsNotNone(baseline)
        self.assertIsNone(winner)
        self.assertEqual((status, why), ("isolated", "collector_isolation"))

    def test_context_strict_fields_and_snapshot_revision(self):
        _, ctx = three()
        ref = {"file": "01-snapshot.md", "sha256": "0" * 64}
        bound = {"project": "demo", "revision": "1" * 64}
        ctx.update(bound, contract=CONTEXT, snapshot=ref)
        self.assertEqual(load_context(ctx, bound, ref), ctx)
        wrong = dict(ctx, revision="2" * 64)
        with self.assertRaisesRegex(ContractError, "context_revision_or_digest_mismatch"):
            load_context(wrong, bound, ref)
        ctx["candidates"][0]["location"] = "SYNTHETIC-UNSAFE-FREE-TEXT"
        with self.assertRaisesRegex(ContractError, "invalid_fields") as error:
            load_context(ctx, bound, ref)
        self.assertNotIn("UNSAFE", str(error.exception))
        with self.assertRaisesRegex(ContractError, "duplicate_json_key"):
            parse_json(b'{"project": "a", "project": "b"}')

    def test_radar_accepts_only_valid_finite_axis_values_and_escapes_title(self):
        svg = ElementTree.fromstring(render_radar(dict.fromkeys(AXES, 3), 'Topic <node> & "text"'))
        self.assertEqual(len(svg.findall(".//" + NS + "polygon")), 6)
        self.assertEqual(len(svg.findall(".//" + NS + "circle")), 5)
        self.assertIn("<node> &", svg.find(NS + "title").text)
        with self.assertRaises(ValueError):
            render_radar(dict.fromkeys(AXES, 0), "invalid")
