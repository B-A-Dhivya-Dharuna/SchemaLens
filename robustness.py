"""Bounded, full-data key discovery and non-destructive quality diagnostics."""
from itertools import combinations
import pandas as pd


def search_keys(df, max_size=4, budget=5000):
    keys, tested = [], 0
    if df.empty:
        return keys, tested, False
    cols = [c for c in df if not df[c].isna().any()]
    # Constant columns cannot contribute to a minimal key except on one row.
    if len(df)>1:
        cols = [c for c in cols if df[c].nunique()>1]
    distinct = {c: int(df[c].nunique()) for c in cols}
    from math import prod
    for size in range(1, min(max_size,len(cols))+1):
        for k in combinations(cols,size):
            if tested >= budget:
                return keys,tested,True
            tested += 1
            if any(set(old).issubset(k) for old in keys): continue
            if prod(distinct[c] for c in k)<len(df): continue
            if not df[list(k)].duplicated().any(): keys.append(k)
    return keys,tested,False


def quality_notes(df):
    notes=[]
    for c in df:
        s=df[c].dropna()
        if s.empty or not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)): continue
        s=s[s.map(lambda v:isinstance(v,str))]
        if s.empty: continue
        trimmed=s.str.strip()
        changed=int((s!=trimmed).sum())
        if changed:
            notes.append(f'{c}: {changed} cells have surrounding whitespace; distinct text values {s.nunique()} → {trimmed.nunique()} after trimming. Suggested cleaning only; source unchanged.')
        folded=trimmed.str.casefold()
        if folded.nunique()<trimmed.nunique():
            notes.append(f'{c}: case-insensitive comparison reduces distinct text values from {trimmed.nunique()} to {folded.nunique()}; review whether case is meaningful.')
        blanks=int((trimmed=='').sum())
        if blanks: notes.append(f'{c}: {blanks} blank or whitespace-only text cells; review as possible missing values.')
    return notes
