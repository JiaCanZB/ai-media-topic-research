import unittest
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from topic_research.experiment import predict,metric_values
from topic_research.artifacts import ContractError
def h(x):return sha256(x.encode()).hexdigest()
def z(d):return d.strftime("%Y-%m-%dT%H:%M:%SZ")
class PredictionTest(unittest.TestCase):
    def setUp(self):
        self.scope={"platform":"douyin","account":"acct-"+"a"*40,"format":"vlog","cohort":"organic"}
        self.cutoff=datetime(2026,12,20,tzinfo=timezone.utc)
        self.values={"views":0,"likes":None,"saves":0,"comments":1,"shares":2,"follows":3}
    def row(self,i,delta,**kw):
        published=self.cutoff+timedelta(days=delta)
        return dict(scope=self.scope,family=h("family"+str(i)),content=h("content"+str(i)),published=z(published),
                    observed=z(published+timedelta(hours=72)),window=72,metrics=self.values,**kw)
    def test_no_future_or_same_family(self):
        rows=[self.row(i,-5-i) for i in range(12)]+[self.row(99,-1)]
        pred=predict(rows,self.scope,self.cutoff,h("family0"))
        self.assertEqual(pred["72"]["views"],{"n":11,"p50":0,"p10":0,"p90":0})
        self.assertEqual(pred["72"]["likes"]["n"],0)
        self.assertIsNone(pred["72"]["likes"]["p50"])
    def test_duplicate(self):
        row=self.row(1,-5)
        with self.assertRaises(ContractError):predict([row,row],self.scope,self.cutoff,h("unrelated"))
    def test_small_sample_and_scope(self):
        r=self.row(1,-5);r["scope"]={**self.scope,"platform":"tiktok"}
        result=predict([self.row(2,-5),r],self.scope,self.cutoff,h("unrelated"))
        self.assertEqual(result["72"]["views"]["n"],1)
        self.assertIsNone(result["72"]["views"]["p50"])
    def test_invalid_counts(self):
        with self.assertRaises(ContractError):metric_values({**self.values,"views":True})
