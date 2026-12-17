import unittest,json
from pathlib import Path
from rag_sources import authentication
class SourceTests(unittest.TestCase):
    def setUp(self):
        self.docs={d['id']:d for d in json.loads(Path(__file__).with_name('knowledge.json').read_text())}
    def test_reviewed(self):
        self.assertEqual(authentication(self.docs['pg-pk'])['status'],'source_supported')
    def test_unknown(self):
        self.assertFalse(authentication({'id':'unknown'})['eligible_for_semantic_fusion'])
    def test_changed_text(self):
        self.assertEqual(authentication(dict(self.docs['pg-pk'],text='changed'))['status'],'stale_review')
    def test_changed_scope(self):
        self.assertFalse(authentication(dict(self.docs['pg-pk'],scope='other'))['eligible_for_semantic_fusion'])
    def test_changed_url(self):
        self.assertFalse(authentication(dict(self.docs['pg-pk'],source='https://example.org'))['eligible_for_semantic_fusion'])
    def test_counts(self):
        self.assertEqual(sum(authentication(d)['status']=='source_supported' for d in self.docs.values()),json.loads(Path(__file__).with_name('KB_EXPANSION_CHECKPOINT.json').read_text())['source_supported'])
    def test_corrected_sqlite(self):
        result=authentication(self.docs['sqlite-types'])
        self.assertEqual(result['status'],'source_supported')
        self.assertTrue(result['eligible_for_semantic_fusion'])
