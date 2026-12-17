"""Guided single-table workflow; immutable prediction snapshots, separate review."""
import json, os, uuid, tempfile, hashlib
from pathlib import Path
from datetime import datetime, timezone
from fastapi import APIRouter, UploadFile, HTTPException
from rag_entail import claim
from physical import migrate
from schemalens_app import load
router=APIRouter(prefix='/api/guided')
def now(): return datetime.now(timezone.utc).isoformat()
def root():
 p=Path(os.getenv('SCHEMALENS_GUIDED_STORE',str(Path(__file__).parent/'guided_projects'))); p.mkdir(exist_ok=True,parents=True); return p
def path(pid):
 if len(pid)!=32 or any(c not in '0123456789abcdef' for c in pid): raise HTTPException(404,'Unknown project')
 return root()/pid
def read(pid):
 p=path(pid)/'project.json'
 if not p.exists(): raise HTTPException(404,'Unknown project')
 return json.loads(p.read_text(encoding='utf8'))
def save(p,d):
 tmp=p/'project.tmp'; tmp.write_text(json.dumps(d,ensure_ascii=False,default=str),encoding='utf8'); tmp.replace(p/'project.json')
def sig(c): return json.dumps(c,sort_keys=True,ensure_ascii=False)
@router.post('/projects')
def create(file:UploadFile,mode:str):
 from integration_api import build,clean
 if mode not in ('beginner','experienced'): raise HTTPException(422,'Choose expertise')
 ext=Path(file.filename or '').suffix.lower()
 if ext not in ('.csv','.xlsx','.sql'): raise HTTPException(422,'CSV, XLSX and SQLite-compatible SQL supported')
 raw=file.file.read(25000001)
 if len(raw)>25000000: raise HTTPException(413,'25 MB limit')
 try:
  if ext=='.sql':
   from guided_sql import import_sql
   result=import_sql(raw); pid=uuid.uuid4().hex; p=path(pid); p.mkdir(); (p/'input.sql').write_bytes(raw)
   d=clean(dict(id=pid,name=file.filename,mode='experienced',created=now(),sha256=hashlib.sha256(raw).hexdigest(),s1=None,events=[],**result))
   (p/'S0.json').write_text(json.dumps(d['s0'],ensure_ascii=False),encoding='utf8'); save(p,d); return d
  with tempfile.TemporaryDirectory() as tmp:
   f=Path(tmp)/('input'+ext); f.write_bytes(raw); df=load(str(f))
  if df.empty: raise ValueError('Empty dataset')
  df.columns=df.columns.map(str); s=build(df,Path(file.filename).stem); ctx=s['ctx']; sem=ctx['semantic']; pk=list(ctx['res']['primary_key'] or [])
  simple={'name':'Source','kind':'main','pk':pk,'cols':list(df.columns)}
  simple=migrate(df,{'main':simple,'tables':[simple],'rels':[]})
  pid=uuid.uuid4().hex; p=path(pid); p.mkdir(); (p/('input'+ext)).write_bytes(raw)
  s0=clean(sem['findings']); (p/'S0.json').write_text(json.dumps(s0,ensure_ascii=False),encoding='utf8')
  d=clean(dict(id=pid,name=file.filename,mode=mode,created=now(),sha256=hashlib.sha256(raw).hexdigest(),rows=len(df),columns=list(df.columns),s0=s0,s1=None,events=[],designs={'Simple':simple,'Balanced':ctx['physical'],'Highly Balanced':{'status':'Unavailable: validated BCNF physical compilation not connected','tables':[]}},anomalies=s['anoms'],semantic={k:v for k,v in sem.items() if k!='findings'},audit=ctx['physical_audit']))
  save(p,d); return d
 except Exception as e: raise HTTPException(422,str(e)) from e
@router.get('/projects/{pid}')
def get(pid:str): return read(pid)
@router.put('/projects/{pid}/review')
def review(pid:str,payload:dict):
 from integration_api import lock
 with lock:
  d=read(pid)
  if d['mode']!='experienced': raise HTTPException(422,'Experienced mode required')
  actions=payload.get('actions',[]); additions=payload.get('additions',[])
  if not isinstance(actions,list) or len(actions)!=len(d['s0']) or not isinstance(additions,list): raise HTTPException(422,'Review every prediction')
  def canonical(c): return claim(c['kind'],c['lhs'],c.get('rhs'),child_table=c.get('child_table'),parent_table=c.get('parent_table'),parent_columns=c.get('parent_columns'))
  try:
   out=[]
   for f,a in zip(d['s0'],actions):
    if a['action']=='accept': out.append(f['claim'])
    elif a['action']=='modify': out.append(canonical(a['claim']) | ({'table':f['claim']['table']} if 'table' in f['claim'] else {}))
    elif a['action']!='reject': raise ValueError('Every prediction needs a decision')
   out.extend(canonical(c) for c in additions)
  except (ValueError,KeyError,TypeError) as e: raise HTTPException(422,str(e)) from e
  d['s1']={'claims':list({sig(c):c for c in out}.values()),'complete':payload.get('complete') is True,'timestamp':now()}; d['events'].append({'timestamp':now(),'actions':actions,'additions':additions,'s1':d['s1']}); save(path(pid),d); return d
@router.get('/projects/{pid}/evaluation')
def evaluation(pid:str):
 d=read(pid); s=d['s1']; result={'precision':None,'recall':None,'f1':None,'status':'No complete user reference'}
 if s and s['complete']:
  a={sig(f['claim']) for f in d['s0']}; b={sig(c) for c in s['claims']}; tp=len(a&b); fp=len(a-b); fn=len(b-a); result=dict(status='S0 vs S1 agreement, not independent accuracy',precision=tp/len(a) if a else None,recall=tp/len(b) if b else None,f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,tp=tp,fp=fp,fn=fn)
 return result
