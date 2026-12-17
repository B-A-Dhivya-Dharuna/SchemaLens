"""Shared inference and migration service for CLI and HTML."""
import argparse,json
from pathlib import Path
from pipeline import analyze
from physical import representation_flags,migrate
from anomaly import report
from normalization import report as audit, verify

def prepare(df, corpus=None, embedding_model=None, *, rules=(), nli_model=None):
    from schemalens_app import detect_lists,date_columns,build_design,build_findings
    dates=date_columns(df); lists=detect_lists(df,dates); scalar=df.drop(columns=[r['column'] for r in lists if r['verdict']=='list']); res=analyze(scalar)
    flags=representation_flags(scalar,res); blocked={(tuple(f['lhs']),f['rhs']) for f in flags}
    layout={**res,'fds':[f for f in res['fds'] if (tuple(f[0]),f[1]) not in blocked],'fd_ratings':{k:v for k,v in res['fd_ratings'].items() if k not in blocked}}
    design=build_design(scalar.drop_duplicates(),layout,lists); dup_n=int(df.duplicated().sum()); physical=migrate(df.drop_duplicates().reset_index(drop=True) if dup_n else df,design)
    if dup_n and physical['status']=='Passed': physical['notes']=[f'{dup_n} exact duplicate rows were removed before migration; the round trip verifies the de-duplicated data, not row multiplicity.']+physical['notes']
    findings=build_findings(df,layout,design,lists,dates,[])
    for f in findings:
        if f['column'] in {x['rhs'] for x in flags}: f.update(why='Observed dependency deferred from entity extraction: measurement suffix evidence. Semantic validity unconfirmed.',evidence=str([x for x in flags if x['rhs']==f['column']]),conf=None)
    anomalies=report(df,[res['primary_key']] if res['primary_key'] else [],[(r['lhs'],r['rhs']) for r in res['statistical_results'] if r['status']=='supported' and r['error']==0])
    audits=[]
    for t in physical['tables']:
        cols=t['columns']; pk=frozenset(t['primary_key']); fds=[(pk,c) for c in cols if c not in pk] if pk else []
        # Include observed scalar FDs only when both sides occur locally.
        fds += [(frozenset(r['lhs']),r['rhs']) for r in res['statistical_results'] if r['status']=='supported' and r.get('full_exact') and r.get('full_coverage')==1 and set(r['lhs'])|{r['rhs']} <= set(cols)]
        audits.append({'table':t['name'],'assumptions':[(sorted(x),y) for x,y in fds],'check':verify(cols,[cols],fds)})
    from semantic import assess
    from rag_values import profiles
    from rag_entail import frame_scope, validate_rules
    from contextlib import closing
    import sqlite3
    from physical import ident
    constraints=[]; distinct_rows=len(scalar.drop_duplicates())
    for k in res['keys']:
        evidence=dict(lhs=list(k),status='observed complete minimal key',observed_unique_complete=True,observed_minimal=True,row_count=distinct_rows,exact_duplicates_removed=dup_n)
        constraints.append(dict(evidence,kind='CK'))
        if k==res['primary_key']: constraints.append(dict(evidence,kind='PK',design_blocked=physical['status']!='Passed'))
    if physical['status']=='Passed':
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(physical['migration'])
            for table in physical['tables']:
                for f in table['foreign_keys']:
                    predicate=' AND '.join(ident(c)+' IS NOT NULL' for c in f['columns'])
                    complete=db.execute('SELECT COUNT(*) FROM '+ident(table['name'])+' WHERE '+predicate).fetchone()[0]
                    constraints.append(dict(kind='FK',lhs=f['columns'],parent_columns=f['references'],child_table=table['name'],parent_table=f['parent'],status='observed migrated FK',completeRows=complete,missingRows=table['row_count']-complete,rowInclusion=1 if complete else None,orphanCount=0,parentObservedUniqueComplete=True,representationCompatible=True))
    scope=frame_scope(df); rules=validate_rules(list(rules))
    # A declaration can nominate a key absent from bounded discovery; validate it,
    # never assume uniqueness or minimality merely because a rule names it.
    from itertools import combinations
    known_keys={(r['kind'],tuple(sorted(r['lhs']))) for r in constraints if r['kind'] in ('PK','CK')}
    unique_rows=scalar.drop_duplicates()
    for rule in rules:
        c=rule['claim']; kind=c['kind']; cols=c['lhs']; key=(kind,tuple(cols))
        if rule['scope']!=scope or kind not in ('PK','CK') or key in known_keys or not set(cols)<=set(scalar.columns): continue
        def is_unique(names):
            v=unique_rows[list(names)]
            return bool(len(v) and not v.isna().any().any() and not v.duplicated().any())
        complete=is_unique(cols)
        # A proper subset is a key iff some immediate subset is a key.
        # The existing key convention does not permit empty keys.
        minimal=complete and not any(is_unique(sub) for sub in combinations(cols,len(cols)-1) if sub)
        constraints.append(dict(kind=kind,lhs=cols,status='explicit nominated key; not a design assignment',observed_unique_complete=complete,observed_minimal=minimal,row_count=distinct_rows,exact_duplicates_removed=dup_n,design_blocked=kind=='PK' and physical['status']!='Passed'))
        known_keys.add(key)
    fd_results=[dict(r,design_blocked=(tuple(r['lhs']),r['rhs']) in blocked or physical['status']!='Passed') for r in res['statistical_results']]
    # Validate explicitly nominated FD claims on full distinct scalar rows, even when the statistical search omitted them.
    seen={(tuple(sorted(r['lhs'])),r['rhs']):r for r in fd_results}
    for rule in rules:
        c=rule['claim']
        if rule['scope']!=scope or c['kind']!='FD' or not set(c['lhs']+[c['rhs']])<=set(scalar.columns): continue
        key=(tuple(c['lhs']),c['rhs']); r=seen.get(key)
        if r is None:
            r=dict(lhs=c['lhs'],rhs=c['rhs'],status='review: explicit declaration outside statistical search',design_blocked=physical['status']!='Passed' or (tuple(c['lhs']),c['rhs']) in blocked)
            fd_results.append(r); seen[key]=r
        sub=scalar.drop_duplicates()[c['lhs']+[c['rhs']]].dropna()
        r['full_exact']=bool(len(sub) and sub.groupby(c['lhs'],observed=True)[c['rhs']].nunique().max()==1) if len(sub) else None
        r['full_coverage']=len(sub)/max(distinct_rows,1)
        r['include_for_review']=True
    semantic = assess(fd_results, corpus, embedding_model, columns=list(df.columns), value_profiles=profiles(df),scope=scope,rules=rules,constraints=constraints,nli_model=nli_model)
    return dict(semantic=semantic,res=res,layout=layout,design=design,lists=lists,findings=findings,physical=physical,representation_flags=flags,anomaly=anomalies,physical_audit=audits)

def public(ctx):
    d=ctx['design']; return dict(semantic=ctx["semantic"],physical=ctx['physical'],representation_flags=ctx['representation_flags'],statistical_evidence=ctx['res']['evidence'],anomaly=ctx['anomaly'],physical_audit=ctx['physical_audit'],conceptual_tables=[{k:t[k] for k in ('name','kind','pk','cols')} for t in d['tables']],conceptual_relationships=d['rels'],notes=['Physical audit assumes proposed keys and local observed exact FDs; not semantic proof or a complete list normalization audit.'])

def run(df, corpus=None, embedding_model=None, **kwargs): return public(prepare(df, corpus, embedding_model, **kwargs))
if __name__=='__main__':
    from schemalens_app import load
    p=argparse.ArgumentParser(); p.add_argument('dataset'); p.add_argument('--output',default='backend_report.json'); p.add_argument('--corpus'); p.add_argument('--embedding-model'); p.add_argument('--nli-model'); p.add_argument('--rules',help='Local dataset-scoped declaration manifest'); a=p.parse_args(); from rag_entail import load_rules; r=run(load(a.dataset),a.corpus,a.embedding_model,rules=load_rules(a.rules) if a.rules else (),nli_model=a.nli_model); out=Path(a.output); out.with_suffix('.sql').write_text(r['physical'].pop('sql'),encoding='utf-8'); out.with_suffix('.migration.sql').write_text(r['physical'].pop('migration'),encoding='utf-8'); out.write_text(json.dumps(r,indent=2,default=str,allow_nan=False),encoding='utf-8'); print(r['physical']['status'])
