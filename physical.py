"""Physical schema and lossless loaded-value migration, separate from legacy renderer."""
import sqlite3, re, json
from contextlib import closing
from collections import Counter
from sql_export import ident, affinity, value

def representation_flags(df,res):
    flags=[]
    for lhs,rhs,_ in res['fds']:
        c=lhs[0]; sub=df[[c,rhs]].dropna()
        if len(sub)<10: continue
        parsed=sub[c].astype(str).str.extract(r'^\s*[+-]?\d+(?:\.\d+)?\s+([A-Za-z]+)\s*$')[0].str.lower().str.replace(r's$','',regex=True)
        if parsed.isna().any() or parsed.nunique()<2: continue
        pairs=sub.assign(unit=parsed).groupby('unit')[rhs].nunique()
        if pairs.max()==1:
            flags.append(dict(lhs=list(lhs),rhs=rhs,reason='Numeric measurement suffix alone determines RHS in observed complete rows; defer entity extraction.',rows=len(sub),units={str(k):str(v) for k,v in sub.assign(unit=parsed).groupby('unit')[rhs].first().items()}))
    return flags

def migrate(df,design):
    tables=[]; names=set(); notes=[]
    def name(s):
        base=s; i=2
        while s.casefold() in names: s=f'{base}_{i}'; i+=1
        names.add(s.casefold()); return s
    def add(n,cols,pk,rows,fks=(),types=None):
        if len({c.casefold() for c in cols})!=len(cols): raise ValueError('column identifier collision')
        t=dict(name=n,columns=cols,primary_key=pk,foreign_keys=list(fks),types=types or {c:affinity(df[c]) for c in cols},rows=list(rows)); tables.append(t); return t
    def fk(cols,parent,refs): return dict(columns=cols,parent=parent,references=refs)
    def vals(cols): return [tuple(value(v,affinity(df[c])) for c,v in zip(cols,r)) for r in df[cols].itertuples(index=False,name=None)]
    main=design['main']; pk=main['pk']; mappings=[]
    try:
        if not pk or df[pk].isna().any().any() or df.duplicated(pk).any(): raise ValueError('full source needs a complete unique proposed key; duplicate multiplicity not silently discarded')
        aliases={t['name']:name(t['name']) for t in design['tables']}
        for t in design['tables']:
            if t['kind']=='list': continue
            refs=[]
            for r in design['rels']:
                if r['kind']=='fk' and r['child']==t['name']:
                    refs.append(fk([r['col']],aliases[r['parent']],[r['col']]))
            add(aliases[t['name']],t['cols'],t['pk'],dict.fromkeys(vals(t['cols'])),refs)
        for t in design['tables']:
            if t['kind']!='list': continue
            c=t['cols'][0]; sep=t['list']['sep']; item=aliases[t['name']]; link=name(main['name']+'_'+t['name']); pos='__position'; raw='__raw_piece'
            while pos in pk+[c]: pos+='_' 
            while raw in pk+[c,pos]: raw+='_' 
            items=set(); links=[]
            for row in vals(pk+[c]):
                if row[-1] is None: continue
                for i,piece in enumerate(row[-1].split(sep)):
                    token=piece.strip(); items.add((token,)); links.append((*row[:-1],i,token,piece))
            add(item,[c],[c],sorted(items),types={c:'TEXT'})
            add(link,pk+[pos,c,raw],pk+[pos],links,[fk(pk,aliases[main['name']],pk),fk([c],item,[c])],{**{k:affinity(df[k]) for k in pk},pos:'INTEGER',c:'TEXT',raw:'TEXT'})
            mappings.append((c,sep,link,pos,raw))
        ddl=[]
        for t in tables:
            parts=[ident(c)+' '+t['types'][c]+(' NOT NULL' if c in t['primary_key'] else '') for c in t['columns']]
            if t['primary_key']: parts.append('PRIMARY KEY ('+', '.join(map(ident,t['primary_key']))+')')
            for f in t['foreign_keys']: parts.append('FOREIGN KEY ('+', '.join(map(ident,f['columns']))+') REFERENCES '+ident(f['parent'])+' ('+', '.join(map(ident,f['references']))+')')
            ddl.append('CREATE TABLE '+ident(t['name'])+' (\n  '+',\n  '.join(parts)+'\n);')
        sql='PRAGMA foreign_keys=ON;\nBEGIN;\n'+'\n'.join(ddl)+'\nCOMMIT;\n'
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(sql); db.execute('BEGIN'); db.execute('PRAGMA defer_foreign_keys=ON')
            inserts=[]
            for t in tables:
                prefix='INSERT INTO '+ident(t['name'])+' VALUES ('
                db.executemany(prefix+','.join('?' for _ in t['columns'])+')',t['rows'])
                for row in t['rows']:
                    literals=[db.execute('SELECT quote(?)',(v,)).fetchone()[0] for v in row]
                    if any(isinstance(v,str) and '\x00' in v for v in row): raise ValueError('embedded NUL unsupported in SQL text export')
                    inserts.append(prefix+','.join(literals)+');')
            db.commit()
            if db.execute('PRAGMA foreign_key_check').fetchall(): raise ValueError('foreign key violations')
            # Read back every table, reconstruct using declared FK links and ordered pieces.
            data={t['name']:db.execute('SELECT * FROM '+ident(t['name'])).fetchall() for t in tables}
            by={t['name']:t for t in tables}; root=by[aliases[main['name']]]
            lookup={t['name']:{tuple(r[t['columns'].index(k)] for k in t['primary_key']):dict(zip(t['columns'],r)) for r in data[t['name']]} for t in tables}
            pieces={}
            for c,sep,link,pos,raw in mappings:
                t=by[link]; groups={}
                for r in data[link]: groups.setdefault(r[:len(pk)],[]).append((r[len(pk)],r[-1]))
                pieces[c]={k:sep.join(v for _,v in sorted(g)) for k,g in groups.items()}
            def expand(t,row,seen):
                for f in t['foreign_keys']:
                    p=f['parent']; key=tuple(row[k] for k in f['columns'])
                    if p in seen: continue
                    if key not in lookup[p]: raise ValueError('unresolved scalar reference')
                    parent=expand(by[p],dict(lookup[p][key]),seen|{p})
                    for k,v in parent.items():
                        if k in row and row[k]!=v: raise ValueError('conflicting reconstructed value')
                        row[k]=v
                return row
            reconstructed=[]
            for r in data[root['name']]:
                row=expand(root,dict(zip(root['columns'],r)),{root['name']}); key=tuple(row[k] for k in pk)
                for c in pieces: row[c]=pieces[c].get(key)
                reconstructed.append(tuple(row[c] for c in df.columns))
            if Counter(reconstructed)!=Counter(vals(list(df.columns))): raise ValueError('round-trip mismatch')
            migration=sql+'BEGIN;\nPRAGMA defer_foreign_keys=ON;\n'+'\n'.join(inserts)+'\nCOMMIT;\n'
            with closing(sqlite3.connect(':memory:')) as replay:
                replay.executescript(migration)
                for t in tables:
                    if Counter(replay.execute('SELECT * FROM '+ident(t['name'])).fetchall())!=Counter(data[t['name']]): raise ValueError('export replay mismatch')
        return dict(status='Passed',rows=len(reconstructed),sql=sql,migration=migration,tables=[{k:v for k,v in t.items() if k!='rows'}|{'row_count':len(t['rows'])} for t in tables],notes=['Round trip compares loaded values, not original CSV bytes. List identity is token text, not verified person identity. Ordered raw pieces preserve whitespace and repeated items.'])
    except (ValueError,KeyError,TypeError,OverflowError,sqlite3.Error) as e: return dict(status='Blocked: '+str(e),tables=[],sql='',migration='',notes=[])
