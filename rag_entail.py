"""Scoped logical entailment, separate from general RAG relevance.
An operator-supplied rule is a declaration, not independent source verification.
No rule, wrong scope or conflicting declarations => no affirmative conclusion.
"""
import json
from hashlib import sha256
from pathlib import Path

KINDS={'FD','PK','CK','FK'}

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def frame_scope(frame):
    # Hash column order, dtypes and the loaded snapshot. No raw values leave this function.
    import pandas as pd
    h=sha256()
    h.update(json.dumps([(str(c),str(frame[c].dtype)) for c in frame],ensure_ascii=False).encode())
    for row in frame.itertuples(index=False,name=None):
        h.update(json.dumps([None if pd.isna(v) else str(v) for v in row],ensure_ascii=False).encode())
        h.update(b'\n')
    return h.hexdigest()

def claim(kind,lhs,rhs=None,*,child_table=None,parent_table=None,parent_columns=None):
    if kind not in KINDS or not isinstance(lhs,(list,tuple)) or not lhs or any(not isinstance(c,str) or not c for c in lhs) or len(set(lhs))!=len(lhs):
        raise ValueError('Invalid constraint kind or columns')
    if kind=='FD':
        if not isinstance(rhs,str) or not rhs or rhs in lhs: raise ValueError('Invalid FD dependent')
        return dict(kind=kind,lhs=sorted(lhs),rhs=rhs)
    if kind=='FK':
        if not all(isinstance(t,str) and t for t in (child_table,parent_table)) or not isinstance(parent_columns,(list,tuple)) or len(parent_columns)!=len(lhs) or any(not isinstance(c,str) or not c for c in parent_columns) or len(set(parent_columns))!=len(parent_columns): raise ValueError('Invalid FK endpoints')
        pairs=sorted(zip(lhs,parent_columns))
        return dict(kind=kind,lhs=[a for a,b in pairs],child_table=child_table,parent_table=parent_table,parent_columns=[b for a,b in pairs])
    return dict(kind=kind,lhs=sorted(lhs))

def load_rules(path):
    raw=json.loads(Path(path).read_text(encoding='utf-8'))
    return validate_rules(raw)

def validate_rules(raw):
    if not isinstance(raw,list): raise ValueError('Rule manifest must be a JSON array')
    out=[]; seen=set()
    for r in raw:
        if not isinstance(r,dict): raise ValueError('Invalid rule')
        for k in ('id','scope','source','statement','verdict'):
            if not isinstance(r.get(k),str) or not r[k].strip(): raise ValueError('Missing rule '+k)
        if r['id'] in seen or r['verdict'] not in ('support','contradict') or len(r['scope'])!=64 or any(c not in '0123456789abcdef' for c in r['scope']): raise ValueError('Invalid rule id, scope or verdict')
        c=r.get('claim')
        if not isinstance(c,dict): raise ValueError('Missing structured claim')
        normalized=claim(c.get('kind'),c.get('lhs'),c.get('rhs'),child_table=c.get('child_table'),parent_table=c.get('parent_table'),parent_columns=c.get('parent_columns'))
        if set(c)!=set(normalized): raise ValueError('Unexpected claim fields')
        seen.add(r['id']); out.append({k:r[k] for k in ('id','scope','source','statement','verdict')}|{'claim':normalized})
    return out

def assess_claim(candidate, hits, documents, *, scope=None, rules=(), diagnostic=False):
    from rag_sources import eligible_for_fusion
    accepted=[]; rejected=[]
    for h in hits:
        d=documents.get(h.get('id'))
        if (diagnostic or not d or not eligible_for_fusion(d) or h.get('excerpt')!=d['text'] or h.get('source')!=d['source'] or h.get('sha256')!=sha256(d['text'].encode()).hexdigest() or h.get('verification',{}).get('classification') not in ('contextual_evidence','design_guidance')):
            rejected.append(h.get('id')); continue
        accepted.append(dict(passage_id=d['id'],source=d['source'],label='context_only',reason='General reference; no verified mapping to this dataset or business rule.'))
    matched=[] if diagnostic or not scope else [r for r in rules if r['scope']==scope and r['claim']==candidate]
    labels={r['verdict'] for r in matched}
    status='conflict' if len(labels)>1 else 'support' if labels=={'support'} else 'contradict' if labels=={'contradict'} else 'insufficient_evidence'
    return dict(method='scoped_structured_rule_entailment_v1',claim=candidate,scope=scope,status=status,assessed=bool(matched),reference_evidence=accepted,excluded_passage_ids=rejected,rule_evidence=[dict(id=r['id'],source=r['source'],statement=r['statement'],verdict=r['verdict'],authority='operator_declared_not_independently_verified') for r in matched],reason='Exact scoped declaration match; declaration authority requires review.' if matched else 'No matching dataset-scoped declaration; general references cannot establish this constraint.')
