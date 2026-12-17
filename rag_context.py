"""Deterministic, inspectable context and query construction; no row values used."""
import re

# Explicit cues are intentionally conservative; shared terms can produce mixed context.
CUES={
 'healthcare': 'patient diagnosis disease symptom medication drug prescription clinician hospital encounter',
 'education': 'student pupil course enrollment enrolment semester grade faculty curriculum',
 'commerce': 'product order customer invoice shipment cart sku',
 'agriculture': 'crop soil rainfall farm harvest irrigation fertilizer cultivar',
 'media': 'movie film boxoffice youtube director cinema release genre',
 'music': 'artist album track playlist composer recording',
 'corporate': 'employee payroll salary manager department workforce',
 'finance': 'bank account transaction balance loan currency iban',
 'transportation': 'route stop trip vehicle transit fare station',
 'manufacturing': 'bom manufacturing workorder assembly production component batch',
 'research': 'doi orcid publication author citation journal',
 'geography': 'latitude longitude geocode coordinate',
}

def context(columns, lexical):
    from semantic import expand, split_glued, GENERIC, infer_domain
    terms=set(t for c in columns for t in expand(split_glued(c,lexical.df))) - GENERIC
    scores={d:sorted(terms & set(expand(words))) for d,words in CUES.items()}
    ranked=sorted(((d,v) for d,v in scores.items() if v),key=lambda x:(-len(x[1]),x[0]))
    legacy=infer_domain(lexical,columns)
    strong=[d for d,v in ranked if len(v)>=2]
    selected=strong[0] if len(strong)==1 else None
    # A single distinctive cue is a hint, not a confident classification.
    candidates=strong or [d for d,v in ranked]
    return dict(selected=selected,subdomain=selected, candidates=candidates, terms=sorted(terms),
                ranked=[dict(domain=d,score=len(v),matched_cues=v) for d,v in ranked],
                corpus_domain_hint=legacy, status='mixed' if len(strong)>1 else 'identified' if selected else 'uncertain',
                reason='Column-name cues only; domain is a hypothesis, not a verified label.')

def queries(kind,lhs,rhs=None,lexical=None,domain=None):
    from semantic import expand,split_glued
    def label(c):
        return ' '.join(dict.fromkeys(expand(split_glued(c,lexical.df) if lexical else c)))
    left=' '.join(label(c) for c in lhs); right=label(rhs) if rhs else ''
    base=' '.join(x for x in (left,right) if x)
    phrases={'FD':('functional dependency equal values tuples schema constraint redundancy','normalization repeated entity attributes foreign key relationship'),
             'PK':('primary key unique non null identifier','entity identifier primary key'),
             'CK':('candidate key minimal unique identifier','alternate key uniqueness'),
             'FK':('foreign key referenced key referential integrity','entity relationship foreign key')}
    if kind not in phrases: raise ValueError('Unsupported constraint kind')
    rule,pattern=phrases[kind]
    return dict(domain_query=' '.join(x for x in (domain,base) if x), pattern_query=f'{base} {pattern}', rule_query=rule, constraint_type=kind, attribute_query=base)
