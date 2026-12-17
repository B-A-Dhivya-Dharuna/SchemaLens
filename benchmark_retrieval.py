"""Known-target retrieval and optional local pretrained model diagnostics.
Target IDs are hand selected from the existing trusted corpus. Labels are incomplete,
so a non-target hit is not necessarily irrelevant. No external models downloaded.
"""
import argparse,json,math
from pathlib import Path
from collections import Counter
from semantic import Retriever,tokens
from rag_sources import eligible_for_fusion
ROOT=Path(__file__).resolve().parent
TARGETS=[
 ('single or compound nonmissing row identifier',['pg-pk','pg19-pk-unique-notnull']),
 ('unique combination rather than uniqueness of individual attributes',['pg-unique']),
 ('reference an existing unique parent row',['pg-fk','pg19-fk-referential-integrity','pg19-fk-target-unique']),
 ('link table connecting two entities many to many',['pg-junction','pg19-fk-many-to-many']),
 ('sqlite optional reference with one missing component',['sqlite-null']),
 ('postgres check expression unknown permits row',['pg19-check-null']),
 ('reference spanning multiple columns compatible types',['pg19-fk-composite']),
 ('index referencing child columns to speed parent deletion',['pg19-fk-child-index']),
 ('a patient can have several identifiers and names',['fhir-patient-identifiers']),
 ('measurement linked to clinical encounter',['inc3-obs-encounter']),
 ('drug lot number expiry date',['b18-pharma-05']),
 ('automatically assigned surrogate identifier sequence',['pg-def-03']),
 ('recursive assembly component quantity bill of materials',['b12-pattern-01']),
 ('self referencing foreign key hierarchy root missing parent',['pg19-fk-self-reference']),
 ('all components null versus mixed composite reference',['pg-match-full']),
 ('medication order dispensing administration separate events',['inc3-med-workflow']),
]
# Three-way labels concern general reference entailment, never a dataset-specific rule.
NLI=[('pg-pk','A primary key can contain multiple columns.','entailment'),('pg-pk','A primary key permits null values.','contradiction'),('pg-pk','StudentName is the primary key of the university table.','neutral'),('pg-unique','Individual columns of a composite unique constraint must each be unique.','contradiction'),('pg-unique','A combination of columns can be constrained to be unique.','entailment'),('pg-fk','The Orders table references Customers through CustomerID.','neutral'),('sqlite-null','A SQLite foreign key can be satisfied when a child key component is null.','entailment'),('sqlite-null','SQLite always rejects a child key with a null component.','contradiction'),('sqlite-null','The supplied dataset has exactly ten orphan rows.','neutral'),('fhir-patient-identifiers','A Patient resource can contain multiple names.','entailment'),('fhir-patient-identifiers','A Patient resource can contain at most one identifier.','contradiction'),('fhir-patient-identifiers','PatientID determines Diagnosis in this CSV.','neutral'),('b18-pharma-05','A medication batch may have an expiration date.','entailment'),('b18-pharma-05','Every medication batch must have an expiration date.','contradiction'),('b18-pharma-05','This spreadsheet has a unique LotNumber.','neutral')]

def summarize(rows,k):
    ranks=[r['first_target_rank'] for r in rows];return dict(queries=len(rows),k=k,hit_at_k=sum(r is not None for r in ranks)/len(ranks),mrr_at_k=sum(1/r for r in ranks if r)/len(ranks),cases=rows)
def run(output,embedding_model=None,nli_model=None,k=5):
    all_docs=json.loads((ROOT/'knowledge.json').read_text());docs=[d for d in all_docs if eligible_for_fusion(d)]; ids={d['id'] for d in docs}; byid={d['id']:d for d in docs}; assert all(set(t)<=ids for q,t in TARGETS)
    lexical=Retriever(docs); methods={'token_overlap':lambda q:[d['id'] for d in sorted(docs,key=lambda d:(-len(set(tokens(q))&set(tokens(d['text']))),d['id'])) if set(tokens(q))&set(tokens(d['text']))], 'bm25':lambda q:[h['id'] for h in lexical.search(q,k=k)]}; errors={}
    if embedding_model:
        try:
            from hybrid import HybridRetriever,local_encoder
            hybrid=HybridRetriever(lexical,local_encoder(embedding_model),embedding_model)
            methods['hybrid_rrf']=lambda q:[h['id'] for h in hybrid.search(q,k=k)]
        except Exception as e:errors['hybrid_rrf']=f'{type(e).__name__}: {e}'
    else:errors['hybrid_rrf']='Not run: provide --embedding-model with a local compatible model.'
    metrics={}
    for name,search in methods.items():
        try:
            rows=[]
            for q,t in TARGETS:
                hits=search(q)[:k];rank=next((i+1 for i,x in enumerate(hits) if x in t),None);rows.append(dict(query=q,target_ids=t,ranked_ids=hits,first_target_rank=rank))
            metrics[name]=summarize(rows,k)
        except Exception as e:errors[name]=f'{type(e).__name__}: {e}'
    nli=None
    if nli_model:
        try:
            from rag_nli import local_nli
            classifier=local_nli(nli_model);rows=[]
            for id,h,y in NLI:
                scores=classifier(byid[id]['text'],h); assert set(scores)=={'entailment','neutral','contradiction'} and all(math.isfinite(x) and 0<=x<=1 for x in scores.values()) and abs(sum(scores.values())-1)<1e-4
                rows.append(dict(passage=id,hypothesis=h,expected=y,predicted=max(scores,key=scores.get),scores=scores))
            nli=dict(n=len(rows),accuracy=sum(r['expected']==r['predicted'] for r in rows)/len(rows),confusion={a:{b:sum(r['expected']==a and r['predicted']==b for r in rows) for b in ('entailment','neutral','contradiction')} for a in ('entailment','neutral','contradiction')},cases=rows)
        except Exception as e:errors['nli']=f'{type(e).__name__}: {e}'
    else:errors['nli']='Not run: provide --nli-model with a local compatible model.'
    result=dict(trusted_corpus_size=len(docs),metrics=metrics,embedding_model_requested=embedding_model,nli_model_requested=nli_model,nli=nli,not_run_or_failed=errors,limitations=['Known-target diagnostic, not exhaustive relevance labels; hit@k and MRR@k only.','Queries and labels manually authored from trusted passages by the implementation author; no independent judges.','Raw retrieval component diagnostic, not three-level end-to-end retrieval.','NLI examples test general sentence-level inference only; no scores enter schema fusion.'])
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(result,indent=2,allow_nan=False));return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=ROOT/'benchmark'/'retrieval.json');p.add_argument('--embedding-model');p.add_argument('--nli-model');p.add_argument('--k',type=int,default=5);a=p.parse_args();assert a.k>0; r=run(a.output,a.embedding_model,a.nli_model,a.k);print(json.dumps({k:{x:v for x,v in z.items() if x!='cases'} for k,z in r['metrics'].items()},indent=2));print(r['not_run_or_failed'])
