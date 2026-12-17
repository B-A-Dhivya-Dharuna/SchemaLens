"""Evaluate a supplied dataset against separately authored labelled claims.
Reference is never used as inference input. An optional declaration file is separate.
Only labelled claims enter metrics; unlabelled discoveries are reported, not assumed false.
"""
import argparse,json
from pathlib import Path
from backend import prepare
from rag_entail import claim,frame_scope,load_rules,digest
from schemalens_app import load
from benchmark_eval import score

def evaluate(df,reference,rules=(),embedding_model=None,nli_model=None):
    if reference.get('dataset_scope')!=frame_scope(df):raise ValueError('Reference scope does not match loaded dataset')
    if not isinstance(reference.get('source'),str) or not reference['source'].strip():raise ValueError('Independent reference source is required')
    labels=reference.get('labels');seen=set(); normalized=[]
    if not isinstance(labels,list) or not labels:raise ValueError('Nonempty reference labels required')
    for r in labels:
        c=r['claim']; k=c['kind']; normalized_claim=claim(k,c['lhs'],c.get('rhs'),child_table=c.get('child_table'),parent_table=c.get('parent_table'),parent_columns=c.get('parent_columns'))
        if c!=normalized_claim:raise ValueError('Use canonical claim format from report')
        if digest(c) in seen or type(r.get('safe_target')) is not bool:raise ValueError('Duplicate claim or non-boolean safe_target')
        seen.add(digest(c));normalized.append((c,r['safe_target']))
    result=prepare(df,embedding_model=embedding_model,rules=rules,nli_model=nli_model)
    all_findings={digest(f['claim']):f for f in result['semantic']['findings']}; rows=[]
    for c,y in normalized:
        f=all_findings.get(digest(c));d=f['decision'] if f else 'not_discovered';rows.append(dict(claim=c,safe_target=y,decision=d,recommend=d=='recommend_review'))
    baseline=prepare(df);base_map={digest(f['claim']):f for f in baseline['semantic']['findings']};base_rows=[]
    for c,y in normalized:
        f=base_map.get(digest(c));d='not_discovered' if not f else 'recommend_review' if f['fusion']['structural_status']=='pass' and not f['fusion']['design_blocked'] else 'not_recommended';base_rows.append(dict(claim=c,safe_target=y,decision=d,recommend=d=='recommend_review'))
    return dict(reference_source=reference['source'],scope=frame_scope(df),labelled_only=True,metrics=score(rows),statistical_baseline=score(base_rows),rows=rows,baseline_rows=base_rows,unlabelled_discoveries=[f['claim'] for k,f in all_findings.items() if k not in seen],limitations=['Labels are supplied by evaluator; their independence and accuracy are not verified by software.','Reference is not passed to inference. Optional operator declarations must be collected separately; overlap with reference may inflate metrics.','Single-file backend constraints only; staged multi-file FK evaluation requires a separate reference.'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('dataset');p.add_argument('reference',nargs='?');p.add_argument('--rules');p.add_argument('--embedding-model');p.add_argument('--nli-model');p.add_argument('--output',default='external_evaluation.json');a=p.parse_args();df=load(a.dataset)
    if not a.reference: print(frame_scope(df)); print('Supply an independently authored reference JSON with dataset_scope, source and labels [{claim, safe_target}]. No labels generated.');raise SystemExit(0)
    if a.rules and Path(a.rules).resolve()==Path(a.reference).resolve():raise ValueError('Reference and declaration files must be separate')
    r=evaluate(df,json.loads(Path(a.reference).read_text()),load_rules(a.rules) if a.rules else (),a.embedding_model,a.nli_model);Path(a.output).write_text(json.dumps(r,indent=2,allow_nan=False));print(json.dumps(r['metrics'],indent=2))
