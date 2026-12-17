import unittest
from semantic import Retriever, assess
from rag_levels import retrieve_levels
from rag_context import queries
from hybrid import HybridRetriever

class LevelsTests(unittest.TestCase):
    def setUp(self):
        self.docs=[dict(id=i,source='https://example.org/'+i,domain=d,text=t) for i,d,t in [('a','education','Department identifier department name'),('b','healthcare','Department identifier department name'),('c','patterns','Department foreign key relationship'),('d','database','Functional dependency equal values tuples schema constraint'),('e','database','Unrelated storage index')]]
        self.lex=Retriever(self.docs)
        self.plan=queries('FD',['Dept_ID'],'Dept_Name',self.lex,'education')
    def test_scopes(self):
        levels=retrieve_levels(self.lex,self.lex,self.plan,{'selected':'education'})
        self.assertEqual([[h['id'] for h in x['retrieved']] for x in levels],[['a'],['c'],['d']])
    def test_unknown(self):
        levels=retrieve_levels(self.lex,self.lex,self.plan,{})
        self.assertEqual(levels[0]['eligible_count'],0); self.assertEqual(levels[2]['retrieved'][0]['evidence_role'],'general_rule')
    def test_no_match(self):
        lex=Retriever([self.docs[-1]])
        self.assertFalse(any(x['retrieved'] for x in retrieve_levels(lex,lex,self.plan,{})))
    def test_hybrid_scope(self):
        class Encoder:
            def encode(self,t): return [[1,0] for _ in t]
        hybrid=HybridRetriever(self.lex,Encoder(),'fixture',candidate_limit=1)
        self.assertEqual([h['id'] for h in hybrid.search('department',k=1,allowed_ids={'b'})],['b'])
    def test_real_corpus(self):
        r=assess([dict(lhs=['Release Date'],rhs='ReleaseTime',status='supported')],columns=['MovieName','Genre','Release Date','ReleaseTime'],trusted_only=False)
        f=r['findings'][0]; self.assertEqual([x['eligible_count'] for x in f['retrieval_levels']],[30,100,250]); self.assertTrue(f['retrieval_levels'][2]['retrieved']); self.assertEqual(f['decision'],'abstain')
if __name__=='__main__': unittest.main()
