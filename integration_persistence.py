"""Durable, explicitly addressed local workspaces. Legacy routes remain independent."""
import os, json, sqlite3, uuid, hashlib, re
from pathlib import Path
from contextlib import contextmanager, closing
from fastapi import APIRouter, HTTPException, UploadFile
import integration_workspace as w
import integration_cross_review as r
from integration_fk import discover
from integration_schema import SchemaRequest, compile_schema

router=APIRouter(prefix='/api/projects',tags=['Persistent workspaces'])

def db_path():
    return Path(os.environ.get('SCHEMALENS_STORE', str(Path.home()/'.schemalens'/'workspaces.sqlite3')))

@contextmanager
def transaction():
    path=db_path(); path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=30)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, review TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS sources(project TEXT REFERENCES projects(id) ON DELETE CASCADE, id TEXT, metadata TEXT NOT NULL, raw BLOB NOT NULL, PRIMARY KEY(project,id))')
        db.commit(); db.execute('BEGIN IMMEDIATE')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback(); raise

@contextmanager
def activate(db,pid,write=False):
    row=db.execute('SELECT revision,review FROM projects WHERE id=?',(pid,)).fetchone()
    if row is None: raise HTTPException(404,'Unknown project')
    tables={}
    for tid,meta,raw in db.execute('SELECT id,metadata,raw FROM sources WHERE project=? ORDER BY rowid',(pid,)):
        t=json.loads(meta)
        if t['id']!=tid or hashlib.sha256(raw).hexdigest()!=t['sha256']: raise HTTPException(500,'Stored source integrity failure')
        columns,rows=w.parse(raw); tables[tid]=dict(t,columns=columns,rows=rows,raw=raw)
    review=json.loads(row[1]) if row[1] else {}
    if review: review['config']=r.Start(**review['config'])
    with w.lock:
        oldw=dict(w.workspace); oldr=dict(r.state)
        try:
            w.workspace.clear(); w.workspace.update(id=pid,revision=row[0],tables=tables)
            r.state.clear(); r.state.update(review)
            yield
            if write:
                saved=dict(r.state)
                if saved: saved['config']=saved['config'].model_dump()
                db.execute('UPDATE projects SET revision=?,review=? WHERE id=?',(w.workspace['revision'],json.dumps(saved),pid))
                db.execute('DELETE FROM sources WHERE project=?',(pid,))
                for tid,t in w.workspace['tables'].items():
                    meta={k:v for k,v in t.items() if k not in ('raw','rows','columns')}
                    db.execute('INSERT INTO sources VALUES(?,?,?,?)',(pid,tid,json.dumps(meta),t['raw']))
        finally:
            w.workspace.clear(); w.workspace.update(oldw); r.state.clear(); r.state.update(oldr)

@router.post('')
def create():
    pid=uuid.uuid4().hex
    with transaction() as db: db.execute('INSERT INTO projects VALUES(?,0,NULL)',(pid,))
    return {'workspace':pid,'revision':0,'tables':[]}

@router.get('')
def listing():
    with transaction() as db: return [{'workspace':p,'revision':v} for p,v in db.execute('SELECT id,revision FROM projects ORDER BY rowid')]

@router.get('/{pid}')
def snapshot(pid:str):
    with transaction() as db,activate(db,pid): return w.snapshot()

@router.post('/{pid}/tables')
def add(pid:str,file:UploadFile,revision:int,name:str|None=None):
    with transaction() as db,activate(db,pid,True): return w.add_table(file,pid,revision,name)

@router.delete('/{pid}/tables/{tid}')
def remove(pid:str,tid:str,revision:int):
    with transaction() as db,activate(db,pid,True): return w.remove_table(tid,pid,revision)

@router.get('/{pid}/tables/{tid}/raw')
def raw(pid:str,tid:str):
    with transaction() as db,activate(db,pid): return w.raw_table(tid)

@router.post('/{pid}/key-check')
def key_check(pid:str,payload:dict):
    with transaction() as db,activate(db,pid): return w.key_check(payload)

@router.post('/{pid}/discover')
def discovery(pid:str,revision:int):
    with transaction() as db,activate(db,pid):
        w.check(pid,revision); return discover(list(w.workspace['tables'].values()))

@router.post('/{pid}/compile-schema')
def compile_project(pid:str,p:SchemaRequest):
    with transaction() as db,activate(db,pid):
        w.check(p.workspace,p.revision)
        try: return compile_schema(list(w.workspace['tables'].values()),p.primary_keys,p.foreign_keys)
        except (ValueError,sqlite3.Error) as e: raise HTTPException(422,str(e)) from e

@router.post('/{pid}/review/start')
def start(pid:str,p:r.Start):
    with transaction() as db,activate(db,pid,True): return r.start(p)

@router.get('/{pid}/review')
def review(pid:str,revision:int):
    with transaction() as db,activate(db,pid): return r.get(pid,revision)

@router.put('/{pid}/review/decision')
def change(pid:str,p:r.Change):
    with transaction() as db,activate(db,pid,True): return r.change(p)
