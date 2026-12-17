import unittest
from pathlib import Path
import pandas as pd
from backend import prepare
from rag_entail import claim,frame_scope
from benchmark_eval import generate,DOMAINS,valid,rules_for,score
from integration_fk import discover
from benchmark_retrieval import TARGETS,NLI
from rag_sources import eligible_for_fusion
import json

def declaration(df,c,scope=None):
    return dict(id='test',scope=scope or frame_scope(df),source='synthetic',statement='synthetic',claim=c,verdict='support')
class FinalCheckpointTests(unittest.TestCase):
    def setUp(self): self.df=pd.DataFrame({'ID':[1,2,3,4],'Group':['A','A','B','B'],'Slot':[1,2,1,2]})
    def finding(self,c):return next(f for f in prepare(self.df,rules=[declaration(self.df,c)])['semantic']['findings'] if f['claim']==c)
    def test_nominate_invalid_ck(self): self.assertEqual(self.finding(claim('CK',['Group']))['decision'],'reject')
    def test_nominate_nonminimal_ck(self): self.assertEqual(self.finding(claim('CK',['ID','Group']))['decision'],'reject')
    def test_nominate_other_pk(self):
        f=self.finding(claim('PK',['Group','Slot']));self.assertEqual(f['decision'],'recommend_review');self.assertFalse(f['fusion']['auto_enforce'])
    def test_wrong_scope_not_nominated(self):
        c=claim('CK',['Group']);self.assertFalse(any(f['claim']==c for f in prepare(self.df,rules=[declaration(self.df,c,'0'*64)])['semantic']['findings']))
    def test_key_missing_rejected(self):
        self.df.loc[0,'ID']=None;self.assertEqual(self.finding(claim('CK',['ID']))['decision'],'reject')
    def test_composite_fk_aligned(self):
        tables=[dict(id='p',name='P',columns=['a','b'],rows=[['A','1'],['A','2'],['B','1']]),dict(id='c',name='C',columns=['x','y'],rows=[['A','1'],['A','2'],['B','1'],['B','1']])];r=discover(tables);c=claim('FK',['x','y'],child_table='C',parent_table='P',parent_columns=['a','b']); target=next(f for f in r['candidates'] if f['semanticAssessment']['claim']==c);self.assertEqual(target['rowInclusion'],1);self.assertEqual(target['semanticAssessment']['decision'],'abstain')
    def test_oracle_changes_with_observation(self):
        for mode in ['clean','dirty']:
            df,t,labels,fks=generate(DOMAINS[0],mode,7);c,y=labels[0];self.assertTrue(y);self.assertEqual(valid(c,df,t),mode=='clean')
    def test_no_recommendation_precision_undefined(self): self.assertIsNone(score([dict(recommend=False,safe_target=True,decision='abstain')])['precision'])
    def test_target_ids_trusted(self):
        docs=json.loads(Path(__file__).with_name('knowledge.json').read_text()); ids={d['id'] for d in docs if eligible_for_fusion(d)};self.assertTrue(all(set(t)<=ids for q,t in TARGETS));self.assertTrue(all(id in ids for id,h,y in NLI))
if __name__=='__main__':unittest.main()

class ExternalEvaluationTests(unittest.TestCase):
    def test_reference_not_used_as_rules(self):
        from evaluate_external import evaluate
        df=pd.DataFrame({'ID':[1,2,3],'Group':['A','A','B']});c=claim('CK',['ID']);r=evaluate(df,{'dataset_scope':frame_scope(df),'source':'Synthetic reference','labels':[{'claim':c,'safe_target':True}]});self.assertEqual(r['metrics']['tp'],0);self.assertEqual(r['statistical_baseline']['tp'],1)
    def test_reference_wrong_scope(self):
        from evaluate_external import evaluate
        with self.assertRaises(ValueError):evaluate(pd.DataFrame({'ID':[1]}),{'dataset_scope':'0'*64})
