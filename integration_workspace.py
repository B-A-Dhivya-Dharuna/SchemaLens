"""Independent raw-table staging; never mutates the legacy inference workspace."""
import csv, io, hashlib, uuid, threading, re
from pathlib import PurePosixPath
from collections import Counter
from fastapi import APIRouter, UploadFile, HTTPException

router = APIRouter(prefix='/api/workspace', tags=['Multi-table staging'])
lock = threading.RLock()
workspace = {'id': uuid.uuid4().hex, 'revision': 0, 'tables': {}}
MAX_BYTES = 25_000_000
MAX_TABLES = 20
MAX_TOTAL = 100_000_000

def parse(data):
    # Preserve lexical identifiers, whitespace, literal NA and leading zeroes.
    try: text = data.decode('utf-8-sig')
    except UnicodeDecodeError as e: raise ValueError('UTF-8 CSV required') from e
    if '\x00' in text: raise ValueError('NUL bytes not supported')
    reader = csv.reader(io.StringIO(text, newline=''), strict=True)
    header = next(reader, None)
    if not header or any(not x.strip() for x in header): raise ValueError('Nonempty column names required')
    if len({x.casefold() for x in header}) != len(header): raise ValueError('Duplicate column names')
    rows = []
    for row in reader:
        if len(row) != len(header): raise ValueError(f'Invalid record width at CSV line {reader.line_num}')
        rows.append(tuple(row))
    if not rows: raise ValueError('At least one data record required')
    return tuple(header), tuple(rows)

def describe(t):
    return {k:v for k,v in t.items() if k not in ('raw','rows')} | {'rowCount':len(t['rows']), 'preview':[dict(zip(t['columns'],r)) for r in t['rows'][:5]]}

def snapshot():
    return {'workspace':workspace['id'],'revision':workspace['revision'],'tables':[describe(t) for t in workspace['tables'].values()]}

def check(w, rev):
    if w != workspace['id'] or rev != workspace['revision']: raise HTTPException(409,'Stale workspace revision; refresh')

@router.get('')
def get_workspace():
    with lock: return snapshot()

@router.post('/tables')
def add_table(file:UploadFile, workspace_id:str, revision:int, name:str|None=None):
    filename=(file.filename or '').replace('\\','/')
    if not filename.lower().endswith('.csv'): raise HTTPException(400,'CSV required')
    name=name if name is not None else PurePosixPath(filename).stem
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}',name) or name.lower().startswith('sqlite_'): raise HTTPException(422,'Use a nonreserved ASCII SQL table identifier')
    data=file.file.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES: raise HTTPException(413,'File exceeds 25 MB')
    try: columns,rows=parse(data)
    except (ValueError,csv.Error) as e: raise HTTPException(422,str(e)) from e
    with lock:
        check(workspace_id,revision)
        tables=workspace['tables']
        if any(t['name'].casefold()==name.casefold() for t in tables.values()): raise HTTPException(409,'Table name already exists')
        if len(tables)>=MAX_TABLES or sum(len(t['raw']) for t in tables.values())+len(data)>MAX_TOTAL: raise HTTPException(413,'Workspace staging limit reached')
        tid=uuid.uuid4().hex
        tables[tid]=dict(id=tid,name=name,filename=filename,sha256=hashlib.sha256(data).hexdigest(),columns=columns,rows=rows,raw=data)
        workspace['revision']+=1
        return snapshot()

@router.delete('/tables/{tid}')
def remove_table(tid:str, workspace_id:str, revision:int):
    with lock:
        check(workspace_id,revision)
        if tid not in workspace['tables']: raise HTTPException(404,'Unknown table')
        del workspace['tables'][tid]; workspace['revision']+=1
        return snapshot()

@router.get('/tables/{tid}/raw')
def raw_table(tid:str):
    from fastapi.responses import Response
    with lock:
        if tid not in workspace['tables']: raise HTTPException(404,'Unknown table')
        return Response(workspace['tables'][tid]['raw'],media_type='text/csv')

@router.post('/key-check')
def key_check(payload:dict):
    with lock:
        check(payload.get('workspace'),payload.get('revision'))
        tid=payload.get('table'); cols=payload.get('columns')
        if not isinstance(tid,str) or tid not in workspace['tables']: raise HTTPException(404,'Unknown table')
        t=workspace['tables'][tid]
        if not isinstance(cols,list) or not cols or any(not isinstance(c,str) or c not in t['columns'] for c in cols) or len(set(cols))!=len(cols): raise HTTPException(422,'Invalid key columns')
        idx=[t['columns'].index(c) for c in cols]; keys=[tuple(r[i] for i in idx) for r in t['rows']]
        complete=[k for k in keys if all(v!='' for v in k)]; counts=Counter(complete)
        return {'table':tid,'columns':cols,'rows':len(keys),'incomplete':len(keys)-len(complete),'duplicateRows':sum(n for n in counts.values() if n>1),'uniqueComplete':len(counts),'observedUniqueComplete':len(counts)==len(keys),'nullPolicy':'Empty CSV fields only; lexical comparison; no domain key assertion'}
