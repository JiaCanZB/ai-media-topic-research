"""Isolated fixture-only content scorer; input is explicit prepublication draft JSON.
No calls to actuals/history, no model claims. Invoke from a clean process.
"""
from __future__ import annotations
import argparse,json
from pathlib import Path
from .artifacts import check,shape,read,parse_json,canonical,digest
from .experiment import scope_check,scope_id
def run(path):
    v=parse_json(read(path))
    shape(v,"content family scope status as_of title script")
    scope_check(v["scope"]);scope_id(v["content"]);scope_id(v["family"])
    check(v["status"]=="unpublished","not_unpublished")
    title,script=v["title"],v["script"]
    check(all(type(s) is str and 0<len(s)<=20000 for s in (title,script)),"invalid_draft")
    # A mock that exercises scoring paths; not a useful real-world quality predictor.
    # Scores derive only from the allowed draft; they must never promote real rules.
    score={"hook":3+int("?" in title),"title":3+int(5<=len(title)<=60),
           "narrative":3+int(len(script.splitlines())>=3),
           "originality":3+int("owned" in script.lower() or "自摄" in script),
           "audience_benefit":3+int("compare" in script.lower() or "对比" in script)}
    return {"draft_sha256":digest(canonical(v)),"rubric":"quality-v1","scorer":"fixture-blind","scores":score}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--draft",type=Path,required=True);a=p.parse_args()
    try:print(json.dumps(run(a.draft),ensure_ascii=False))
    except (ValueError,KeyError,TypeError,OSError):p.exit(2,"blind fixture rejected\n")
if __name__=="__main__":main()
