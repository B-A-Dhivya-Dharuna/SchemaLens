"""Strict, offline corpus audit. Provenance metadata is not source authentication."""
import hashlib,json,re
from pathlib import Path
from urllib.parse import urlsplit
from datetime import date
from collections import Counter
from semantic import Retriever,validate_corpus

DEFAULT=Path(__file__).with_name('knowledge.json')

def _snapshot(path=DEFAULT):
    path=Path(path)
    raw=path.read_bytes()
    docs=validate_corpus(json.loads(raw.decode("utf-8")))
    seen=set()
    for d in docs:
        for key in ('publisher','section','domain','text_kind','scope','reviewed_on'):
            if not isinstance(d.get(key),str) or not d[key].strip(): raise ValueError(f'{d["id"]}: missing {key}')
        u=urlsplit(d['source'])
        if u.scheme!='https' or not u.hostname or u.username or u.password: raise ValueError('Invalid source URL')
        if d['scope'] not in ('general_reference','PostgreSQL 18 specific') or d['text_kind'] not in ('source_paraphrase','original_worked_example'): raise ValueError('Only general reference paraphrases and explicitly authored worked examples permitted in default corpus')
        date.fromisoformat(d['reviewed_on'])
        if 'design_advice' in d and (not isinstance(d['design_advice'],str) or not d['design_advice'].strip()): raise ValueError(f'{d["id"]}: empty design_advice')
        normalized=' '.join(d['text'].casefold().split())
        if normalized in seen: raise ValueError('Duplicate passage')
        seen.add(normalized)
    return docs, {'sha256':hashlib.sha256(raw).hexdigest(),'passages':len(docs),'domains':dict(sorted(Counter(d['domain'] for d in docs).items())), 'publishers':dict(sorted(Counter(d['publisher'] for d in docs).items())), 'source_authentication':'not_performed','leakage_audit':'manual_review_required'}

def audit(path=DEFAULT):
    return _snapshot(path)[1]

def retrieve(query,domain=None,k=5,path=DEFAULT,*,trusted_only=True):
    if not isinstance(query,str) or not query.strip() or len(query)>2000: raise ValueError('Invalid query')
    if type(k) is not int or not 1<=k<=20: raise ValueError('Invalid k')
    docs,manifest=_snapshot(path)
    from rag_sources import eligible_for_fusion
    if trusted_only: docs=[d for d in docs if eligible_for_fusion(d)]
    if domain is not None:
        if domain not in manifest['domains']: raise ValueError('Unknown domain')
        docs=[d for d in docs if d['domain']==domain]
    return {'corpus':manifest,'query':query,'domain':domain,'hits':Retriever(docs).search(query,k),'retrieval_policy':'authenticated_only' if trusted_only else 'archive_diagnostic_only','semantic_status':'unassessed','decision':'abstain'}

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('--query'); p.add_argument('--domain'); p.add_argument('--corpus',default=str(DEFAULT)); p.add_argument('--k',type=int,default=5); a=p.parse_args()
    print(json.dumps(retrieve(a.query,a.domain,a.k,a.corpus) if a.query else audit(a.corpus),indent=2))
