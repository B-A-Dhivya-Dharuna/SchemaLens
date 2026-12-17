import unittest,sqlite3
from guided_sql import import_sql
class SQLImport(unittest.TestCase):
 def test_schema_only(self):
  d=import_sql(b'CREATE TABLE p(id INTEGER PRIMARY KEY); CREATE TABLE c(id INTEGER PRIMARY KEY,pid INTEGER REFERENCES p(id));')
  self.assertEqual(d['rows'],0); self.assertEqual(d['s0'],[]); self.assertEqual(len(d['declared']),3); self.assertEqual(len(d['declared_evidence']),3); self.assertEqual(d['semantic']['active_corpus_size'],1000)
 def test_data(self):
  d=import_sql(b'CREATE TABLE p(id INTEGER PRIMARY KEY); INSERT INTO p VALUES(1),(2);'); self.assertEqual(d['rows'],2); self.assertTrue(d['s0'])
 def test_orphan(self):
  d=import_sql(b'CREATE TABLE p(id INTEGER PRIMARY KEY); CREATE TABLE c(pid INTEGER REFERENCES p(id)); INSERT INTO c VALUES(2);'); self.assertTrue(d['designs']['Imported']['status'].startswith('Blocked'))
 def test_restricted(self):
  for s in [b"ATTACH DATABASE 'x.db' AS x;",b'CREATE TABLE t(x); DROP TABLE t;',b'CREATE TABLE t(x); INSERT INTO t SELECT random();']:
   with self.assertRaises(sqlite3.Error): import_sql(s)
