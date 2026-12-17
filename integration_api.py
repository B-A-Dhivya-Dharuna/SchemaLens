"""Local single-workspace adapter; inference remains in Phase 6C."""
import os, tempfile, sqlite3, json, threading, uuid
from pathlib import Path
from contextlib import closing
import pandas as pd
from fastapi import FastAPI, UploadFile, HTTPException
from fastapi.staticfiles import StaticFiles
from backend import prepare, public
from schemalens_app import load
from physical import ident
from integration_drift import advance
from integration_evaluation import evaluate, reference_ids
from integration_review import compile_review

ROOT=Path(__file__).parent
app=FastAPI(title='SchemaLens')
lock=threading.RLock()
state={}
def _finite(x):
    if isinstance(x,float): return x if x==x and x not in (float('inf'),float('-inf')) else None
    if isinstance(x,dict): return {k:_finite(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)): return [_finite(v) for v in x]
    return x
def clean(x):
    return json.loads(json.dumps(_finite(x),default=str,allow_nan=False))
def profile(name,df,pk):
    cols=[]
    for c in df:
        s=df[c]; v=s.dropna(); typ='integer' if pd.api.types.is_integer_dtype(s) else 'decimal' if pd.api.types.is_numeric_dtype(s) else 'text'
        cols.append(dict(name=c,type=typ,nullCount=int(s.isna().sum()),rowCount=len(s),distinct=int(s.nunique()),min=str(v.min()) if len(v) else None,max=str(v.max()) if len(v) else None,isPrimaryKey=c in pk))
    return dict(name=name,rowCount=len(df),columns=cols,preview=df.head().astype(object).where(df.head().notna(),None).to_dict('records'))
def build(df,name):
    from rag_entail import load_rules
    rules=load_rules(os.environ['SCHEMALENS_RULES']) if os.getenv('SCHEMALENS_RULES') else ()
    ctx=prepare(df,rules=rules,embedding_model=os.getenv('SCHEMALENS_EMBEDDING_MODEL'),nli_model=os.getenv('SCHEMALENS_NLI_MODEL')); p=ctx['physical']; tables=[]; rels=[]
    if p['status']=='Passed':
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(p['migration'])
            for t in p['tables']:
                frame=pd.read_sql_query('SELECT * FROM '+ident(t['name']),db); tables.append(profile(t['name'],frame,t['primary_key']))
                for f in t['foreign_keys']:
                    cs=f['columns']; ps=f['references']; n=t['name']; parent=f['parent']; count=len(frame); valid=frame[cs].notna().all(axis=1); total=int(valid.sum()); rid=json.dumps([n,cs,parent,ps],ensure_ascii=False,separators=(',',':'))
                    rels.append(dict(id=rid,childTable=n,childColumn=', '.join(cs),childColumns=cs,parentTable=parent,parentColumn=', '.join(ps),parentColumns=ps,cardinality='many-to-one',optional=total<count,suggestedConstraintName='fk_'+str(len(rels)+1),statistical=dict(score=1 if total else None,valueInclusion=1 if total else None,orphanCount=0,valueCount=total,nullRate=(count-total)/count if count else 0,orphanSamples=[]),semantic=dict(score=None,rationale='Semantic entailment not assessed. See retrieval report for source passages.'),fused=dict(score=None,weightStatistical=None),explanation=dict(how=['Existing normalization engine proposed this physical foreign key.','SQLite migration and foreign key checks passed.',f'{total} complete child references; zero violations.','No semantic fusion performed.'],why='Validated on migrated data; not proof of a domain constraint.')))
    else: tables=[profile(name,df,[])]
    fk_findings={(f['claim']['child_table'],tuple(f['claim']['lhs']),f['claim']['parent_table'],tuple(f['claim']['parent_columns'])):f for f in ctx['semantic']['findings'] if f['kind']=='FK'}
    for r in rels:
        pairs=sorted(zip(r['childColumns'],r['parentColumns']))
        f=fk_findings.get((r['childTable'],tuple(a for a,b in pairs),r['parentTable'],tuple(b for a,b in pairs)))
        if f:
            r['semantic']=dict(score=None,rationale=f['reason'],status=f['semantic_status'])
            r['fused']=f['fusion']|{'weightStatistical':None}
            r['explanation']['how'][-1]='Evidence fusion: '+f['fusion']['evidence_grade']+'; no automatic enforcement.'
    anoms=[dict(id=str(i),severity='medium',type=a['kind'],location=', '.join(a['columns']),message=f"{a['affected_rows']} affected rows",detail=a['reason']+' Sample rows: '+str(a['sample_rows'])) for i,a in enumerate(ctx['anomaly']['findings'])]
    review=compile_review(p,{},rels)
    return dict(workspace=uuid.uuid4().hex,review=review,df=df,name=name,ctx=ctx,tables=tables,rels=rels,anoms=anoms,decisions={},drift=dict(fromVersion='none',toVersion='v1',changes=[],history=[dict(version='v1',label=name,detail='Initial snapshot; no comparison')]))
def reset():
    state.clear(); state.update(build(load(str(ROOT/'students_courses.csv')),'students_courses'))
@app.get('/api/tables')
def tables(): return clean(state['tables'])
@app.get('/api/relationships')
def relationships(): return state['rels']
@app.get('/api/anomalies')
def anomalies(): return state['anoms']
@app.get('/api/drift')
def drift(): return state['drift']
@app.get('/api/decisions')
def decisions():
    with lock: return clean(state['decisions'])
@app.get('/api/review')
def review():
    with lock: return clean({k:v for k,v in state['review'].items() if k not in ('sql','migration')} | {'workspace':state['workspace']})
@app.get('/api/schema/migration')
def migration():
    with lock: return {'sql':state['review']['migration'],'status':state['review']['status']}
@app.put('/api/decisions/{rid:path}')
def decision(rid:str,patch:dict):
    with lock:
        if patch.get('workspace') != state['workspace']: raise HTTPException(409,'Dataset changed; refresh before reviewing')
        if rid not in {r['id'] for r in state['rels']}: raise HTTPException(404,'Unknown relationship')
        if set(patch)-{'workspace','decision','constraintName'}: raise HTTPException(422,'Only decision and constraint name edits are supported')
        if not {'decision','constraintName'} & set(patch): raise HTTPException(422,'Empty review patch')
        if 'decision' in patch and patch['decision'] not in ('pending','accepted','rejected'): raise HTTPException(422,'Invalid decision')
        if 'constraintName' in patch and not isinstance(patch['constraintName'],str): raise HTTPException(422,'Invalid constraint name')
        proposed={k:dict(v) for k,v in state['decisions'].items()}
        d=proposed.setdefault(rid,{'decision':'pending'})
        d.update({k:v for k,v in patch.items() if k!='workspace'})
        try: reviewed=compile_review(state['ctx']['physical'],proposed,state['rels'])
        except (ValueError,sqlite3.Error) as e: raise HTTPException(422,str(e)) from e
        state.update(decisions=proposed,review=reviewed)
        return dict(d)
@app.get('/api/schema/sql')
def sql():
    with lock: return {'sql': '-- Reviewed schema: only accepted foreign keys enforced. Tables unchanged.\n'+state['review']['sql'] if state['review']['sql'] else '', 'status':state['review']['status']}
@app.get('/api/evaluation')
def evaluation():
    with lock: return evaluate(state)
@app.put('/api/evaluation/reference')
def evaluation_reference(payload:dict):
    with lock:
        try: ids=reference_ids(payload,state['df'])
        except ValueError as e: raise HTTPException(422,str(e)) from e
        state['reference']=ids; state['reference_source']=payload['source']
        return evaluate(state)
@app.delete('/api/evaluation/reference')
def clear_reference():
    with lock:
        state.pop('reference',None); state.pop('reference_source',None)
        return evaluate(state)
@app.get('/api/reports')
def reports():
    with lock:
        ctx=state['ctx']; r=public(ctx); r['reviewed_schema']={k:v for k,v in state['review'].items() if k not in ('sql','migration')} | {'decisions':clean(state['decisions']),'note':'Original physical and normalization reports describe the proposal, not reviewed FK enforcement. Tables and source reconstruction mapping unchanged.'}; r['physical']={k:v for k,v in r['physical'].items() if k not in ('migration','sql')}; return [dict(id=k,title=k.replace('_',' ').title(),description='Phase 6C backend output',content=json.dumps(v,indent=2,default=str)) for k,v in r.items()]+[dict(id='fd',title='Functional dependencies',description='Statistical candidate results',content=json.dumps(ctx['res']['statistical_results'],indent=2,default=str))]
@app.post('/api/datasets')
def upload(file:UploadFile):
    if not (file.filename or '').lower().endswith('.csv'): raise HTTPException(400,'CSV required')
    data=file.file.read(25_000_001)
    if len(data)>25_000_000: raise HTTPException(413,'25 MB limit; no truncation')
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'input.csv'; path.write_bytes(data); df=load(str(path))
        if df.empty: raise ValueError('Empty dataset')
        with lock:
            new=build(df,Path(file.filename).stem); advance(state,new); state.clear(); state.update(new)
    except Exception as e: raise HTTPException(422,str(e)) from e
    return dict(name=state['tables'][0]['name'],rowCount=len(df))
@app.delete('/api/datasets')
def delete():
    with lock: reset()
    return {'ok':True}
@app.on_event('startup')
def startup(): reset()
from integration_workspace import router as workspace_router
app.include_router(workspace_router)
from integration_fk import router as fk_router
app.include_router(fk_router)
from integration_schema import router as schema_router
app.include_router(schema_router)
from integration_cross_review import router as cross_review_router
app.include_router(cross_review_router)
from integration_persistence import router as persistence_router
app.include_router(persistence_router)
from guided_api import router as guided_router
app.include_router(guided_router)
app.mount('/',StaticFiles(directory=ROOT/'schemalens-frontend',html=True),name='frontend')
