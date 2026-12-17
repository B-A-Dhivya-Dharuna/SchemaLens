"""Conservative evidence-role checks, not automated semantic entailment.
Only source text is considered; inferred design_advice cannot establish support.
"""
from urllib.parse import urlparse
from hashlib import sha256
from semantic import tokens, GENERIC
from rag_sources import authentication

RULE_CUES={
 'FD': {'determinant','dependent','determine','determines','equal','redundancy','closure','tuple','attribute'},
 'PK': {'unique','uniqueness','null','identify','identifier','composite'},
 'CK': {'minimal','unique','uniqueness','superkey','subset'},
 'FK': {'reference','referenced','referential','parent','child','match','integrity'},
}

def verify_candidate(hit, level, plan, document):
    from rag_levels import RULE_TERMS
    text=hit['excerpt']; words=set(tokens(text)); kind=plan['constraint_type']
    attrs=set(tokens(plan['attribute_query']))-GENERIC
    overlap=attrs & words
    expected={'pattern':'patterns','rule':'database'}
    def result(role, reason):
        return dict(classification=role,reason=reason,relationship_support='unconfirmed',
                    source_authentication=authentication(document),method='conservative_role_rules_v1')
    if (hit['id']!=document['id'] or text!=document['text'] or hit['source']!=document['source'] or
        hit.get('sha256')!=sha256(text.encode()).hexdigest() or urlparse(hit['source']).scheme!='https' or not urlparse(hit['source']).hostname):
        return result('excluded','Passage identity, text fingerprint or HTTPS source metadata failed.')
    if level in expected and document.get('domain')!=expected[level]:
        return result('excluded','Passage is outside the requested evidence category.')
    concept=any(t in text.lower() for t in RULE_TERMS[kind])
    if level=='domain':
        if not overlap: return result('excluded','No specific attribute term in source text.')
        return result('contextual_evidence','Attribute terminology overlaps; source does not establish the proposed relationship or attribute meaning.')
    if level=='rule':
        if not concept or not (words & RULE_CUES[kind]):
            return result('excluded','No substantive matching constraint rule in source text.')
        return result('design_guidance','General constraint rule; applicable only if its assumptions hold.')
    if level=='pattern':
        if not overlap: return result('excluded','Pattern lacks specific attribute overlap; applicability not established.')
        if not concept and not (kind=='FD' and any(t in text.lower() for t in ('foreign key','one-to-many','many-to-one'))):
            return result('excluded','Pattern does not describe the requested constraint concept.')
        return result('design_guidance','Related design pattern; applicability and vendor assumptions require review.')
    return result('excluded','Unknown evidence category.')
