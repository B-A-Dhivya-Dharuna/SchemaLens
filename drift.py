"""Descriptive two-snapshot comparison, using baseline constraints only."""
import math
import pandas as pd
from anomaly import fd_measure

def js(p,q):
    keys=set(p)|set(q); result=0.
    for k in keys:
        a,b=p.get(k,0),q.get(k,0); m=(a+b)/2
        if a: result+=.5*a*math.log2(a/m)
        if b: result+=.5*b*math.log2(b/m)
    return result

def compare(base,current,keys=(),fds=()):
    columns=[]; constraints=[]
    for c in base.columns.intersection(current.columns,sort=False):
        a,b=base[c],current[c]; item=dict(column=c,baseline_dtype=str(a.dtype),current_dtype=str(b.dtype),baseline_missing=float(a.isna().mean()) if len(a) else None,current_missing=float(b.isna().mean()) if len(b) else None,baseline_distinct=int(a.nunique()),current_distinct=int(b.nunique()))
        x,y=a.dropna(),b.dropna()
        if len(x) and len(y):
            if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
                import numpy as np
                x=x[np.isfinite(x)]; y=y[np.isfinite(y)]
                if len(x) and len(y):
                    xx=np.sort(x.to_numpy()); yy=np.sort(y.to_numpy()); grid=np.union1d(xx,yy)
                    item['ks_distance']=float(np.max(np.abs(np.searchsorted(xx,grid,side='right')/len(xx)-np.searchsorted(yy,grid,side='right')/len(yy))))
            else: item['js_divergence_bits']=js(x.value_counts(normalize=True).to_dict(),y.value_counts(normalize=True).to_dict())
        columns.append(item)
    for key in keys:
        cols=list(key); item=dict(kind='key',columns=cols)
        for label,df in [('baseline',base),('current',current)]:
            if not set(cols)<=set(df): item[label]=None; continue
            k=df[cols]; missing=k.isna().any(axis=1); item[label]=dict(rows=len(k),missing=int(missing.sum()),collision_rows=int((~missing & k.duplicated(keep=False)).sum()))
        constraints.append(item)
    for lhs,rhs in fds:
        cols=list(lhs)+[rhs]; constraints.append(dict(kind='fd',columns=cols,baseline=fd_measure(base,lhs,rhs) if set(cols)<=set(base) else None,current=fd_measure(current,lhs,rhs) if set(cols)<=set(current) else None))
    return dict(baseline_rows=len(base),current_rows=len(current),added_columns=[c for c in current if c not in base],removed_columns=[c for c in base if c not in current],columns=columns,constraints=constraints,limitations=['Descriptive distances only; no significance or automatic migration claims.','Missing columns make constraint comparison unavailable.','Raw row multiplicity retained; compare snapshots with equivalent sampling and meaning.'])
