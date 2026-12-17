"""Local extractive retrieval. Relevance is not entailment or confidence.

Retrieval is context-aware: the dataset's columns are used to infer its domain, generic words
(date, name, id, ...) cannot justify a match on their own, and passages from the inferred domain
are preferred. Every finding still abstains: retrieved text is background, not proof."""
import json,re,math,hashlib
from pathlib import Path
from collections import Counter,defaultdict

# Words that appear in almost every schema. A passage may not be retrieved on these alone.
GENERIC=frozenset('id no number num name date time type code value status count amount key ref flag info data item list group level class category year month day total description detail record field index row'.split())

# Common column-name abbreviations expanded before searching.
ABBREV={'sino':('serial','number'),'slno':('serial','number'),'sno':('serial','number'),'srno':('serial','number'),'dt':('date',),'qty':('quantity',),'amt':('amount',),
 'desc':('description',),'addr':('address',),'dob':('date','birth'),'tel':('telephone',),'ph':('phone',),'dept':('department',),'emp':('employee',),'cust':('customer',),
 'prod':('product',),'cat':('category',),'pct':('percent',),'avg':('average',),'yr':('year',),'mth':('month',),'org':('organization',),'mgr':('manager',),'acct':('account',),
 'inv':('invoice',),'ord':('order',),'dir':('director',),'rev':('revenue',),'gross':('gross','revenue')}

def stem(t):
    if len(t)>4 and t.endswith('ies'): return t[:-3]+'y'
    if len(t)>3 and t.endswith('s') and not t.endswith(('ss','us','is')): return t[:-1]
    return t

def _words(s):
    return re.findall(r'[a-z0-9]+',re.sub(r'([a-z])([A-Z])',r'\1 \2',str(s)).lower())

def tokens(s):
    return [stem(t) for t in _words(s)]

def expand(s):
    out=[]
    for t in _words(s):
        out.append(stem(t)); out+=[stem(x) for x in ABBREV.get(t,())]
    return out

# Identifiers written without a separator (patientid, doctorname) are split when the stem is a known corpus word.
SUFFIXES=('number','name','code','id','no')

def split_glued(column,vocabulary):
    out=[]
    for w in _words(column):
        part=next(((w[:-len(x)],x) for x in SUFFIXES if w.endswith(x) and len(w)-len(x)>=4 and stem(w) not in vocabulary and stem(w[:-len(x)]) in vocabulary),None)
        out+=part if part else [w]
    return ' '.join(out)

def load_corpus(path):
    return validate_corpus(json.loads(Path(path).read_text(encoding='utf-8')))

def validate_corpus(docs):
    if not isinstance(docs,list): raise ValueError('Corpus must be a list')
    seen=set()
    for d in docs:
        if not isinstance(d,dict) or any(not isinstance(d.get(k),str) or not d[k].strip() for k in ('id','source','text')) or d['id'] in seen: raise ValueError('Invalid or duplicate document')
        seen.add(d['id'])
    return docs

class Retriever:
    def __init__(self,docs):
        self.docs=docs; self.words=[Counter(tokens(d['text'])) for d in docs]; self.df=Counter(t for w in self.words for t in w); self.avg=sum(map(lambda w:sum(w.values()),self.words))/max(1,len(docs))
    def search(self,query,k=3):
        q=set(tokens(query)); hits=[]
        for d,w in zip(self.docs,self.words):
            matched=q & w.keys()
            if not matched: continue
            score=sum(math.log(1+(len(self.docs)-self.df[t]+.5)/(self.df[t]+.5))*w[t]*2.2/(w[t]+1.2*(.25+.75*sum(w.values())/max(self.avg,1))) for t in matched)
            hits.append(dict(id=d['id'],source=d['source'],excerpt=d['text'],sha256=hashlib.sha256(d['text'].encode()).hexdigest(),matched_terms=sorted(matched),retrieval_score=score, provenance={k:d[k] for k in ('publisher','section','domain','text_kind','scope','reviewed_on','design_advice') if k in d}))
        return sorted(hits,key=lambda h:(-h['retrieval_score'],h['id']))[:k]

# Schema-theory domains describe database design in general, not a dataset's subject matter, so they
# stay retrievable but never take part in domain inference.
NEUTRAL_DOMAINS=frozenset({'database','patterns'})

# Sibling domains pool their evidence, so that they do not split the vote against each other.
FAMILIES={'diseases':'healthcare','pharmaceutical':'healthcare','banking':'finance','retail':'commerce'}
# Contact and demographic attributes occur in any table about people. They only count for inference
# when the columns offer nothing more distinctive.
WEAK=frozenset('first last middle full email phone telephone address city state country zip postal gender sex age birth'.split())

def family(domain):
    return FAMILIES.get(domain,domain)

def infer_domain(lexical,columns,min_score=3.0,margin=1.25):
    """Which corpus domain do the dataset's column names point to? Uses only specific (non-generic) terms."""
    terms=list(dict.fromkeys(t for c in columns for t in expand(split_glued(c,lexical.df)) if t not in GENERIC))
    terms=[t for t in terms if t not in WEAK] or terms
    if not terms: return dict(selected=None,subdomain=None,ranked=[],terms=[],reason='No specific column terms to infer a domain from.')
    per=defaultdict(list); members=defaultdict(lambda: defaultdict(list))
    for h in lexical.search(' '.join(terms),k=len(lexical.docs)):
        if set(h['matched_terms'])-GENERIC and h['provenance'].get('domain') not in NEUTRAL_DOMAINS: d=h['provenance'].get('domain','unknown'); per[family(d)].append(h['retrieval_score']); members[family(d)][d].append(h['retrieval_score'])
    ranked=sorted(((d,round(sum(sorted(v,reverse=True)[:3]),2)) for d,v in per.items()),key=lambda x:(-x[1],x[0]))[:5]
    sel=None
    if ranked and ranked[0][1]>=min_score and (len(ranked)==1 or ranked[0][1]>=margin*ranked[1][1]): sel=ranked[0][0]
    # The broad category is chosen above; the subdomain is its strongest member.
    top={d:round(sum(sorted(v,reverse=True)[:3]),2) for d,v in members.get(sel,{}).items()}
    subdomain=min(top,key=lambda d:(-top[d],d)) if top else None
    reason=f'Column terms point most strongly to the {sel} domain.' if sel else ('No domain stood out clearly, so passages from all domains are considered.' if ranked else 'No corpus passage shares a specific term with the column names.')
    return dict(selected=sel,subdomain=subdomain,ranked=[dict(domain=d,score=s) for d,s in ranked],terms=terms,reason=reason)

def _rank(hits,selected,k,subdomain=None):
    out=[]
    for h in hits:
        matched=set(h.get('matched_terms',[])); spec=matched-GENERIC; dom=h['provenance'].get('domain')
        dense=h.get('cosine_similarity',0)>=.45
        if not spec and not dense: continue
        agrees=selected is not None and family(dom)==selected
        out.append(dict(h,specific_terms=sorted(spec),domain_agrees=agrees,relevance='high' if len(spec)>=2 or (spec and agrees) else 'medium',adjusted_score=h['retrieval_score']*((1.6 if dom==subdomain else 1.5) if agrees else 1.)))
    if selected and any(h['domain_agrees'] for h in out): out=[h for h in out if h['domain_agrees'] or h['relevance']=='high']
    return sorted(out,key=lambda h:(-h['adjusted_score'],h['id']))[:k]

def assess(results,corpus=None,embedding_model=None,columns=None,value_profiles=None,*,trusted_only=True,scope=None,rules=(),constraints=(),nli_model=None):
    path=Path(corpus) if corpus else Path(__file__).with_name('knowledge.json')
    raw=path.read_bytes(); archive=validate_corpus(json.loads(raw.decode("utf-8")))
    from rag_sources import eligible_for_fusion
    docs=[d for d in archive if eligible_for_fusion(d)] if trusted_only else archive
    lexical=Retriever(docs); retriever=lexical; findings=[]
    method='BM25 extractive retrieval'; fallback=None
    if embedding_model:
        try:
            from hybrid import HybridRetriever,local_encoder
            retriever=HybridRetriever(lexical,local_encoder(embedding_model),embedding_model)
            method='BM25 + cosine dense retrieval + RRF'
        except Exception as exc:
            fallback=f'{type(exc).__name__}: {exc}'
    from rag_context import context, queries
    domain=context(columns,lexical) if columns else dict(selected=None,subdomain=None,ranked=[],terms=[],reason='Dataset columns were not provided, so no domain was inferred.')
    method+=' with three-level scoped retrieval'
    from rag_entail import claim, assess_claim, validate_rules
    from rag_fusion import fuse
    rules=validate_rules(list(rules)); documents={d['id']:d for d in archive}
    nli=None; nli_error=None
    if nli_model and trusted_only:
        try:
            from rag_nli import local_nli
            nli=local_nli(nli_model)
        except Exception as exc: nli_error=f'{type(exc).__name__}: {exc}'
    for r in [*results,*constraints]:
        kind=r.get('kind','FD')
        rhs=r.get('rhs') or ''
        target=r.get('parent_columns',[]) if kind=='FK' else []
        candidate=claim(kind,r['lhs'],rhs,child_table=r.get('child_table'),parent_table=r.get('parent_table'),parent_columns=target)
        if kind=='FD' and r['status']!='supported' and not r['status'].startswith('review:') and not r.get('include_for_review') and not any(x['scope']==scope and x['claim']==candidate for x in rules): continue
        query_rhs=' '.join(target) if kind=='FK' else rhs
        query=' '.join(dict.fromkeys(t for c in [*r['lhs'],query_rhs] for t in expand(split_glued(c,lexical.df))))
        query_plan=queries(kind,r['lhs'],query_rhs,lexical,domain.get('selected'))
        from rag_values import enrich
        query_plan=enrich(query_plan,r['lhs'],rhs,value_profiles or {})
        from rag_levels import retrieve_levels
        try:
            levels=retrieve_levels(lexical,retriever,query_plan,domain)
        except Exception as exc:
            if retriever is lexical: raise
            fallback=f'Query-time dense failure: {type(exc).__name__}: {exc}'
            retriever=lexical
            method='BM25 extractive retrieval (hybrid fallback) with scoped retrieval'
            levels=retrieve_levels(lexical,retriever,query_plan,domain)
        hits=[h for level in levels for h in level['retrieved']]
        from rag_explain import explain_fd
        explanation=explain_fd(r,hits) if kind=='FD' else dict(method='constraint_observations_v1',data_observations=[{'metric':k,'value':v} for k,v in r.items() if k not in ('kind','lhs','rhs','status','child_table','parent_table','parent_columns')],knowledge_status='context_or_guidance_only' if hits else 'no_role_checked_evidence',semantic_decision='abstain',design_changed=False)
        entailment=assess_claim(candidate,hits,documents,scope=scope,rules=rules,diagnostic=not trusted_only)
        if nli:
            try:
                from rag_nli import diagnose
                entailment['nli_diagnostics']=diagnose(nli,candidate,hits,{e['passage_id'] for e in entailment['reference_evidence']})
            except Exception as exc:
                nli_error=f'{type(exc).__name__}: {exc}'; nli=None
        fusion=fuse(kind,r,entailment,design_blocked=r.get('design_blocked',False))
        explanation['semantic_decision']=fusion['decision']
        explanation['recommendation']={'reject':'Do not recommend this constraint under the current evidence policy; inspect the structural or declaration conflict.','review':'Resolve conflicting declarations before recommending the constraint.','recommend_review':'Convergent observed and declared evidence; confirm authority and review before enforcement.','abstain':'Insufficient dataset-specific evidence; retain as a provisional observation only.'}[fusion['decision']]
        if kind=='FD': explanation['limitations']=['General reference passages are context, not dataset-specific proof.','Operator declarations are not independently verified.','Evidence grades are not calibrated probabilities; design is unchanged.']
        explanation['entailment']=entailment
        explanation['fusion']=fusion
        if query_plan['value_context']:
            explanation['value_context_note']='Observed value formats are descriptive, not verified business meanings. No raw cell values were sent to retrieval.'
        findings.append(dict(kind=kind,claim=candidate,lhs=list(r['lhs']),rhs=query_rhs,statistical_status=r['status'],query=' '.join([*r['lhs'],query_rhs]),expanded_query=query,query_plan=query_plan,retrieval_levels=levels,retrieved=hits,explanation=explanation,entailment=entailment,fusion=fusion,semantic_status=entailment['status'],decision=fusion['decision'],reason=entailment['reason']))
    return dict(method=method,embedding_model_requested=embedding_model,fallback_reason=fallback,corpus_size=len(archive),active_corpus_size=len(docs),excluded_from_trusted_count=sum(not eligible_for_fusion(d) for d in archive),retrieval_policy='authenticated_only' if trusted_only else 'archive_diagnostic_only',active_corpus_sha256=hashlib.sha256(json.dumps(docs,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),corpus_sha256=hashlib.sha256(raw).hexdigest(),domain_inference=domain,value_profiles=value_profiles or {},findings=findings,design_changed=False,evidence_verification='conservative_role_rules_v1',entailment_assessed=any(f['entailment']['assessed'] for f in findings),entailment_method='scoped_structured_rule_entailment_v1',fusion_method='gated_ordinal_fusion_v1',dataset_scope=scope,nli_model_requested=nli_model,nli_error=nli_error,nli_diagnostics_completed=sum(len(f['entailment'].get('nli_diagnostics',[])) for f in findings))
