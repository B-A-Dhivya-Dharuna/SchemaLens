import unittest
import pandas as pd
from rag_values import profile, enrich, profiles
from semantic import assess

class ValueTests(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(profile(pd.Series(['09:30','14:45']))['observed_shape'],'clock_time')
    def test_codes(self):
        p=profile(pd.Series(['N','HS','FS','LW','N']))
        self.assertEqual(p['observed_shape'],'short_code_like'); self.assertEqual(p['meaning_status'],'unconfirmed')
    def test_invalid(self):
        self.assertEqual(profile(pd.Series(['25:99','2025-02-30']))['observed_shape'],'other_text')
    def test_missing(self):
        self.assertEqual(profile(pd.Series([None,' ',float('nan')]))['observed_shape'],'empty')
    def test_mixed(self):
        self.assertEqual(profile(pd.Series(['09:30','N']))['observed_shape'],'mixed')
    def test_bound(self):
        p=profile(pd.Series(range(5000))); self.assertEqual(p['sampled_rows'],2048); self.assertTrue(p['sample_only'])
    def test_privacy(self):
        p=profiles(pd.DataFrame({'Secret':['private@example.com'],'Code':['P001']}))
        q=enrich(dict(domain_query='secret code',pattern_query='code',rule_query='fixed'),['Secret'],'Code',p)
        self.assertNotIn('private@example.com',str(q)); self.assertNotIn('P001',str(q)); self.assertEqual(q['rule_query'],'fixed')
    def test_integration(self):
        p=profiles(pd.DataFrame({'ReleaseTime':['N','HS','FS','LW','N']}))
        f=assess([dict(lhs=['Release Date'],rhs='ReleaseTime',status='supported')],columns=['MovieName','Genre','Release Date','ReleaseTime'],value_profiles=p)['findings'][0]
        self.assertIn('categorical code',f['query_plan']['domain_query']); self.assertEqual(f['decision'],'abstain')
