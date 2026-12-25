"""分组排序与安全开闸。只使用聚合计数，不摄取来源文案。"""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

from .artifacts import (CONTEXT, PLATFORMS, ROLES, canonical, check, digest, matches,
                        reference, shape, text_time)
from .creative import IDEAS

AXES = ("audience", "engagement", "comments", "reach", "execution")
WEIGHTS = dict(zip(AXES, (30, 20, 15, 20, 15)))
MIN_SCORE = 3.40
MIN_COMPARABLE = 3
MIN_POST_REACH = 100
MIN_AUDIENCE = 30
MIN_POSITIVE_BUCKET = 5
MIN_AUDIENCE_MATCH = Fraction(3, 5)
MIN_TARGET_VIEWERS = 100
MAX_CANDIDATES = 12
AUDIENCE = ("newcomer", "practitioner", "enthusiast")
THEMES = ("visual_comparison", "process", "field_observation", "checking")
FORMATS = ("vlog", "demo", "explainer")
COMMENT_THEMES = ("lighting", "steps", "tools", "comparison", "quality")
RIGHTS = ("owned_or_cleared", "pending", "unavailable")
REACH = ("video_views_snapshot", "post_impressions_snapshot")
ENGAGEMENT = ("video_likes_snapshot", "video_favorites_snapshot")
COMMENTS = "video_comments_snapshot"
METRICS = (*REACH, *ENGAGEMENT, COMMENTS)
TARGET_METRICS = ("new_follows_window", "unique_viewers_window")
ACCOUNT = r"acct-[a-f0-9]{40}"
SOURCE = r"src-[a-f0-9]{40}"
CONTENT = r"post-[a-f0-9]{40}"
EVIDENCE = r"metric-[a-f0-9]{64}"


def count(value, max_value: int, min_value: int = 0) -> bool:
    return type(value) is int and min_value <= value <= max_value


def audience(obj):
    if obj is None:
        return None
    shape(obj, " ".join(AUDIENCE))
    check(all(count(n, 10**12) for n in obj.values()), "invalid_audience_count")
    return obj


def load_context(ctx, transfer, snapshot_ref):
    shape(ctx, "contract project revision snapshot target candidates limits")
    reference(ctx["snapshot"], "01-snapshot.md")
    check(ctx["contract"] == CONTEXT, "unsupported_context_contract")
    check((ctx["project"], ctx["revision"], ctx["snapshot"]) ==
          (transfer["project"], transfer["revision"], snapshot_ref), "context_revision_or_digest_mismatch")
    limits = ctx["limits"]
    shape(limits, "max_cost_cny max_minutes")
    check(count(limits["max_cost_cny"], 100_000) and count(limits["max_minutes"], 600, 1), "invalid_limits")
    target = ctx["target"]
    shape(target, "platform account start end cohort audience")
    check(type(target["platform"]) is str and target["platform"] in PLATFORMS
          and matches(target["account"], ACCOUNT) and target["cohort"] in ("organic", "paid")
          and text_time(target["start"]) < text_time(target["end"]), "invalid_target_scope")
    audience(target["audience"])
    check(type(ctx["candidates"]) is list and len(ctx["candidates"]) <= MAX_CANDIDATES, "invalid_candidate_list")
    for item in ctx["candidates"]:
        shape(item, "theme content_format evidence audience comment_themes execution", "prototype")
        check(("prototype" not in item or (type(item["prototype"]) is str and item["prototype"] in IDEAS))
              and item["theme"] in THEMES and item["content_format"] in FORMATS, "invalid_creative_taxonomy")
        refs = item["evidence"]
        check(type(refs) is list and 1 <= len(refs) <= 4 and all(matches(x, EVIDENCE) for x in refs)
              and len(set(refs)) == len(refs), "invalid_evidence_list")
        tags = item["comment_themes"]
        check(type(tags) is list and len(tags) <= 5 and all(x in COMMENT_THEMES for x in tags)
              and len(set(tags)) == len(tags), "invalid_comment_categories")
        audience(item["audience"])
        e = item["execution"]
        shape(e, "rights assets_ready cost_cny minutes")
        check(e["rights"] in RIGHTS and type(e["assets_ready"]) is bool
              and (e["cost_cny"] is None or count(e["cost_cny"], 100_000))
              and (e["minutes"] is None or count(e["minutes"], 600, 1)), "invalid_execution_profile")
    return ctx


def record_map(snapshot):
    values = {}
    for r in snapshot["records"]:
        check(type(r) is dict and matches(r.get("evidence"), EVIDENCE)
              and r["evidence"] == "metric-" + str(r.get("key")), "invalid_collector_evidence_key")
        key = r["evidence"]
        check(key not in values, "duplicate_collector_evidence_key")
        values[key] = r
    return values


def counter(r):
    n = r.get("value")
    check((r.get("missing") is None and count(n, 10**15)) or
          (n is None and r.get("missing") in ("not_public", "not_exported", "permission_denied",
                    "not_reported", "rounded_only", "not_applicable", "delayed", "unknown_definition")),
          "invalid_collector_counter")
    return n


def provenance(r, mode):
    role = r.get("role")
    p = r.get("provenance")
    check(type(role) is str and role in ROLES and r.get("kind") == ("fixture" if mode == "sample" else ROLES[role])
          and matches(r.get("account"), ACCOUNT) and type(p) is dict and matches(p.get("source"), SOURCE),
          "unaliased_or_inconsistent_provenance")
    route = p.get("capture_route")
    valid = ((None, "official_authorized") if role == "owned" else
             (None, "manual_public", "official_public"))
    check(route in valid, "incompatible_capture_route")
    return p["source"], route


def find_target(rows, target, mode):
    by_observation = defaultdict(dict)
    for r in rows.values():
        if r.get("content_id") is not None or r.get("role") != "owned" or r.get("definition") not in TARGET_METRICS:
            continue
        if not all(r.get(k) == target[k] for k in ("platform", "account", "cohort", "start", "end")):
            continue
        source, route = provenance(r, mode)
        seen = r.get("observed")
        check(text_time(seen) >= text_time(target["end"]), "invalid_target_observation")
        readings = by_observation[(source, seen, route)]
        check(r["definition"] not in readings, "duplicate_target_definition")
        check(r.get("unit") == "人", "invalid_target_unit")
        readings[r["definition"]] = (counter(r), r["evidence"])
    pairs = []
    for observations in by_observation.values():
        if not all(k in observations for k in TARGET_METRICS):
            continue
        (follows, f_ref), (viewers, v_ref) = (observations[k] for k in TARGET_METRICS)
        if follows is not None and viewers is not None and 0 < viewers and follows <= viewers:
            pairs.append((follows, viewers, sorted([f_ref, v_ref])))
    if len(pairs) != 1:
        return None, "ambiguous_target" if pairs else "missing_target"
    follows, viewers, keys = pairs[0]
    result = {"follows": follows, "viewers": viewers, "evidence": keys,
              "follows_per_1000_unique_viewers": round(follows * 1000 / viewers, 4)}
    return result, "small_target_sample" if viewers < MIN_TARGET_VIEWERS else None


def age_band(publication, observed):
    if publication is None:
        return None
    distance = (text_time(observed) - text_time(publication)).total_seconds()
    check(distance >= 0, "post_observed_before_publication")
    return "0-24h" if distance < 86400 else "1-3d" if distance < 259200 else "3-7d" if distance < 604800 else "7-30d" if distance < 2592000 else "30d+"


def original_prototype(item):
    if "prototype" in item:
        return item["prototype"]
    theme = item["theme"]
    tags = item["comment_themes"]
    if theme == "visual_comparison":
        return "light_comparison"
    if theme == "checking" or "steps" in tags and theme != "process":
        return "shot_checklist"
    if theme == "process" or "tools" in tags:
        return "making_of"
    return "question_hook"


def candidate(item, indexed, target, mode):
    item = {**item, "prototype": original_prototype(item)}
    uses, scope, public_fields = {}, None, {}
    refs = sorted(item["evidence"])
    for ref in refs:
        r = indexed.get(ref)
        check(r is not None and r.get("definition") in METRICS and r.get("unit") == "次",
              "unmatched_or_unsupported_post_metric")
        d = r.get("public_detail")
        check(type(d) is dict and d.get("scope") == "post" and d.get("format") == "video" and
              d.get("account_url") is None and d.get("content_url") is None
              and matches(r.get("content_id"), CONTENT) and type(r.get("platform")) is str
              and r["platform"] in PLATFORMS, "incompatible_or_unaliased_post")
        check(r.get("cohort") in ("organic", "paid", "public", "unknown") and
              (r["role"] != "benchmark" or r["cohort"] == "public"), "incompatible_candidate_cohort")
        source, route = provenance(r, mode)
        check(text_time(r.get("start")) < text_time(r.get("end")) <= text_time(r.get("observed")),
              "invalid_post_window")
        identity = (r["platform"], r["account"], r["content_id"], r["role"], r["cohort"], r["start"], r["end"],
                    r["observed"], source, route, d.get("published"))
        check(scope is None or identity == scope, "cross_observation_candidate")
        scope = identity
        definition = r["definition"]
        check(definition not in uses and matches(d.get("source_field"), r"[a-z_]{1,40}"), "duplicate_or_unknown_definition")
        uses[definition] = counter(r)
        public_fields[definition] = d["source_field"]
    platform, account, post, role, cohort, start, end, observed, source, route, published = scope
    reaches = tuple(k for k in REACH if k in uses)
    check(len(reaches) <= 1, "mixed_reach_definition")
    reach_name = reaches[0] if reaches else None
    views = uses.get(reach_name)
    age = age_band(published, observed)
    # 只认同平台、角色、路线、主题、类型、窗口、观察时点、年龄带、指标定义/API 字段的组。
    group = (platform, role, cohort, start, end, observed, route, item["theme"], item["content_format"], age,
             tuple(sorted(public_fields.items())))
    signature = (platform, account, post)
    identifier = "topic-" + digest(canonical([*signature, item["prototype"], refs]))[:16]
    metrics = {"reach": views, "reach_definition": reach_name,
               "engagement": {k: uses[k] for k in ENGAGEMENT if k in uses},
               "comments": uses.get(COMMENTS)}
    return {"id": identifier, "meta": item, "group": group, "signature": signature, "platform": platform,
            "age": age, "metrics": metrics, "evidence": refs, "cohort_matches_goal":
                cohort == "public" if role == "benchmark" else cohort == target["cohort"]}


def similarity(left, right):
    if left is None or right is None or min(sum(left.values()), sum(right.values())) < MIN_AUDIENCE:
        return None
    if any(0 < n < MIN_POSITIVE_BUCKET for ratings in (left, right) for n in ratings.values()):
        return None  # 低于聚合分组门槛不做画像评分。
    return 1 - sum((abs(Fraction(left[k], sum(left.values())) - Fraction(right[k], sum(right.values())))
                    for k in AUDIENCE), Fraction(0)) / 2


def percentile(value, peers):
    n = len(peers)
    if value is None or n < MIN_COMPARABLE:
        return None
    fraction = Fraction(2 * sum(x < value for x in peers) + sum(x == value for x in peers), 2 * n)
    return min(5, floor_score(fraction))


def floor_score(unit_fraction):
    return 1 + int(unit_fraction * 5)


def reaction_rates(item):
    m = item["metrics"]
    denom = m["reach"]
    if denom is None or denom < MIN_POST_REACH or not item["age"]:
        return {}, None
    likes = m["engagement"]
    rates = {k: Fraction(n * 1000, denom) for k, n in likes.items() if n is not None}
    return rates, None if m["comments"] is None else Fraction(m["comments"] * 1000, denom)


def execute_score(item, limits):
    if item["rights"] == "unavailable":
        return 1, "no_rights"
    if item["rights"] == "pending" or item["cost_cny"] is None or item["minutes"] is None:
        return None, "execution_unconfirmed"
    if not item["assets_ready"]:
        return 1, "assets_not_ready"
    if item["cost_cny"] > limits["max_cost_cny"] or item["minutes"] > limits["max_minutes"]:
        return 1, "over_budget_or_time"
    cost_ratio = Fraction(item["cost_cny"], limits["max_cost_cny"]) if limits["max_cost_cny"] else Fraction(0)
    load = max(cost_ratio, Fraction(item["minutes"], limits["max_minutes"]))
    return 5 if load <= Fraction(1, 3) else 4 if load <= Fraction(2, 3) else 3, None


def evaluate(snapshot, ctx):
    indexed = record_map(snapshot)
    target = ctx["target"]
    baseline, target_issue = find_target(indexed, target, snapshot["mode"])
    grouped = defaultdict(list)
    seen = set()
    for item in ctx["candidates"]:
        c = candidate(item, indexed, target, snapshot["mode"])
        # 一个作品只能提供一份候选记录，防止重复补采放大基准样本。
        check(c["signature"] not in seen, "duplicate_candidate_content")
        seen.add(c["signature"])
        grouped[c["group"]].append(c)
    rows = []
    for group, group_items in grouped.items():
        # 缺读数不参与该指标的经验分位。真零是有效读数；零播放不做分母。
        reach_peers = [c["metrics"]["reach"] for c in group_items
                       if c["age"] and c["metrics"]["reach"] is not None]
        rates = {c["id"]: reaction_rates(c) for c in group_items}
        evidence_peers = sorted({ref for c in group_items for ref in c["evidence"]})
        for c in group_items:
            m, meta = c["metrics"], c["meta"]
            current_rates, comment_rate = rates[c["id"]]
            values = {k: [r[k] for r, _ in rates.values() if k in r] for k in m["engagement"]}
            subscores = {k: percentile(current_rates.get(k), v) for k, v in values.items()}
            engagement = None if not subscores or None in subscores.values() else int(Fraction(sum(subscores.values()), len(subscores)) + Fraction(1, 2))
            comments = [v for _, v in rates.values() if v is not None]
            sim = similarity(target["audience"], meta["audience"])
            ex, execution_issue = execute_score(meta["execution"], ctx["limits"])
            reach = percentile(m["reach"], reach_peers) if c["age"] else None
            scores = dict(zip(AXES, (None if sim is None else floor_score(sim) if sim < 1 else 5,
                                     engagement, percentile(comment_rate, comments), reach, ex)))
            missing = [k for k in AXES if scores[k] is None]
            total = round(sum(WEIGHTS[k] * scores[k] for k in AXES) / 100, 2) if not missing else None
            issues = []
            if not c["age"]:
                issues.append("missing_publication_age")
            if c["platform"] != target["platform"] or not c["cohort_matches_goal"]:
                issues.append("different_platform_or_cohort")
            if sim is not None and sim < MIN_AUDIENCE_MATCH:
                issues.append("different_audience")
            if execution_issue:
                issues.append(execution_issue)
            if missing:
                issues.append("incomplete_or_small_sample")
            if total is not None and total < MIN_SCORE:
                issues.append("below_threshold")
            details = {
                "audience_match": None if sim is None else round(float(sim), 4),
                "audience_n": sum(meta["audience"].values()) if meta["audience"] else None,
                "target_audience_n": sum(target["audience"].values()) if target["audience"] else None,
                "same_group_posts": len(group_items), "same_group_accounts": len({x["signature"][1] for x in group_items}),
                "reach_n": len(reach_peers), "comments_n": len(comments),
                "engagement_n": {k: len(v) for k, v in values.items()},
                "engagement_subscores": subscores,
                "rates_per_1000": {**{k: round(float(v), 4) for k, v in current_rates.items()},
                                   COMMENTS: None if comment_rate is None else round(float(comment_rate), 4)},
                "scope": {"platform": group[0], "role": group[1], "cohort": group[2], "start": group[3],
                          "end": group[4], "observed": group[5], "route": group[6], "time_since_publish": c["age"]},
                "metrics": m, "execution": meta["execution"],
            }
            rows.append({"topic_id": c["id"], "prototype": meta["prototype"], "theme": meta["theme"],
                         "format": meta["content_format"], "comment_themes": sorted(meta["comment_themes"]),
                         "scores": scores, "score": total, "issues": issues, "missing": missing,
                         "eligible": not issues, "details": details, "evidence": c["evidence"],
                         "comparison_evidence": evidence_peers})
    rows.sort(key=lambda row: (not row["eligible"], -(row["score"] or 0), row["topic_id"]))
    eligible = [x for x in rows if x["eligible"]]
    if snapshot["isolated"]:
        return rows, baseline, None, "isolated", "collector_isolation"
    if target_issue:
        return rows, baseline, None, "awaiting_evidence", target_issue
    if not eligible:
        return rows, baseline, None, "awaiting_evidence", "no_qualified_topic"
    if len(eligible) > 1 and eligible[0]["score"] == eligible[1]["score"]:
        return rows, baseline, None, "awaiting_evidence", "tied_topics"
    return rows, baseline, eligible[0], "ready_for_ops", None
