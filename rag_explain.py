"""Deterministic, extractive explanations. No semantic entailment or LLM claims."""
import math
from hashlib import sha256
from urllib.parse import urlparse


def explain_fd(result, hits):
    relationship = ' + '.join(result['lhs']) + ' → ' + result['rhs']
    observations = []
    for key, label, percentage in [('error','Sample FD agreement',True),('coverage','Sample complete-row coverage',True),('full_coverage','Full-data complete-row coverage',True),('q','Adjusted p-value (q)',False),('repeated','Sample rows in repeated determinant groups',False)]:
        v = result.get(key)
        if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v):
            if percentage and not 0 <= v <= 1: continue
            if key == 'error': v = 1-v
            observations.append({'metric':key,'value':v,'text':f'{label}: {v:.2%}' if percentage else f'{label}: {v:.6g}'})
    if result.get('full_exact') is True:
        observations.append({'metric':'full_exact','value':True,'text':'No conflicting dependent values among complete full-data rows.'})
    elif result.get('full_exact') is False:
        observations.append({'metric':'full_exact','value':False,'text':'Full-data exact dependency check did not pass.'})
    citations=[]; seen=set()
    for h in hits:
        role=h.get('verification',{}).get('classification')
        excerpt=h.get('excerpt',''); source=h.get('source',''); pid=h.get('id')
        if role not in ('contextual_evidence','design_guidance') or not pid or pid in seen or not excerpt or sha256(excerpt.encode()).hexdigest()!=h.get('sha256'): continue
        if urlparse(source).scheme!='https' or not urlparse(source).hostname: continue
        seen.add(pid)
        citations.append(dict(label=f'K{len(citations)+1}',passage_id=pid,source=source,excerpt=excerpt,sha256=h['sha256'],role=role,source_authentication=h.get('verification',{}).get('source_authentication',{'status':'unreviewed','eligible_for_semantic_fusion':False}),publisher=h.get('provenance',{}).get('publisher'),section=h.get('provenance',{}).get('section')))
    claims=[]
    for c in citations:
        claims.append(dict(text=('Retrieved domain context; does not confirm the relationship.' if c['role']=='contextual_evidence' else 'Retrieved general design guidance; applicability is conditional.'),citation_ids=[c['label']]))
    status=result['status']
    recommendation=('Consider this observed dependency in schema design, subject to structural validation and business-rule confirmation.' if status=='supported' and result.get('full_exact') is True and result.get('full_coverage')==1 else 'Review this dependency before relying on it in schema design.')
    return dict(method='deterministic_extractive_v1',relationship=relationship,statistical_status=status,data_observations=observations,knowledge_claims=claims,citations=citations,knowledge_status='context_or_guidance_only' if citations else 'no_role_checked_evidence',recommendation=recommendation,limitations=['Retrieved excerpts are corpus text, not necessarily verbatim original publications.','See per-passage source review status; direct semantic support or contradiction has not been established.','Observed dependencies do not establish intended business rules.'],semantic_decision='abstain',design_changed=False)
