"""Adapter for consecutive uploads of the same named dataset; session-local."""
from drift import compare

def advance(old,new):
    if old['name'] != new['name']:
        return
    res=old['ctx']['res']
    keys=[res['primary_key']] if res.get('primary_key') else []
    fds=[(r['lhs'],r['rhs']) for r in res['statistical_results'] if r['status']=='supported' and r['error']==0]
    raw=compare(old['df'],new['df'],keys,fds)
    changes=[]
    def add(kind,item,note): changes.append(dict(kind=kind,item=item,note=note))
    for c in raw['added_columns']: add('added',c,'Column added')
    for c in raw['removed_columns']: add('removed',c,'Column removed')
    if raw['baseline_rows']!=raw['current_rows']: add('changed','Row count',f"{raw['baseline_rows']} → {raw['current_rows']}")
    for c in raw['columns']:
        for field in ('dtype','missing','distinct'):
            a,b=c['baseline_'+field],c['current_'+field]
            if a!=b: add('changed',c['column'],f'{field}: {a} → {b}')
        for field in ('ks_distance','js_divergence_bits'):
            if c.get(field,0)>0: add('changed',c['column'],f'{field}: {c[field]:.6g} (descriptive)')
    for c in raw['constraints']:
        if c['baseline']!=c['current']: add('changed',', '.join(c['columns']),f"{c['kind']}: {c['baseline']} → {c['current']}")
    history=list(old['drift']['history']); version=f'v{len(history)+1}'
    new['drift']=dict(fromVersion=history[-1]['version'],toVersion=version,changes=changes,history=history+[dict(version=version,label=new['name'],detail=f"{len(new['df'])} rows; {len(changes)} descriptive changes")],raw=raw)
