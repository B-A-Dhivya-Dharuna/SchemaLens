"""Reproducible synthetic schema benchmark. Truth is specified by the generator,
not by SchemaLens. Declarations are oracle-derived controlled inputs, not external evidence.
No model downloads, training, or tuning. Run from any directory.
"""
import argparse,csv,json,random,sys,time
from pathlib import Path
from collections import Counter
from itertools import combinations
import pandas as pd
from backend import prepare
from integration_fk import discover
from rag_entail import claim, frame_scope, digest
ROOT=Path(__file__).resolve().parent
DOMAINS=[('education','EnrollmentID','CourseID','CourseName','StudentSlot','CampusCode'),('commerce','OrderLineID','ProductID','ProductName','LineSlot','WarehouseCode'),('healthcare','VisitID','PatientID','PatientName','VisitSlot','ClinicCode'),('manufacturing','InspectionID','PartID','PartName','InspectionSlot','PlantCode')]
MODES=('clean','shifted','dirty')
POLICIES=('statistics','no_declarations','partial_declarations','complete_declarations','wrong_scope','noisy_declarations','conflicting_declarations')

def generate(spec,mode,seed):
    domain,rid,g,label,seq,batch=spec; rng=random.Random(seed)
    rows=[]
    for i in range(12):
        for j in range(8):
            n=i*8+j
            rows.append({rid:f'R{n:03}',g:f'G{i:02}',label:f'Label{i if mode!="shifted" else i//2:02}',seq:j,batch:f'B{i if mode=="clean" else (i+j)%12:02}','SnapshotToken':f'T{n:03}' if mode=='clean' else f'T{n//2:03}'})
    if mode=='dirty':
        rows[0][label]='CORRUPT'; rows[1][rid]=rows[2][rid]; rows[4][g]='ORPHAN'
    rng.shuffle(rows); frame=pd.DataFrame(rows)
    # Intended business semantics remain invariant across snapshots. Neither
    # SnapshotToken uniqueness nor batch assignment is guaranteed by the schema.
    labels=[(claim('FD',[g],label),True),(claim('FD',[g],batch),False),(claim('FD',[label],g),False),(claim('FD',[g],seq),False),(claim('CK',[rid]),True),(claim('CK',[g,seq]),True),(claim('CK',['SnapshotToken']),False),(claim('CK',[g]),False),(claim('CK',[rid,g]),False),(claim('PK',[rid]),True),(claim('PK',['SnapshotToken']),False)]
    # Two parent relations share the same identifier values; only one is the intended reference.
    tables=[dict(id='child',name='Facts',columns=[rid,g],rows=[[str(r[rid]),str(r[g])] for r in rows]),dict(id='parent',name='Entities',columns=[g],rows=[[f'G{i:02}'] for i in range(12)]),dict(id='decoy',name='Unrelated',columns=['UnrelatedCode'],rows=[[f'G{i:02}'] for i in range(12)])]
    fk=[(claim('FK',[g],child_table='Facts',parent_table='Entities',parent_columns=[g]),True),(claim('FK',[g],child_table='Facts',parent_table='Unrelated',parent_columns=['UnrelatedCode']),False)]
    return frame,tables,labels,fk

def valid(c,df,tables):
    # Independent direct exhaustive check for this small fixture; no inference imports.
    if c['kind']=='FD':
        mapping={}
        for row in df.to_dict('records'):
            key=tuple(row[x] for x in c['lhs']); val=row[c['rhs']]
            if key in mapping and mapping[key]!=val:return False
            mapping[key]=val
        return bool(mapping)
    if c['kind'] in ('CK','PK'):
        def unique(cols):
            tuples=[tuple(r[x] for x in cols) for r in df.to_dict('records')]
            return bool(tuples) and len(set(tuples))==len(tuples) and all(not any(pd.isna(v) for v in t) for t in tuples)
        return unique(c['lhs']) and not any(unique(s) for s in combinations(c['lhs'],len(c['lhs'])-1) if s)
    tab={t['name']:t for t in tables}; child=tab[c['child_table']]; parent=tab[c['parent_table']]
    def vals(t,cols):return [tuple(r[t['columns'].index(x)] for x in cols) for r in t['rows']]
    a,b=vals(child,c['lhs']),vals(parent,c['parent_columns']); return bool(a and b) and len(set(b))==len(b) and set(a)<=set(b) and all('' not in v for v in a+b)

def key(c):return digest(c)
def rules_for(labels,scope,policy):
    out=[]
    for i,(c,y) in enumerate(labels):
        if policy=='no_declarations' or policy=='partial_declarations' and i%2:continue
        verdict='support' if y else 'contradict'
        if policy=='noisy_declarations' and i%3==0:verdict='contradict' if y else 'support'
        r=dict(id=f'r{i}',scope='0'*64 if policy=='wrong_scope' else scope,claim=c,verdict=verdict,source='Synthetic experiment; controlled oracle-derived assertion',statement=f'Simulated operator assertion {i}; not independently verified.')
        out.append(r)
        if policy=='conflicting_declarations' and i%2==0:out.append(dict(r,id=f'conflict{i}',verdict='contradict' if verdict=='support' else 'support'))
    return out

def finding_map(result):return {key(f['claim']):f for f in result['semantic']['findings']}
def fk_map(result):return {key(f['semanticAssessment']['claim']):f['semanticAssessment'] for f in result['candidates'] if 'semanticAssessment' in f}

def score(rows):
    n=len(rows); tp=sum(r['recommend'] and r['safe_target'] for r in rows); fp=sum(r['recommend'] and not r['safe_target'] for r in rows); fn=sum(not r['recommend'] and r['safe_target'] for r in rows); tn=n-tp-fp-fn
    div=lambda a,b: a/b if b else None
    return dict(n=n,positive_targets=tp+fn,tp=tp,fp=fp,fn=fn,tn=tn,precision=div(tp,tp+fp),recall=div(tp,tp+fn),f1=div(2*tp,2*tp+fp+fn),recommendation_rate=div(tp+fp,n),false_recommendation_rate=div(fp,fp+tn),assessed_rate=div(sum(r['decision']!='not_discovered' for r in rows),n),decisions=dict(Counter(r['decision'] for r in rows)))

def run(output,embedding_model=None,nli_model=None):
    output.mkdir(parents=True,exist_ok=True); fixtures=output/'fixtures'; fixtures.mkdir(exist_ok=True); rows=[]; cases=[]
    for d,spec in enumerate(DOMAINS):
        for m,mode in enumerate(MODES):
            name=f'{spec[0]}_{mode}'; df,tables,labels,fks=generate(spec,mode,20261217+d*10+m)
            df.to_csv(fixtures/f'{name}.csv',index=False); (fixtures/f'{name}_tables.json').write_text(json.dumps(tables,indent=2))
            ground=[dict(claim=c,intended=y,observed_valid=valid(c,df,tables)) for c,y in labels+fks]
            (fixtures/f'{name}_truth.json').write_text(json.dumps(ground,indent=2))
            base=prepare(df); cross=discover(tables,semantic_limit=2000,rules=()); scope=frame_scope(df); fscope=cross['semanticScope']
            base_map=finding_map(base)|fk_map(cross)
            # Baseline promotes only structural pass (including design veto), not all observations.
            for policy in POLICIES:
                if policy in ('statistics','no_declarations'): report=base; fk_report=cross
                else:
                    rs=rules_for(labels,scope,policy); fr=rules_for(fks,fscope,policy)
                    report=prepare(df,rules=rs); fk_report=discover(tables,semantic_limit=2000,rules=fr)
                fm=finding_map(report)|fk_map(fk_report)
                for item in ground:
                    c=item['claim']; f=fm.get(key(c)); structural=f['fusion']['structural_status'] if f else None
                    decision=f['decision'] if f else 'not_discovered'
                    if policy=='statistics' and f:decision='recommend_review' if structural=='pass' and not f['fusion']['design_blocked'] else 'not_recommended'
                    rows.append(dict(case=name,domain=spec[0],mode=mode,kind=c['kind'],claim=c,policy=policy,intended=item['intended'],observed_valid=item['observed_valid'],safe_target=item['intended'] and item['observed_valid'],decision=decision,recommend=decision=='recommend_review',structural=structural,baseline_discovered=key(c) in base_map,auto_enforce=bool(f and f['fusion']['auto_enforce']),retrieved=len(f['retrieved']) if f else 0))
            cases.append(dict(case=name,rows=len(df),truth_claims=len(ground),baseline_discovered=sum(key(c) in base_map for c,y in labels+fks),migration=base['physical']['status']))
            print(name, 'complete',flush=True)
    scores={p:score([r for r in rows if r['policy']==p]) for p in POLICIES}
    by_kind={k:{p:score([r for r in rows if r['kind']==k and r['policy']==p]) for p in POLICIES} for k in ('FD','CK','PK','FK')}
    common=[r for r in rows if r['baseline_discovered']]; fixed_pool={p:score([r for r in common if r['policy']==p]) for p in POLICIES}
    result=dict(version='synthetic_benchmark_v1',cases=cases,unique_case_claims=len(rows)//len(POLICIES),policy_evaluations=len(rows),metrics=scores,by_kind=by_kind,fixed_discovery_pool=fixed_pool,auto_enforcement_count=sum(r['auto_enforce'] for r in rows),limitations=['Synthetic benchmark authored alongside implementation, not independent real-world validation.','Claims are selected, not an exhaustive enumeration of all possible constraints.','Complete declarations are oracle-derived; improvements cannot be attributed to retrieval.','Partial, wrong-scope, noisy and conflicting declarations are controlled scenarios; no empirical noise-rate claim.','Safe target = intended constraint and independent observed check; a false negative can reflect a conservative statistical or design veto.','Recommendation is for human review only, not enforcement. No probability calibration.'])
    (output/'results.json').write_text(json.dumps(result,indent=2,allow_nan=False)); (output/'predictions.json').write_text(json.dumps(rows,indent=2,allow_nan=False))
    with (output/'predictions.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(dict(r,claim=json.dumps(r['claim'],sort_keys=True)) for r in rows)
    print(json.dumps(scores,indent=2));return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=ROOT/'benchmark');a=p.parse_args();run(a.output)
