"""Scoped retrieval, not entailment. Each tier has a separate evidence role."""
from semantic import GENERIC, family, tokens

RULE_TERMS={'FD':('functional dependency','functional dependencies'), 'PK':('primary key',), 'CK':('candidate key','alternate key'), 'FK':('foreign key','referential integrity')}

def retrieve_levels(lexical, retriever, plan, context, k=2):
    from rag_verify import verify_candidate
    documents={d["id"]:d for d in lexical.docs}
    domains={family(d) for d in ([context['selected']] if context.get('selected') else context.get('candidates',[]))}
    attrs=set(tokens(plan['attribute_query']))-GENERIC
    scopes={'domain':{d['id'] for d in lexical.docs if family(d.get('domain')) in domains and d.get('domain') not in ('database','patterns')},
            'pattern':{d['id'] for d in lexical.docs if d.get('domain')=='patterns'},
            'rule':{d['id'] for d in lexical.docs if d.get('domain')=='database'}}
    results=[]
    for level,ids in scopes.items():
        query=plan[level+'_query']; accepted=[]; excluded=[]; assessed=0
        if ids and (level!='domain' or attrs):
            if retriever is lexical:
                hits=[h for h in lexical.search(query,k=len(lexical.docs)) if h['id'] in ids]
            else:
                hits=retriever.search(query,k=len(ids),allowed_ids=ids)
            for h in hits:
                words=set(tokens(h['excerpt'])); text=h['excerpt'].lower()
                # Domain matches require actual attribute overlap, not just the domain label.
                # Pattern and rule passages must mention the relevant constraint concept.
                concepts=RULE_TERMS[plan['constraint_type']]
                concept=any(t in text for t in concepts)
                if level=='domain' and not (attrs & words): continue
                if level=='pattern' and not (concept or (plan['constraint_type']=='FD' and any(t in text for t in ('foreign key','one-to-many','many-to-one')) and attrs & words)): continue
                if level=='rule' and not concept: continue
                assessment=verify_candidate(h,level,plan,documents[h['id']]); assessed+=1
                if assessment['classification']=='excluded':
                    excluded.append(dict(id=h['id'],reason=assessment['reason'])); continue
                accepted.append(dict(h,verification=assessment,evidence_level=level,evidence_role={'domain':'domain_context','pattern':'design_guidance','rule':'general_rule'}[level],retrieval_channels=h.get('retrieval_channels',['bm25']),specific_terms=sorted(attrs & words),relevance='contextual' if level=='domain' else 'guidance',domain_agrees=level=='domain',adjusted_score=h['retrieval_score']))
                if len(accepted)>=k: break
        results.append(dict(level=level,query=query,eligible_count=len(ids),retrieved=accepted,status='role_checked' if accepted else 'no_match',assessed_count=assessed,excluded=excluded))
    return results
