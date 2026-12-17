"""Bounded lexical inclusion discovery; no semantic or domain assertions."""
from collections import Counter
from itertools import combinations, permutations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from integration_workspace import workspace, lock, check
import re

router = APIRouter(prefix='/api/workspace', tags=['Cross-table discovery'])
class Request(BaseModel):
    workspace: str
    revision: int
    max_width: int = Field(default=2, ge=1, le=3)
    max_tests: int = Field(default=500, ge=1, le=2000)
    min_inclusion: float = Field(default=0.8, ge=0, le=1)


def kind(values):
    if not values: return 'unknown'
    if all(re.fullmatch(r'-?(0|[1-9][0-9]*)', v) for v in values): return 'canonical_integer'
    return 'lexical_text'


def discover(tables, max_width=2, max_tests=500, min_inclusion=.8, cell_budget=5_000_000, *, rules=None, semantic_limit=100):
    # Bound both projection work and candidate count; no sampling or silent coercion.
    cache={}; keys={}; tests=0; cells=0; results=[]; stop=None
    def project(t, cols):
        nonlocal cells
        k=(t['id'],cols)
        if k not in cache:
            cost=len(t['rows'])*len(cols)
            if cells+cost>cell_budget: raise OverflowError('projection cell budget')
            cells+=cost
            counts=Counter(); missing=0
            for row in t['rows']:
                v=tuple(row[i] for i in cols)
                if '' in v: missing+=1
                else: counts[v]+=1
            cache[k]=(counts,missing)
        return cache[k]
    try:
        for t in tables:
            ks=[]; keys[t['id']]=ks
            for width in range(1,min(max_width,len(t['columns']))+1):
                for cols in combinations(range(len(t['columns'])),width):
                    if any(set(k).issubset(cols) for k in ks): continue
                    counts,missing=project(t,cols)
                    if not missing and len(counts)==len(t['rows']): ks.append(cols)
        for parent in tables:
            for pk in keys[parent['id']]:
                pc,_=project(parent,pk)
                for child in tables:
                    if child['id']==parent['id']: continue
                    for cc in permutations(range(len(child['columns'])),len(pk)):
                        if tests>=max_tests: raise OverflowError('candidate test budget')
                        tests+=1
                        cv,missing=project(child,cc)
                        if not cv: continue
                        matched=sum(n for v,n in cv.items() if v in pc)
                        distinct=sum(v in pc for v in cv)
                        total=sum(cv.values()); ratio=matched/total
                        if ratio<min_inclusion: continue
                        cn=[child['columns'][i] for i in cc]; pn=[parent['columns'][i] for i in pk]
                        types=[{'child':kind({v[i] for v in cv}),'parent':kind({v[i] for v in pc})} for i in range(len(pk))]
                        results.append(dict(childTable=child['name'],childId=child['id'],childColumns=cn,parentTable=parent['name'],parentId=parent['id'],parentColumns=pn,decision='pending',rowInclusion=ratio,distinctInclusion=distinct/len(cv),completeRows=total,missingRows=missing,orphanCount=total-matched,orphanSamples=[list(v) for v in cv if v not in pc][:10],parentObservedUniqueComplete=True,representation=types,representationCompatible=all(x['child']==x['parent'] for x in types),nameMatch=all(a.casefold()==b.casefold() for a,b in zip(cn,pn)),semanticScore=None,fusedScore=None,cardinality='one-to-one observed' if len(cv)==total else 'many-to-one observed',enforcementEligible=ratio==1 and not missing and all(x['child']==x['parent'] for x in types)))
    except OverflowError as e: stop=str(e)
    groups=Counter((r['childId'],tuple(sorted(r['childColumns']))) for r in results)
    for r in results: r['ambiguousAlternatives']=groups[(r['childId'],tuple(sorted(r['childColumns']))) ]-1
    results.sort(key=lambda r:(-r['rowInclusion'],-r['distinctInclusion'],not r['nameMatch'],r['childTable'],r['parentTable'],r['childColumns'],r['parentColumns']))
    from rag_entail import digest, load_rules
    import os
    if rules is None: rules=load_rules(os.environ['SCHEMALENS_RULES']) if os.getenv('SCHEMALENS_RULES') else ()
    from semantic import assess
    # Scope is independent of random workspace IDs and changes when source content changes.
    scope=digest(sorted((t['name'],t.get('sha256') or digest([t['columns'],t['rows']])) for t in tables))
    selected=results[:semantic_limit]
    requests=[dict(kind='FK',lhs=r['childColumns'],parent_columns=r['parentColumns'],child_table=r['childTable'],parent_table=r['parentTable'],status='observed inclusion candidate',completeRows=r['completeRows'],missingRows=r['missingRows'],rowInclusion=r['rowInclusion'],orphanCount=r['orphanCount'],parentObservedUniqueComplete=r['parentObservedUniqueComplete'],representationCompatible=r['representationCompatible'],design_blocked=bool(r['missingRows'])) for r in selected]
    semantic=assess([],columns=list(dict.fromkeys(c for t in tables for c in t['columns'])),constraints=requests,scope=scope,rules=rules,nli_model=os.getenv('SCHEMALENS_NLI_MODEL'),embedding_model=os.getenv('SCHEMALENS_EMBEDDING_MODEL')) if selected else {'findings':[]}
    for r,f in zip(selected,semantic['findings']):
        r['semanticAssessment']=f; r['evidenceGrade']=f['fusion']['evidence_grade']
    for r in results[len(selected):]: r['evidenceGrade']='not_assessed_budget'
    return dict(semanticScope=scope,semanticAssessed=len(selected),semanticOmitted=len(results)-len(selected),candidates=results,tests=tests,projectionCells=cells,completeWithinConfiguredScope=stop is None,stopReason=stop,maxWidth=max_width,minRowInclusion=min_inclusion,keyPolicy='Minimal observed complete unique keys only; lexical equality; empty field means missing; no self references',note='Pending candidates, not domain constraints. Ambiguity counts only returned candidates. Representation labels are descriptive, not SQL types.')

@router.post('/discover-foreign-keys')
def endpoint(payload:Request):
    with lock:
        check(payload.workspace,payload.revision)
        tables=list(workspace['tables'].values())
    if len(tables)<2: raise HTTPException(422,'Stage at least two tables')
    result=discover(tables,payload.max_width,payload.max_tests,payload.min_inclusion)
    with lock: check(payload.workspace,payload.revision)
    return result | {'workspace':payload.workspace,'revision':payload.revision}
