"""Pre-publication immutable experiment contract. Local offline reference only."""
from __future__ import annotations
import argparse, json, statistics, math
from pathlib import Path
from .artifacts import (check, shape, matches, read, parse_json, canonical, digest, envelope,
                        reference, file_ref, text_time, write_once, render_md, load_handoff)
from .radar import render_radar

AXES = ("hook", "title", "narrative", "originality", "audience_benefit")
WEIGHTS = (25,20,20,20,15)
METRICS = ("views", "likes", "saves", "comments", "shares", "follows")
WINDOWS = (24,72,168)
SCOPE = "platform account format cohort"
def scope_check(scope):
    shape(scope,SCOPE)
    check(scope["platform"] in ("douyin","kuaishou","xiaohongshu","x","facebook","tiktok")
          and matches(scope["account"],r"acct-[a-f0-9]{40}")
          and scope["format"] in ("vlog","demo","explainer")
          and matches(scope["cohort"],r"[a-zA-Z0-9_-]{1,64}"),"invalid_scope")
def scores_check(scores):
    shape(scores," ".join(AXES))
    check(all(type(v) is int and 1<=v<=5 for v in scores.values()),"invalid_blind_scores")
def metric_values(values):
    shape(values," ".join(METRICS))
    check(all(v is None or (type(v) is int and 0<=v<=10**12) for v in values.values()),"invalid_metric_values")
def scope_id(value):
    check(matches(value,r"[a-f0-9]{64}"),"invalid_digest")
def quantile(values,q):
    v=sorted(values)
    return v[min(len(v)-1,max(0,math.ceil(len(v)*q)-1))]
def predict(rows,scope,cutoff,family):
    grouped={(w,m):[] for w in WINDOWS for m in METRICS}
    seen=set()
    check(type(rows) is list and len(rows)<=5000,"invalid_history")
    for row in rows:
        shape(row,"scope family content published observed window metrics")
        scope_check(row["scope"]); scope_id(row["family"]);scope_id(row["content"])
        metric_values(row["metrics"])
        p,o=text_time(row["published"]),text_time(row["observed"])
        w=row["window"]
        check(type(w) is int and w in WINDOWS and (o-p).total_seconds()==w*3600,"invalid_history_window")
        key=(row["scope"]["platform"],row["scope"]["account"],row["content"],w)
        check(key not in seen,"duplicate_history"); seen.add(key)
        if row["scope"]!=scope or row["family"]==family or o>cutoff: continue
        for m,v in row["metrics"].items():
            if v is not None: grouped[w,m].append(v)
    return {str(w):{m:{"n":len(grouped[w,m]),
        "p50":statistics.median(grouped[w,m]) if len(grouped[w,m])>=5 else None,
        "p10":quantile(grouped[w,m],.1) if len(grouped[w,m])>=10 else None,
        "p90":quantile(grouped[w,m],.9) if len(grouped[w,m])>=10 else None}
        for m in METRICS} for w in WINDOWS}

def run(transfer, handoff, draft_path, blind_path, history_path, ops_draft, output):
    t,s,tr,sr=load_handoff(transfer)
    raw=read(handoff); doc=envelope(raw,"topic-handoff"); d=doc["data"]
    check((doc["project"],doc["revision"])==(t["project"],t["revision"]) and
          d["snapshot"]==sr and d["transfer"]==tr and d["status"]=="ready_for_ops","topic_mismatch")
    reference(d["card"],"topic-card.md")
    card_raw=read(handoff.with_name("topic-card.md"));check(file_ref("topic-card.md",card_raw)==d["card"],"card_mismatch")
    card=envelope(card_raw,"topic-card")
    check(card["data"]["winner"]==d["winner"] and card["project"]==t["project"] and card["revision"]==t["revision"],"winner_mismatch")
    draft=parse_json(read(draft_path));shape(draft,"content family scope status as_of title script")
    scope_check(draft["scope"]);scope_id(draft["content"]);scope_id(draft["family"])
    check(draft["status"]=="unpublished","not_blind_unpublished")
    check(all(type(draft[k]) is str and 0<len(draft[k])<=20000 for k in ("title","script")),"bad_draft")
    dr=read(ops_draft); od=envelope(dr,"creative-draft")
    check((od["project"],od["revision"])==(t["project"],t["revision"]) and od["data"]["topic_handoff"]==file_ref(handoff.name,raw)
        and od["data"]["status"]=="draft_for_review" and od["data"]["publish"] is False,"ops_draft_mismatch")
    check(draft["script"]=="\n".join(x["copy"] for x in od["data"]["shots"]) and draft["title"]==d["winner"]["title"],"not_final_draft")
    cutoff=text_time(draft["as_of"])
    check(all(draft["scope"][k]==d["winner"][k] for k in ("platform","account","cohort")),"scope_mismatch")
    # Mock score receipt can only contain the allowed fields; no history or actuals.
    # The caller supplies an isolated fixture scorer; real model adapter is not implemented.
    blind=parse_json(read(blind_path));shape(blind,"draft_sha256 rubric scorer scores")
    dd=digest(canonical(draft))
    check(blind["draft_sha256"]==dd and blind["rubric"]=="quality-v1" and blind["scorer"]=="fixture-blind","invalid_blind_receipt")
    scores_check(blind["scores"])
    hist=parse_json(read(history_path));shape(hist,"source rows")
    check(hist["source"]=="synthetic","real_history_not_supported_by_fixture")
    forecasts=predict(hist["rows"],draft["scope"],cutoff,draft["family"])
    radar_axes=dict(zip(("audience","engagement","comments","reach","execution"),[blind["scores"][a] for a in AXES]))
    svg=render_radar(radar_axes,"质量盲评分（合成评分器）")
    # Same chart geometry, independently labelled axes.
    for old,new in zip(("受众契合度","点赞 / 收藏","评论","播放 / 触达","执行可行性"),("开场钩子","标题/封面","叙事/节奏","原创信息","受众收益")):
        svg=svg.replace(old,new)
    svg=svg.replace("五维选题雷达","五维质量雷达")
    data={"scope":draft["scope"],"content":draft["content"],"family":draft["family"],"as_of":draft["as_of"],
          "draft_sha256":dd,"ops_draft":file_ref(ops_draft.name,dr),"history_sha256":digest(canonical(hist)),"topic":file_ref(handoff.name,raw),
          "snapshot":sr,"transfer":tr,"rubric":"quality-v1","scorer":"fixture-blind","blind_status":"fixture_only",
          "scores":blind["scores"],"quality":sum(blind["scores"][a]*w for a,w in zip(AXES,WEIGHTS))/100,
          "prediction":forecasts,"mode":"synthetic","publish":False}
    directory=output/t["project"]/t["revision"]/draft["content"]
    data["radar"]=write_once(directory,"quality-radar.svg",svg.encode())
    ref=write_once(directory,"04-prediction.md",render_md("04-prediction",t["project"],t["revision"],data,
        "发布前冻结的合成预测；真实平台、模型及发布均未调用。缺证不补零。"))
    return {"directory":str(directory),"prediction":ref,"status":"frozen_fixture"}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("transfer","handoff","draft","blind","history","ops-draft","out"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    try: print(json.dumps(run(a.transfer,a.handoff,a.draft,a.blind,a.history,a.ops_draft,a.out),ensure_ascii=False))
    except (ValueError,KeyError,TypeError,OSError,OverflowError) as e:p.exit(2,"experiment input rejected\n")
if __name__=="__main__":main()
