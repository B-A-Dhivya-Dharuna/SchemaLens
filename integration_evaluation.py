"""Evaluate proposed physical foreign keys against an explicit complete reference."""
import json
import hashlib

def dataset_digest(df):
    return hashlib.sha256(df.to_csv(index=False).encode('utf-8')).hexdigest()

def reference_ids(payload, df):
    if payload.get('dataset_sha256') != dataset_digest(df):
        raise ValueError('Reference does not match active dataset fingerprint')
    if payload.get('complete') is not True or not isinstance(payload.get('source'),str) or not payload['source'].strip():
        raise ValueError('Complete reference and source required')
    entries=payload.get('relationships')
    if not isinstance(entries,list): raise ValueError('relationships must be a list')
    ids=set()
    for entry in entries:
        if not isinstance(entry,list) or len(entry)!=4: raise ValueError('Expected [child table, child columns, parent table, parent columns]')
        a,b,c,d=entry
        if not all(isinstance(x,str) and x.strip() for x in (a,c)) or not all(isinstance(x,list) and x and all(isinstance(y,str) and y.strip() for y in x) and len(set(x))==len(x) for x in (b,d)) or len(b)!=len(d):
            raise ValueError('Invalid relationship signature')
        ids.add(json.dumps(entry,ensure_ascii=False,separators=(',',':')))
    return ids

def evaluate(state):
    base=dict(precision=None,recall=None,f1=None,rows=[],mode='proposed physical foreign keys; confidence threshold and review decisions not applied',dataset_sha256=dataset_digest(state['df']))
    if 'reference' not in state: return dict(base,status='No independent ground truth supplied')
    truth=state['reference']; pred={r['id'] for r in state['rels']}
    tp=len(pred&truth); fp=len(pred-truth); fn=len(truth-pred)
    rows=[]
    for rid in sorted(pred|truth):
        p=rid in pred; g=rid in truth
        rows.append(dict(id=rid,predicted=p,groundTruth=g,result='true positive' if p and g else 'false positive' if p else 'missed'))
    return dict(base,status='Evaluated against user-supplied complete reference',source=state['reference_source'],precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None,f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,tp=tp,fp=fp,fn=fn,rows=rows)
