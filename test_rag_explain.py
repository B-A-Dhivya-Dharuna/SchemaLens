import unittest
from hashlib import sha256
from rag_explain import explain_fd
from semantic import assess

class ExplanationTests(unittest.TestCase):
    def setUp(self):
        self.r=dict(lhs=['Dept_ID'],rhs='Dept_Name',status='supported',error=0,coverage=1,full_exact=True,full_coverage=1,q=.001,repeated=20)
        t='Functional dependency: equal determinants imply equal dependent values.'
        self.h=dict(id='p1',excerpt=t,source='https://example.org/fd',sha256=sha256(t.encode()).hexdigest(),verification={'classification':'design_guidance'})
    def test_citation_exact(self):
        x=explain_fd(self.r,[self.h]); c=x['citations'][0]; self.assertEqual(c['excerpt'],self.h['excerpt']); self.assertEqual(c['source'],self.h['source']); self.assertEqual(x['knowledge_claims'][0]['citation_ids'],[c['label']])
    def test_deduplicate(self):
        self.assertEqual(len(explain_fd(self.r,[self.h,self.h])['citations']),1)
    def test_tamper(self):
        self.assertFalse(explain_fd(self.r,[dict(self.h,excerpt='changed')])['citations'])
    def test_excluded(self):
        self.assertFalse(explain_fd(self.r,[dict(self.h,verification={'classification':'excluded'})])['citations'])
    def test_no_evidence(self):
        x=explain_fd(self.r,[]); self.assertEqual(x['knowledge_status'],'no_role_checked_evidence'); self.assertEqual(x['semantic_decision'],'abstain')
    def test_review(self):
        x=explain_fd(dict(self.r,status='review: conflict',full_exact=False),[self.h]); self.assertTrue(x['recommendation'].startswith('Review')); self.assertFalse(x['design_changed'])
    def test_metrics(self):
        x=explain_fd(self.r,[self.h]); self.assertIn('Sample FD agreement: 100.00%',[o['text'] for o in x['data_observations']])
    def test_no_invented_metrics(self):
        x=explain_fd(dict(lhs=['A'],rhs='B',status='supported'),[]); self.assertEqual(x['data_observations'],[]); self.assertTrue(x['recommendation'].startswith('Review'))
    def test_pipeline(self):
        f=assess([self.r],columns=['Student_ID','Dept_ID','Dept_Name'])['findings'][0]; self.assertEqual(f['explanation']['semantic_decision'],'abstain'); self.assertEqual({c['passage_id'] for c in f['explanation']['citations']},{h['id'] for h in f['retrieved']})
