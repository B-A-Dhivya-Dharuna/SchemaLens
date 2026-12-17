"""Non-probabilistic evidence fusion. Never writes constraints or changes a design."""
def structural(kind, result):
    if kind=='FD':
        if result.get('full_exact') is False: return 'fail'
        if result.get('full_exact') is True and result.get('full_coverage')==1 and result.get('status')=='supported': return 'pass'
        return 'unknown'
    if kind in ('PK','CK'):
        if result.get('observed_unique_complete') is False or result.get('observed_minimal') is False: return 'fail'
        if result.get('observed_unique_complete') is True and result.get('observed_minimal') is True and result.get('row_count',0)>0: return 'pass'
        return 'unknown'
    if kind=='FK':
        if result.get('orphanCount',0)>0 or result.get('parentObservedUniqueComplete') is False or result.get('representationCompatible') is False: return 'fail'
        if result.get('completeRows',0)>0 and result.get('rowInclusion')==1 and result.get('orphanCount')==0 and result.get('parentObservedUniqueComplete') is True and result.get('representationCompatible') is True: return 'pass'
        return 'unknown'
    raise ValueError('Unknown constraint type')

def fuse(kind, result, entailment, *, design_blocked=False):
    s=structural(kind,result); e=entailment['status']
    if s=='fail' or design_blocked: decision='reject'; grade='blocked'
    elif e=='conflict': decision='review'; grade='conflicting_declarations'
    elif e=='contradict': decision='reject'; grade='declared_contradiction'
    elif s=='pass' and e=='support': decision='recommend_review'; grade='convergent_declared_evidence'
    elif s=='pass': decision='abstain'; grade='observed_only'
    else: decision='abstain'; grade='insufficient_evidence'
    return dict(method='gated_ordinal_fusion_v1',structural_status=s,semantic_status=e,evidence_grade=grade,decision=decision,score=None,score_interpretation='Ordinal evidence grade, not a calibrated probability.',design_blocked=bool(design_blocked),auto_enforce=False,requires_human_review=True)
