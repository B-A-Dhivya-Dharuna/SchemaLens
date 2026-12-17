"""Non-destructive diagnostics; row positions are one-based data rows, not file lines."""
import pandas as pd
import numpy as np

def finding(kind, columns, mask, reason, limit=20, **evidence):
    positions=np.flatnonzero(np.asarray(mask,dtype=bool))
    return dict(kind=kind,columns=list(columns),affected_rows=int(len(positions)),sample_rows=(positions[:limit]+1).tolist(),reason=reason,evidence=evidence)

def fd_measure(df,lhs,rhs):
    cols=list(lhs)+[rhs]; valid=df[cols].dropna(); n=len(valid)
    if not n: return dict(complete=0,coverage=0,agreement=None,conflicting_groups=0,repeated_rows=0)
    counts=valid.groupby(cols,sort=False,observed=True).size()
    groups=counts.groupby(level=list(range(len(lhs))),sort=False)
    sizes=groups.sum(); best=groups.max()
    return dict(complete=n,coverage=n/len(df),agreement=float(best.sum()/n),conflicting_groups=int((sizes>best).sum()),repeated_rows=int(sizes[sizes>1].sum()))

def report(df,keys=(),fds=(),limit=20):
    df=df.reset_index(drop=True); out=[]
    def add(kind,cols,mask,reason,**ev):
        if mask.any(): out.append(finding(kind,cols,mask,reason,limit,**ev))
    add('duplicate_record',df.columns,df.duplicated(keep=False),'Rows share all loaded values; duplicates may be legitimate.',extra_duplicates=int(df.duplicated().sum()))
    for c in df:
        s=df[c]; add('missing',[c],s.isna(),'Loaded value is missing.')
        text=s.map(lambda x:x if isinstance(x,str) else None); trim=text.str.strip() if text.notna().any() else text
        add('whitespace',[c],text.notna() & text.ne(trim),'Surrounding whitespace; review before trimming.',raw_categories=int(text.nunique()),trimmed_categories=int(trim.nunique()))
        add('blank_text',[c],trim.eq(''),'Empty or whitespace-only text.')
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            finite=s.replace([np.inf,-np.inf],np.nan).dropna()
            if len(finite)>=8:
                q1,q3=finite.quantile([.25,.75]); iqr=q3-q1
                if iqr>0:
                    lo,hi=q1-1.5*iqr,q3+1.5*iqr
                    add('iqr_outlier',[c],s.notna() & np.isfinite(s) & ((s<lo)|(s>hi)),'Outside 1.5 IQR fences; unusual does not mean incorrect.',lower=float(lo),upper=float(hi),q1=float(q1),q3=float(q3))
    for key in keys:
        cols=list(key); k=df[cols]; missing=k.isna().any(axis=1)
        add('key_missing',cols,missing,'Proposed key has missing components.')
        add('key_collision',cols,~missing & k.duplicated(keep=False),'Repeated key in raw rows; inspect exact duplicates separately.')
    for lhs,rhs in fds:
        cols=list(lhs)+[rhs]; valid=df[cols].dropna(); m=fd_measure(df,lhs,rhs)
        if m['conflicting_groups']:
            bad=valid.groupby(list(lhs),sort=False,observed=True)[rhs].transform('nunique').gt(1)
            add('fd_conflict',cols,bad.reindex(df.index,fill_value=False),'All complete rows in conflicting determinant groups; no assumption about which value is correct.',**m)
    return dict(rows=len(df),findings=out,limitations=['Checks loaded values only; missing FD components excluded.','IQR is descriptive, not a probability; zero IQR and fewer than eight finite values skipped.','No automatic cleaning or semantic error classification.'])
