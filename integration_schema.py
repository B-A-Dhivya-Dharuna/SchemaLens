"""Compile explicit reviewed keys into losslessly migrated lexical SQLite tables."""
import sqlite3
from collections import Counter
from contextlib import closing
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from integration_workspace import workspace, lock, check

router=APIRouter(prefix='/api/workspace',tags=['Multi-table schema'])
class Key(BaseModel):
    table: str
    columns: list[str]
class ForeignKey(BaseModel):
    child: Key
    parent: Key
class SchemaRequest(BaseModel):
    workspace: str
    revision: int
    primary_keys: list[Key]=Field(default_factory=list)
    foreign_keys: list[ForeignKey]=Field(default_factory=list)

def ident(s): return '"'+s.replace('"','""')+'"'
def literal(s): return "'"+s.replace("'","''")+"'"
def compile_schema(tables, primary_keys=(), foreign_keys=(), nullable_columns=()):
    if not tables: raise ValueError('No staged tables')
    byid={t['id']:t for t in tables}; pks={}; fks={i:[] for i in byid}; unique={i:set() for i in byid}
    def resolve(k):
        t=byid.get(k.table); c=tuple(k.columns)
        if t is None or not c or len(set(c))!=len(c) or any(x not in t['columns'] for x in c): raise ValueError('Invalid table or key columns')
        return t,c
    def values(t,c):
        ix=[t['columns'].index(x) for x in c]; return [tuple(r[i] for i in ix) for r in t['rows']]
    def parent_key(t,c):
        if any((t['id'],x) in nullable for x in c): raise ValueError('Key columns cannot use nullable conversion')
        v=values(t,c)
        if any('' in x for x in v) or len(set(v))!=len(v): raise ValueError('Parent key must be complete and unique')
        return set(v)
    nullable=set()
    for k in nullable_columns:
        t,c=resolve(k)
        nullable.update((t['id'],x) for x in c)
    def converted(t,row):
        return tuple(None if v=='' and (t['id'],c) in nullable else v for c,v in zip(t['columns'],row))
    for k in primary_keys:
        t,c=resolve(k)
        if k.table in pks: raise ValueError('Multiple primary keys')
        parent_key(t,c); pks[k.table]=c
    seen=set(); edges=[]
    for f in foreign_keys:
        ct,cc=resolve(f.child); pt,pc=resolve(f.parent)
        if len(cc)!=len(pc): raise ValueError('Foreign key arity mismatch')
        sig=(ct['id'],cc,pt['id'],pc)
        if sig in seen: raise ValueError('Duplicate foreign key')
        seen.add(sig); pv=parent_key(pt,pc); cv=values(ct,cc)
        # Empty strings are retained, not silently converted to SQL NULL.
        if any(v not in pv and not any(x=='' and (ct['id'],c) in nullable for c,x in zip(cc,v)) for v in cv): raise ValueError('Foreign key has missing or orphan references; lexical preservation policy blocks enforcement')
        unique[pt['id']].add(pc); fks[ct['id']].append((cc,pt,pc))
        edges.append(dict(childId=ct['id'],childTable=ct['name'],childColumns=list(cc),parentId=pt['id'],parentTable=pt['name'],parentColumns=list(pc),cardinality='one-to-one observed' if len(set(cv))==len(cv) else 'many-to-one observed',optional=any((ct['id'],c) in nullable for c in cc),decision='accepted'))
    def cols(c): return ', '.join(map(ident,c))
    ddl=[]; inserts=[]; nodes=[]
    for t in tables:
        tid=t['id']; pk=pks.get(tid,()); defs=[ident(c)+(' TEXT' if (tid,c) in nullable else ' TEXT NOT NULL')+(" CHECK ("+ident(c)+" <> '')" if c in pk else '') for c in t['columns']]
        if pk: defs.append('PRIMARY KEY ('+cols(pk)+')')
        for u in sorted(unique[tid]):
            if u!=pk: defs.append('UNIQUE ('+cols(u)+')')
            for c in u: defs.append('CHECK ('+ident(c)+" <> '')")
        for cc,pt,pc in fks[tid]: defs.append('FOREIGN KEY ('+cols(cc)+') REFERENCES '+ident(pt['name'])+' ('+cols(pc)+') DEFERRABLE INITIALLY DEFERRED')
        ddl.append('CREATE TABLE '+ident(t['name'])+' (\n  '+',\n  '.join(defs)+'\n);')
        inserts.extend('INSERT INTO '+ident(t['name'])+' VALUES ('+', '.join(('NULL' if v is None else literal(v) for v in converted(t,r)))+');' for r in t['rows'])
        nodes.append(dict(id=tid,name=t['name'],rowCount=len(t['rows']),columns=[dict(name=c,type='text',isPrimaryKey=c in pk) for c in t['columns']],primaryKey=list(pk),uniqueKeys=[list(u) for u in sorted(unique[tid]) if u!=pk]))
    sql='PRAGMA foreign_keys=ON;\n'+'\n'.join(ddl)
    migration=sql+'\nBEGIN;\n'+'\n'.join(inserts)+'\nCOMMIT;\n'
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(migration)
        if db.execute('PRAGMA foreign_key_check').fetchall(): raise ValueError('Foreign key check failed')
        for t in tables:
            if Counter(db.execute('SELECT * FROM '+ident(t['name'])))!=Counter(converted(t,r) for r in t['rows']): raise ValueError('Row preservation failed')
    return dict(sql=sql,migration=migration,tables=nodes,relationships=edges,validation=dict(status='Passed',rows=sum(len(t['rows']) for t in tables),tables=len(tables),foreignKeys=len(edges),rowMultisetPreserved=True),normalizationStatus='Not assessed; source tables unchanged',typePolicy='Explicit nullable columns map empty strings to NULL; other values preserved', nullableColumns=[dict(table=t, column=c) for t,c in sorted(nullable)])

@router.post('/compile-schema')
def endpoint(payload:SchemaRequest):
    with lock:
        check(payload.workspace,payload.revision); tables=list(workspace['tables'].values())
    try: result=compile_schema(tables,payload.primary_keys,payload.foreign_keys)
    except (ValueError,sqlite3.Error) as e: raise HTTPException(422,str(e)) from e
    with lock: check(payload.workspace,payload.revision)
    return result | dict(workspace=payload.workspace,revision=payload.revision)
