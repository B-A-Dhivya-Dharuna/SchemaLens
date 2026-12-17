"""Bounded, local value-shape profiling. Never emits raw cell values."""
import re
from datetime import date
from collections import Counter

CLOCK=re.compile(r'(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?')
NUMBER=re.compile(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)')
CODE=re.compile(r'[A-Za-z]{1,5}[-_]?\d{1,16}')
SHORT=re.compile(r'[A-Za-z]{1,4}')

def shape(s):
    if CLOCK.fullmatch(s): return 'clock_time'
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):
        try: date.fromisoformat(s); return 'iso_date'
        except ValueError: return 'other_text'
    if NUMBER.fullmatch(s): return 'numeric'
    if CODE.fullmatch(s): return 'identifier_like'
    if SHORT.fullmatch(s): return 'short_code_like'
    return 'other_text'

HINTS={'clock_time':'clock time','iso_date':'calendar date','numeric':'numeric value','identifier_like':'identifier format','short_code_like':'categorical code','mixed':'mixed value formats'}

def profile(series, limit=2048):
    # Evenly spaced deterministic sample, including endpoints. No string coercion of missing cells.
    n=len(series); size=min(n,limit)
    positions=[i*(n-1)//max(1,size-1) for i in range(size)]
    values=[str(v).strip() for v in series.iloc[positions].dropna()]
    values=[v for v in values if v]
    counts=Counter(shape(v) for v in values); total=len(values)
    kind='empty' if not total else next(iter(counts)) if len(counts)==1 else 'mixed'
    distinct=len(set(values))
    if kind=='short_code_like' and (distinct==total or total<5): kind='other_text'
    return dict(sampled_rows=size,total_rows=n,nonblank_sample=total,distinct_sample=distinct,shape_counts=dict(sorted(counts.items())),observed_shape=kind,query_hint=HINTS.get(kind,''),meaning_status='unconfirmed',sample_only=size<n)

def profiles(frame):
    return {str(c):profile(frame[c]) for c in frame.columns}

def enrich(plan, lhs, rhs, summaries):
    selected={c:summaries[c] for c in dict.fromkeys([*lhs,rhs]) if c in summaries}
    # Only fixed vocabulary is allowed to reach retrieval; never raw values.
    hints=list(dict.fromkeys(p['query_hint'] for p in selected.values() if p['query_hint']))
    out=dict(plan,value_context=selected,value_query_hints=hints)
    if hints:
        out['domain_query']+=' '+' '.join(hints)
        out['pattern_query']+=' '+' '.join(hints)
    return out
