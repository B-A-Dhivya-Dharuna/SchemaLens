"""Passage-specific source review, separate from retrieval relevance.
Local review ledger is trusted project configuration, not a signed attestation.
"""
import json
from pathlib import Path
from hashlib import sha256
from functools import lru_cache

FIELDS=('id','source','publisher','section','domain','text','text_kind','scope','design_advice')
def fingerprint(doc):
    return sha256(json.dumps({k:doc.get(k) for k in FIELDS},sort_keys=True,ensure_ascii=False).encode()).hexdigest()

@lru_cache(maxsize=1)
def reviews():
    try:
        data=json.loads(Path(__file__).with_name('source_reviews.json').read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}

def authentication(doc):
    entry=reviews().get(doc.get('id'))
    if not isinstance(entry,dict) or not entry:
        return {'status':'unreviewed','eligible_for_semantic_fusion':False}
    if entry.get('fingerprint')!=fingerprint(doc) or entry.get('source')!=doc.get('source'):
        return {'status':'stale_review','eligible_for_semantic_fusion':False}
    return dict(entry,eligible_for_semantic_fusion=entry.get('status')=='source_supported' and entry.get('quarantined') is False and entry.get('licensing_status')=='cleared' and bool(entry.get('license_source')) and bool(entry.get('license_name')))

def eligible_for_fusion(document):
    """Fail closed: consult canonical review rather than caller-supplied evidence flags."""
    return authentication(document)['eligible_for_semantic_fusion']
