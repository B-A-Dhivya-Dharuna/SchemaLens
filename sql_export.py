"""SQLite DDL for the existing proposed layout; validate against source projections."""
import sqlite3
from contextlib import closing
import pandas as pd

def ident(s):
    return '"'+str(s).replace('"','""')+'"'

def affinity(s):
    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_integer_dtype(s): return 'INTEGER'
    if pd.api.types.is_float_dtype(s): return 'REAL'
    return 'TEXT'

def value(v, typ):
    if pd.isna(v): return None
    if typ=='INTEGER': return int(v)
    if typ=='REAL': return float(v)
    return str(v)

def generate(df, design):
    tables=[t for t in design['tables'] if t['kind']!='list']
    notes=[]; statements=[]; checks=[]
    if len(tables)!=len(design['tables']): notes.append('List entities are not exported: item parsing and junction mapping require explicit validation. Original scalar/list source columns may need separate migration.')
    names=[t['name'].casefold() for t in tables]
    if len(set(names))!=len(names) or any(len({c.casefold() for c in t['cols']})!=len(t['cols']) for t in tables):
        return dict(sql='',status='Blocked: SQLite identifier collision',checks=[],notes=notes)
    byname={t['name']:t for t in tables}
    for t in tables:
        cols=t['cols']; pk=t['pk']; parts=[ident(c)+' '+affinity(df[c])+(' NOT NULL' if c in pk else '') for c in cols]
        if pk: parts.append('PRIMARY KEY ('+', '.join(map(ident,pk))+')')
        else: notes.append(t['name']+': no primary key proposed; none invented.')
        for r in design['rels']:
            if r['kind']!='fk' or r['child']!=t['name']: continue
            c=r['col']; parent=byname.get(r['parent'])
            if parent and parent['pk']==[c] and c in cols:
                parts.append('FOREIGN KEY ('+ident(c)+') REFERENCES '+ident(parent['name'])+' ('+ident(c)+')')
            else: notes.append('Unsupported reference omitted: '+str(r))
        statements.append('CREATE TABLE '+ident(t['name'])+' (\n    '+',\n    '.join(parts)+'\n);')
    sql='-- SQLite; provisional inferred constraints, not confirmed business rules.\nPRAGMA foreign_keys = ON;\nBEGIN;\n'+'\n\n'.join(statements)+'\nCOMMIT;\n'
    status='Passed: DDL and source projection insertion'
    try:
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(sql)
            db.execute('BEGIN'); db.execute('PRAGMA defer_foreign_keys = ON')
            for t in tables:
                cols=t['cols']; data=df[cols].drop_duplicates(); types=[affinity(df[c]) for c in cols]
                rows=(tuple(value(v,typ) for v,typ in zip(row,types)) for row in data.itertuples(index=False,name=None))
                db.executemany('INSERT INTO '+ident(t['name'])+' VALUES ('+','.join('?' for c in cols)+')',rows)
                checks.append((t['name'],len(data),'Inserted'))
            violations=db.execute('PRAGMA foreign_key_check').fetchall()
            if violations: raise ValueError(f'{len(violations)} foreign key violations')
            db.commit()
    except (sqlite3.Error,ValueError,OverflowError,TypeError) as e:
        status='Failed: '+str(e)
    notes.append('Validation uses distinct projections, not a proof of lossless reconstruction or preservation of duplicate multiplicities. SQLite only; inferred types and constraints remain provisional.')
    return dict(sql=sql,status=status,checks=checks,notes=notes)
