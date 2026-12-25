"""Run real local CLI entrypoints with synthetic data only."""
import argparse,hashlib,json,tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from verify_topic_loop import (ROOT, batch, prepare, context, write_json, run_topic, inspect_topic,
                               inspect_ops, command, reference, document, require)
def hash_(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def utc(d):return d.strftime("%Y-%m-%dT%H:%M:%SZ")
def verify(collector,ops):
    with tempfile.TemporaryDirectory(prefix="experiment-loop-") as td:
        w=Path(td)
        collected,rev,transfer,snapshot=prepare(collector,w,batch(),name="baseline")
        ctx=context(rev,transfer,snapshot);evidence=w/"context.json";write_json(evidence,ctx)
        topic=run_topic(w,collected,evidence,"topic")
        hp,_=inspect_topic(topic,collected,ctx,rev)
        op=inspect_ops(ops,w,collected,hp,ctx,rev)
        ops_draft=Path(op["directory"])/op["draft"]["file"]
        scope={k:ctx["target"][k] for k in ("platform","account","cohort")};scope["format"]="vlog"
        content=hash_("current synthetic");family=hash_("current family")
        cutoff=datetime(2026,12,20,tzinfo=timezone.utc)
        draft={"content":content,"family":family,"scope":scope,"status":"unpublished","as_of":utc(cutoff),
               "title":document(hp)["data"]["winner"]["title"],"script":"\n".join(x["copy"] for x in document(ops_draft)["data"]["shots"])}
        blind={"draft_sha256":hash_(draft),"rubric":"quality-v1","scorer":"fixture-blind",
                "scores":dict(zip(("hook","title","narrative","originality","audience_benefit"),(5,4,4,4,4)))}
        metrics=("views","likes","saves","comments","shares","follows")
        rows=[]
        for i in range(40):
            p=cutoff-timedelta(days=(41-i)*8)
            for window in (24,72,168):
                rows.append({"scope":scope,"family":hash_(f"family{i}"),"content":hash_(f"post{i}"),"window":window,
                    "published":utc(p),"observed":utc(p+timedelta(hours=window)),"metrics":dict(zip(metrics,(1000+i*100,100+i,0,10,2,10+i)))})
        paths=[w/x for x in ("draft.json","blind.json","hist.json")]
        for path,v in zip(paths,(draft,blind,{"source":"synthetic","rows":rows})):write_json(path,v)
        fixture_scoring=command(ROOT,"topic_research.blind_fixture","--draft",paths[0])
        require(fixture_scoring["draft_sha256"]==blind["draft_sha256"],"blind fixture bound wrong draft")
        blind=fixture_scoring;write_json(paths[1],blind)
        args=["--transfer",collected/"02-transfer.md","--handoff",hp,"--draft",paths[0],"--blind",paths[1],"--history",paths[2],"--ops-draft",ops_draft,"--out",w/"experiment"]
        pred=command(ROOT,"topic_research.experiment",*args)
        require(command(ROOT,"topic_research.experiment",*args)==pred,"immutable replay drift")
        fp=Path(pred["directory"])/"04-prediction.md"
        doc=document(fp)["data"];require(doc["prediction"]["72"]["views"]["n"]==40 and doc["quality"]==sum(blind["scores"][a]*v for a,v in zip(("hook","title","narrative","originality","audience_benefit"),(25,20,20,20,15)))/100,"incorrect prediction")
        draft["status"]="published";write_json(paths[0],draft);command(ROOT,"topic_research.experiment",*args,reject=True)
        draft["status"]="unpublished";write_json(paths[0],draft)
        bad=dict(blind,actual_views=999);write_json(paths[1],bad);command(ROOT,"topic_research.experiment",*args,reject=True)
        write_json(paths[1],blind)
        releaseargs=["simulate-release","--prediction",fp,"--published","2026-12-21T00:00:00Z","--ops-draft",ops_draft,"--out",w/"release"]
        command(ops,"app.hub.experiment",*releaseargs,reject=True)
        receipt=command(ops,"app.hub.experiment",*releaseargs,"--simulate")
        rc=w/"release"/receipt["file"]
        obs=w/"actual.json"
        for window in (24,72,168):
            vals=dict(zip(metrics,(10000,400,None,20,7,9)))
            raw={"source":"synthetic","receipt":receipt,"scope":scope,"content":content,"window":window,
                 "observed":utc(date("2026-12-21T00:00:00Z")+timedelta(hours=window)),
                 "metrics":{m:{"value":v,"missing_reason":"unavailable" if v is None else None} for m,v in vals.items()}}
            write_json(obs,raw)
            actual=command(collector,"feedback.experiment_actuals","--receipt",rc,"--source",obs,"--out",w/"actuals")
            fa=Path(actual["directory"])/actual["actuals"]["file"]
            require(command(collector,"feedback.experiment_actuals","--receipt",rc,"--source",obs,"--out",w/"actuals")==actual,"replay drift")
            ra=["retro","--prediction",fp,"--receipt",rc,"--actuals",fa,"--out",w/f"retro-{window}"]
            retro=command(ops,"app.hub.experiment",*ra)
            d=document(w/f"retro-{window}"/retro["file"])["data"]
            require(d["follows_per_1000_views"]==.9 and d["results"]["saves"]["actual"] is None,"wrong retrospective")
            original=fp.read_bytes();fp.write_bytes(original+b"\nchange\n")
            try:command(ops,"app.hub.experiment",*ra,reject=True)
            finally:fp.write_bytes(original)
        # Independent rule audit fixture, chronological training and untouched validation.
        auditfile=w/"calibration.json";cal=[]
        for i in range(40):
            p=cutoff-timedelta(days=(41-i)*8)
            scores=dict(zip(("hook","title","narrative","originality","audience_benefit"),(i%5+1,(i*3)%5+1,(i*2)%5+1,(i*4)%5+1,(i+2)%5+1)))
            cal.append({"scope":scope,"family":hash_(f"cf{i}"),"content":hash_(f"cp{i}"),"published":utc(p),
                        "observed":utc(p+timedelta(hours=72)),"window":72,"scores":scores,
                        "target":sum(scores[k]*v for k,v in zip(scores,(30,15,20,20,15)))})
        payload={"scope":scope,"rows":cal,"audit":None};write_json(auditfile,payload)
        out=command(ops,"app.hub.experiment","calibrate","--fixture",auditfile)
        require(out["status"]=="hold_old","unreviewed calibration promoted")
        payload["audit"]={"model":"fixture-independent","decision":"pass","evaluation_digest":out["report_digest"]}
        write_json(auditfile,payload);second=command(ops,"app.hub.experiment","calibrate","--fixture",auditfile)
        require(second["status"] in ("fixture_pass","hold_old") and not second["real_promotion"],"invalid candidate")
        require(second["status"]=="fixture_pass","calibration candidate did not pass")
        initial=[25,20,20,20,15];active=hash_({"scope":scope,"weights":initial})
        state={"current":active,"previous":None,"versions":{active:initial},"used_datasets":[]}
        trans={"scope":scope,"reports":[{"scope":scope,"content":r["content"],"published":r["published"],"window":72,"error":-8} for r in cal[-3:]],
               "calibration":payload,"state":state,"monitoring":{"scope":scope,"version":active,"windows":[]}}
        transfile=w/"transition.json";write_json(transfile,trans)
        promoted=command(ops,"app.hub.experiment","transition","--fixture",transfile)
        require(promoted["status"]=="fixture_promoted" and not promoted["real_promotion"],"fixture not promoted")
        trans["state"]={k:promoted[k] for k in ("current","previous","versions","used_datasets")}
        trans["monitoring"]={"scope":scope,"version":promoted["current"],"windows":[{"end":utc(cutoff+timedelta(days=i)),"baseline_mae":10,"active_mae":20} for i in range(3)]}
        write_json(transfile,trans)
        rolled=command(ops,"app.hub.experiment","transition","--fixture",transfile)
        require(rolled["status"]=="fixture_rollback" and rolled["current"]==active,"rollback failed")
        payload["rows"]=cal[:15];write_json(auditfile,payload)
        require(command(ops,"app.hub.experiment","calibrate","--fixture",auditfile)["status"]=="hold_small_sample","small sample promoted")
        return {"status":"passed_synthetic_reference","windows":[24,72,168],"fixture_audit":second["status"],"fixture_rollback":rolled["status"],"real_publish":False,"real_model":False}
def date(v):return datetime.fromisoformat(v.replace("Z","+00:00"))
def main():
    p=argparse.ArgumentParser();p.add_argument("--collector",type=Path,required=True);p.add_argument("--ops",type=Path,required=True)
    a=p.parse_args();print(json.dumps(verify(a.collector.resolve(),a.ops.resolve()),ensure_ascii=False))
if __name__=="__main__":main()
