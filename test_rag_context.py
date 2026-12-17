import unittest
from pathlib import Path
from semantic import Retriever,load_corpus,assess
from rag_context import context,queries

class ContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lex=Retriever(load_corpus(Path(__file__).with_name('knowledge.json')))
    def test_domains(self):
        for cols,expected in [(['Patient_ID','Disease','Drug'],'healthcare'),(['Student_ID','Course_ID','Grade'],'education'),(['Product_ID','Order_ID','Price'],'commerce'),(['Crop_ID','Soil_Type','Rainfall'],'agriculture'),(['MovieName','Genre','Release Date'],'media')]:
            with self.subTest(cols=cols): self.assertEqual(context(cols,self.lex)['selected'],expected)
    def test_unknown(self): self.assertIsNone(context(['ID','Name','Date'],self.lex)['selected'])
    def test_mixed(self): self.assertEqual(context(['Patient_ID','Disease','Student_ID','Course_ID'],self.lex)['status'],'mixed')
    def test_query_types(self):
        for kind in ('PK','CK','FK','FD'):
            q=queries(kind,['Dept_ID'],'Dept_Name',self.lex,'education'); self.assertIn('department',q['attribute_query']); self.assertTrue(q['rule_query'])
    def test_integration(self):
        result=assess([dict(lhs=['Dept_ID'],rhs='Dept_Name',status='supported')],columns=['Student_ID','Course_ID','Dept_ID','Dept_Name']); self.assertEqual(result['corpus_size'],1000); self.assertEqual(result['findings'][0]['decision'],'abstain'); self.assertIn('query_plan',result['findings'][0])
if __name__=='__main__': unittest.main()
