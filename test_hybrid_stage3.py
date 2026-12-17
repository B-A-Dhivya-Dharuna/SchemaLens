import unittest
from unittest.mock import patch
from semantic import Retriever, assess
from hybrid import HybridRetriever

DOCS=[dict(id='a',source='https://example.org/a',text='student identifier'),dict(id='b',source='https://example.org/b',text='pupil registration'),dict(id='c',source='https://example.org/c',text='soil rainfall')]
class Encoder:
    def encode(self,texts):
        return [[1,0] if t in ('student identifier','student') else [.8,.6] if t=='pupil registration' else [0,1] for t in texts]
class Tests(unittest.TestCase):
    def test_fusion(self):
        h=HybridRetriever(Retriever(DOCS),Encoder(),'fixture').search('student')
        self.assertEqual([x['id'] for x in h],['a','b'])
        self.assertAlmostEqual(h[0]['retrieval_score'],2/61)
        self.assertEqual(h[1]['retrieval_channels'],['dense'])
        self.assertEqual(h[1]['source'],DOCS[1]['source'])
    def test_generic(self):
        self.assertEqual(HybridRetriever(Retriever(DOCS),Encoder(),'fixture').search('id name date'),[])
    def test_empty(self):
        self.assertEqual(HybridRetriever(Retriever([]),Encoder(),'fixture').search('student'),[])
    def test_zero(self):
        class Zero:
            def encode(self,t): return [[0,0] for _ in t]
        with self.assertRaises(ValueError): HybridRetriever(Retriever(DOCS),Zero(),'fixture')
    def test_query_failure(self):
        class Broken:
            def encode(self,t):
                if len(t)==1: raise RuntimeError('query failure')
                return [[1,0] for _ in t]
        with patch('hybrid.local_encoder',return_value=Broken()):
            r=assess([dict(lhs=['Student_ID'],rhs='Course_ID',status='supported')],embedding_model='fixture',columns=['Student_ID','Course_ID'])
        self.assertIn('Query-time',r['fallback_reason']); self.assertIn('BM25',r['method']); self.assertEqual(r['findings'][0]['decision'],'abstain')
    def test_load_failure(self):
        with patch('hybrid.local_encoder',side_effect=RuntimeError('missing model')):
            r=assess([],embedding_model='fixture')
        self.assertIn('missing model',r['fallback_reason'])
if __name__=='__main__': unittest.main()
