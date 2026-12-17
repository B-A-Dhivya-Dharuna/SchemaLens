import unittest
from semantic import Retriever, assess
from rag_context import queries
from rag_verify import verify_candidate
from rag_levels import retrieve_levels

class VerificationTests(unittest.TestCase):
    def check(self,text,domain,level,kind='FD',change=None):
        doc=dict(id='x',source='https://example.org/x',text=text,domain=domain)
        lex=Retriever([doc]); hit=lex.search(text)[0]
        if change: hit.update(change)
        return verify_candidate(hit,level,queries(kind,['Dept_ID'],'Dept_Name',lex),doc)
    def test_context_not_entailment(self):
        r=self.check('Department identifier department name','education','domain')
        self.assertEqual(r['classification'],'contextual_evidence'); self.assertEqual(r['relationship_support'],'unconfirmed')
    def test_rule(self):
        self.assertEqual(self.check('A functional dependency requires equal determinant values.','database','rule')['classification'],'design_guidance')
    def test_keyword_only(self):
        self.assertEqual(self.check('Functional dependency conference schedule.','database','rule')['classification'],'excluded')
    def test_unrelated_pattern(self):
        self.assertEqual(self.check('A blog has a foreign key to its author.','patterns','pattern')['classification'],'excluded')
    def test_tamper(self):
        self.assertEqual(self.check('Department identifier','education','domain',change={'sha256':'bad'})['classification'],'excluded')
    def test_wrong_scope(self):
        self.assertEqual(self.check('Functional dependency equal values','education','rule')['classification'],'excluded')
    def test_refill_after_exclusion(self):
        docs=[dict(id=i,source='https://example.org/'+i,domain='database',text=t) for i,t in [('a','Functional dependency schema constraint redundancy equal values tuples.'),('b','Functional dependency schema constraint redundancy equal values tuples.')]]
        lex=Retriever(docs)
        class BrokenFirst:
            def search(self,*args,**kwargs):
                hits=lex.search(args[0],k=2); hits[0]['sha256']='bad'; return hits
        r=retrieve_levels(lex,BrokenFirst(),queries('FD',['Dept_ID'],'Dept_Name',lex),{},k=1)[2]
        self.assertEqual([h['id'] for h in r['retrieved']],['b']); self.assertEqual(r['excluded'][0]['id'],'a')
    def test_actual_corpus_abstention(self):
        r=assess([dict(lhs=['Release Date'],rhs='ReleaseTime',status='supported')],columns=['MovieName','Genre','Release Date','ReleaseTime'],trusted_only=False)
        f=r['findings'][0]; self.assertTrue(f['retrieved']); self.assertEqual(f['decision'],'abstain'); self.assertFalse(r['entailment_assessed']); self.assertTrue(all(h['verification']['relationship_support']=='unconfirmed' for h in f['retrieved']))
if __name__=='__main__': unittest.main()
