"""Restricted SQLite SQL import. No external databases, extensions or arbitrary queries."""
import sqlite3, time, os
from contextlib import closing
import pandas as pd
from physical import ident
from pipeline import analyze
from semantic import assess
from anomaly import report
from rag_entail import claim

def import_sql(raw):
 text=raw.decode('utf-8-sig'); deadline=time.monotonic()+8
 with closing(sqlite3.connect(':memory:')) as db:
  db.enable_load_extension(False)
  db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
  db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 100)
  db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
  db.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
  allowed={sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_INSERT,sqlite3.SQLITE_READ,sqlite3.SQLITE_SELECT,sqlite3.SQLITE_TRANSACTION,sqlite3.SQLITE_UPDATE}
  def auth(op,a,b,c,d):
   if op not in allowed or d or c not in (None,'main'): return sqlite3.SQLITE_DENY
   if op==sqlite3.SQLITE_UPDATE and a!='sqlite_master': return sqlite3.SQLITE_DENY
   return sqlite3.SQLITE_OK
  db.set_authorizer(auth); db.executescript(text); db.set_authorizer(None)
  db.set_progress_handler(None,0)
  names=db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall()
  if not names or len(names)>30: raise ValueError('SQL must create 1–30 ordinary tables')
  tables=[]; declared=[]; findings=[]; anomalies=[]; total=0; metadata=None
  for name,ddl in names:
   info=db.execute('PRAGMA table_info('+ident(name)+')').fetchall(); cols=[r[1] for r in info]; pk=[r[1] for r in sorted(info,key=lambda r:r[5]) if r[5]]
   if len(cols)>30: raise ValueError('Maximum 30 columns per SQL table')
   count=db.execute('SELECT count(*) FROM '+ident(name)).fetchone()[0]; total+=count
   if total>50000: raise ValueError('Maximum 50,000 SQL rows in total')
   frame=pd.read_sql_query('SELECT * FROM '+ident(name),db)
   fks={}
   for r in db.execute('PRAGMA foreign_key_list('+ident(name)+')'):
    f=fks.setdefault(r[0],dict(parent=r[2],columns=[],references=[])); f['columns'].append(r[3]); f['references'].append(r[4])
   for f in fks.values():
    if any(x is None for x in f['references']): f['references']=[r[1] for r in sorted(db.execute('PRAGMA table_info('+ident(f['parent'])+')').fetchall(),key=lambda r:r[5]) if r[5]]
    declared.append(claim('FK',f['columns'],child_table=name,parent_table=f['parent'],parent_columns=f['references']))
   if pk: declared.append(claim('PK',pk)|{'table':name})
   unique=[]
   for idx in db.execute('PRAGMA index_list('+ident(name)+')'):
    if idx[2] and not idx[4] and idx[3]!='pk':
     k=[r[2] for r in db.execute('PRAGMA index_info('+ident(idx[1])+')')];
     if k and all(k): unique.append(k); declared.append(claim('CK',k)|{'table':name,'declaration':'UNIQUE; nullable columns may not form a candidate key'})
   tables.append(dict(name=name,columns=cols,primary_key=pk,foreign_keys=list(fks.values()),unique_keys=unique,not_null=[r[1] for r in info if r[3]],types={r[1]:r[2] for r in info},row_count=count))
   constraints=[]; stats=[]
   if count>=2:
    res=analyze(frame); stats=res['statistical_results']; constraints=[dict(kind='CK',lhs=list(k),status='observed key',observed_unique_complete=True,observed_minimal=True,row_count=count) for k in res['keys']]
    if res['primary_key']: constraints.append(dict(kind='PK',lhs=list(res['primary_key']),status='observed key',observed_unique_complete=True,observed_minimal=True,row_count=count))
   for a in report(frame,[pk] if pk else [])['findings'] if count else []: anomalies.append(dict(type=a['kind'],location=name+'.'+', '.join(a['columns']),message=str(a['affected_rows'])+' affected rows',detail=a['reason']))
   sem=assess(stats,columns=cols,constraints=constraints,embedding_model=os.getenv('SCHEMALENS_EMBEDDING_MODEL'),nli_model=os.getenv('SCHEMALENS_NLI_MODEL')); findings.extend(dict(f,claim=f['claim']|{'table':name}) for f in sem.pop('findings')); metadata=sem
  declared_evidence=[]
  for t in tables:
   cs=[]
   for c in declared:
    if c.get('table',c.get('child_table'))!=t['name']: continue
    r={k:v for k,v in c.items() if k not in ('table','declaration')}; r['status']='SQL declaration; not machine prediction'; cs.append(r)
   if cs:
    sem=assess([],columns=t['columns'],constraints=cs); declared_evidence.extend(dict(f,claim=f['claim']|{'table':t['name']}) for f in sem['findings'])
  violations=db.execute('PRAGMA foreign_key_check').fetchall()
  for v in violations[:100]: anomalies.append(dict(type='foreign key violation',location=v[0],message='Unmatched parent reference',detail=str(v)))
  schema=';\n'.join(r[1] for r in names)+';\n'; indexes=db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall(); schema+=''.join(r[0]+';\n' for r in indexes)
  notes=['Imported SQL schema preserved; no automatic cross-table decomposition or S1 recompilation.','Declared constraints are separate from observed predictions.','No row-based validation for empty tables.' if not total else 'Foreign-key violations: '+str(len(violations))]
  design=dict(status='Passed' if not violations else 'Blocked: foreign key violations',tables=tables,sql=schema,migration='',notes=notes)
  return dict(rows=total,columns=[],s0=findings,declared=declared,declared_evidence=declared_evidence,designs={'Imported':design},anomalies=anomalies,semantic=metadata,audit=[],sql_input=True)
