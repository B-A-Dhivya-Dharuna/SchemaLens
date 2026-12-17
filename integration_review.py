"""Review physical FK enforcement without changing inferred tables or source rows."""
import json
import re
import sqlite3
from contextlib import closing
from sql_export import ident


def signature(table, fk):
    return json.dumps([table, fk['columns'], fk['parent'], fk['references']], ensure_ascii=False, separators=(',', ':'))


def compile_review(physical, decisions, relationships):
    if physical['status'] != 'Passed':
        return dict(status=physical['status'], sql='', migration='', enforced=[], pending=[], rejected=[], row_counts={})
    by_id = {r['id']: r for r in relationships}
    enforced, pending, rejected = [], [], []
    names = set()
    ddl = []
    for table in physical['tables']:
        parts = [ident(c)+' '+table['types'][c]+(' NOT NULL' if c in table['primary_key'] else '') for c in table['columns']]
        if table['primary_key']:
            parts.append('PRIMARY KEY ('+', '.join(map(ident, table['primary_key']))+')')
        for fk in table['foreign_keys']:
            rid = signature(table['name'], fk)
            d = decisions.get(rid, {})
            name = d.get('constraintName', by_id[rid]['suggestedConstraintName'])
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', name):
                raise ValueError('Constraint name must be a SQL identifier (1–128 ASCII characters)')
            if name.casefold() in names:
                raise ValueError('Constraint names must be unique across the workspace')
            names.add(name.casefold())
            status = d.get('decision', 'pending')
            if status == 'accepted':
                enforced.append(rid)
                parts.append('CONSTRAINT '+ident(name)+' FOREIGN KEY ('+', '.join(map(ident, fk['columns']))+') REFERENCES '+ident(fk['parent'])+' ('+', '.join(map(ident, fk['references']))+')')
            elif status == 'rejected': rejected.append(rid)
            else: pending.append(rid)
        ddl.append('CREATE TABLE '+ident(table['name'])+' (\n  '+',\n  '.join(parts)+'\n);')
    sql = 'PRAGMA foreign_keys=ON;\nBEGIN;\n'+'\n'.join(ddl)+'\nCOMMIT;\n'
    if not physical['migration'].startswith(physical['sql']):
        raise ValueError('Unexpected migration format; review blocked')
    migration = sql + physical['migration'][len(physical['sql']):]
    counts = {}
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(migration)
        if db.execute('PRAGMA foreign_keys').fetchone()[0] != 1 or db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Foreign key validation failed')
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('SQLite integrity check failed')
        for t in physical['tables']:
            n = db.execute('SELECT COUNT(*) FROM '+ident(t['name'])).fetchone()[0]
            if n != t['row_count']: raise ValueError('Migration row count mismatch')
            counts[t['name']] = n
    return dict(status='Passed',sql=sql,migration=migration,enforced=enforced,pending=pending,rejected=rejected,row_counts=counts)
