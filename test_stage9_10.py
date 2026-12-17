import json, unittest
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import pandas as pd
from rag_entail import claim, frame_scope, assess_claim, validate_rules
from rag_fusion import fuse
from semantic import assess
from backend import run
from integration_fk import discover
from rag_sources import eligible_for_fusion

ROOT=Path(__file__).parent
SCOPE='a'*64
FD=claim('FD',['Department_ID'],'Department_Name')
R=dict(lhs=['Department_ID'],rhs='Department_Name',status='supported',full_exact=True,full_coverage=1)
def rule(c=FD,verdict='support',scope=SCOPE,id='r1'):
    return dict(id=id,scope=scope,source='Synthetic fixture only',statement='Fixture declaration',verdict=verdict,claim=c)
def evaluate(r=R,rules=(),scope=SCOPE,**kwargs):
    return assess([r],columns=['Department_ID','Department_Name'],scope=scope,rules=rules,**kwargs)['findings'][0]

class EntailmentFusionTests(unittest.TestCase):
    def test_general_reference_abstains(self):
        f=assess([dict(R,lhs=['Patient_ID'],rhs='Diagnosis')],columns=['Patient_ID','Diagnosis','Encounter_ID'])['findings'][0]; self.assertTrue(f['retrieved']); self.assertEqual(f['semantic_status'],'insufficient_evidence'); self.assertEqual(f['fusion']['evidence_grade'],'observed_only')
    def test_support(self):
        f=evaluate(rules=[rule()]); self.assertEqual(f['decision'],'recommend_review'); self.assertFalse(f['fusion']['auto_enforce']); self.assertIsNone(f['fusion']['score'])
    def test_contradiction(self): self.assertEqual(evaluate(rules=[rule(verdict='contradict')])['decision'],'reject')
    def test_conflict(self): self.assertEqual(evaluate(rules=[rule(),rule(verdict='contradict',id='r2')])['decision'],'review')
    def test_scope_mismatch(self): self.assertEqual(evaluate(rules=[rule(scope='b'*64)])['decision'],'abstain')
    def test_reverse_direction(self): self.assertEqual(evaluate(rules=[rule(claim('FD',['Department_Name'],'Department_ID'))])['decision'],'abstain')
    def test_structural_failure(self): self.assertEqual(evaluate(dict(R,full_exact=False),rules=[rule()])['decision'],'reject')
    def test_missing_coverage(self): self.assertEqual(evaluate(dict(R,full_coverage=.9),rules=[rule()])['decision'],'abstain')
    def test_design_block(self): self.assertEqual(evaluate(dict(R,design_blocked=True),rules=[rule()])['decision'],'reject')
    def test_archive_never_promotes(self):
        f=evaluate(rules=[rule()],trusted_only=False); self.assertEqual(f['decision'],'abstain'); self.assertFalse(f['entailment']['reference_evidence'])
    def test_duplicate_rule_ids(self):
        with self.assertRaises(ValueError): validate_rules([rule(),rule()])
    def test_invalid_scope(self):
        with self.assertRaises(ValueError): validate_rules([rule(scope='not a hash')])
    def test_composite_order(self): self.assertEqual(claim('CK',['a','b']),claim('CK',['b','a']))
    def test_fk_pairing(self):
        c=lambda a,b:claim('FK',a,child_table='Child',parent_table='Parent',parent_columns=b)
        self.assertEqual(c(['a','b'],['x','y']),c(['b','a'],['y','x'])); self.assertNotEqual(c(['a','b'],['x','y']),c(['a','b'],['y','x']))
    def test_scope_changes(self):
        a=pd.DataFrame({'A':[1,2]}); b=pd.DataFrame({'A':[1,3]}); self.assertNotEqual(frame_scope(a),frame_scope(b)); self.assertEqual(frame_scope(a),frame_scope(a.copy()))
    def test_forged_hit_excluded(self):
        doc=next(d for d in json.loads((ROOT/'knowledge.json').read_text()) if eligible_for_fusion(d)); text='fabricated support'
        h=dict(id=doc['id'],source=doc['source'],excerpt=text,sha256=sha256(text.encode()).hexdigest(),verification={'classification':'design_guidance'})
        self.assertEqual(assess_claim(FD,[h],{doc['id']:doc})['excluded_passage_ids'],[doc['id']])
    def test_nli_cannot_promote(self):
        with patch('rag_nli.local_nli',return_value=lambda p,h:dict(entailment=.99,neutral=.005,contradiction=.005)):
            f=assess([dict(R,lhs=['Patient_ID'],rhs='Diagnosis')],columns=['Patient_ID','Diagnosis','Encounter_ID'],nli_model='fixture')['findings'][0]; self.assertTrue(f['entailment']['nli_diagnostics']); self.assertEqual(f['decision'],'abstain'); self.assertFalse(f['entailment']['nli_diagnostics'][0]['used_in_fusion'])
    def test_nli_fallback(self):
        with patch('rag_nli.local_nli',side_effect=RuntimeError('offline')):
            r=assess([R],nli_model='fixture'); self.assertIn('offline',r['nli_error']); self.assertEqual(r['findings'][0]['decision'],'abstain')
    def test_ck_pk_distinct(self):
        obs=dict(observed_unique_complete=True,observed_minimal=True,row_count=10)
        self.assertEqual(fuse('CK',obs,{'status':'support'})['decision'],'recommend_review'); self.assertEqual(fuse('PK',dict(obs,observed_minimal=False),{'status':'support'})['decision'],'reject')
    def test_full_backend_and_declared_conflict(self):
        df=pd.read_csv(ROOT/'students_courses.csv'); base=run(df); sem=base['semantic']; self.assertEqual(base['physical']['status'],'Passed'); self.assertEqual({f['kind'] for f in sem['findings']},{'FD','PK','CK','FK'})
        f=next(f for f in sem['findings'] if f['kind']=='CK'); new=run(df,rules=[rule(f['claim'],scope=sem['dataset_scope'])]); g=next(g for g in new['semantic']['findings'] if g['claim']==f['claim']); self.assertEqual(g['decision'],'recommend_review'); self.assertEqual(base['physical']['sql'],new['physical']['sql'])
    def test_nominated_fd_counterexample(self):
        df=pd.DataFrame({'ID':[1,2,3,4],'Dept':['A','A','B','B'],'Name':['X','Y','Z','W']}); c=claim('FD',['Dept'],'Name'); r=run(df,rules=[rule(c,scope=frame_scope(df))]); f=next(f for f in r['semantic']['findings'] if f['claim']==c); self.assertEqual(f['fusion']['structural_status'],'fail'); self.assertEqual(f['decision'],'reject')
    def test_cross_fk(self):
        tables=[dict(id='p',name='Parent',columns=['dept'],rows=[['A'],['B']]),dict(id='c',name='Child',columns=['id','dept'],rows=[['1','A'],['2','A'],['3','B'],['4','']])]; a=discover(tables); f=next(x for x in a['candidates'] if x['childTable']=='Child' and x['childColumns']==['dept'] and x['parentColumns']==['dept']); self.assertFalse(f['enforcementEligible']); self.assertEqual(f['semanticAssessment']['decision'],'reject'); b=discover(tables,semantic_limit=0); self.assertEqual(b['semanticOmitted'],len(b['candidates']))
    def test_cross_fk_supported(self):
        tables=[dict(id='p',name='Parent',columns=['dept'],rows=[['A'],['B']]),dict(id='c',name='Child',columns=['id','dept'],rows=[['1','A'],['2','A'],['3','B']])]; a=discover(tables); c=claim('FK',['dept'],child_table='Child',parent_table='Parent',parent_columns=['dept']); b=discover(tables,rules=[rule(c,scope=a['semanticScope'])]); f=next(x for x in b['candidates'] if x.get('semanticAssessment',{}).get('claim')==c); self.assertEqual(f['semanticAssessment']['decision'],'recommend_review'); self.assertEqual(f['decision'],'pending')
