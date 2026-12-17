"""Revision-bound transactional review; original candidates retained separately."""
from copy import deepcopy
import sqlite3
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from integration_workspace import workspace, lock, check
from integration_schema import Key, ForeignKey, compile_schema
from integration_fk import discover
router=APIRouter(prefix='/api/workspace/review',tags=['Cross-table review'])
state={}
class Start(BaseModel):
    workspace: str
    revision: int
    primary_keys: list[Key]=Field(default_factory=list)
    nullable_columns: list[Key]=Field(default_factory=list)
class Change(BaseModel):
    workspace: str
    revision: int
    review_revision: int
    candidate: str
    decision: str
    relationship: ForeignKey|None=None

def validate(tables, config, decisions):
    return compile_schema(tables,config.primary_keys,[ForeignKey(**d['relationship']) for d in decisions.values() if d['decision']=='accepted'],config.nullable_columns)
def response():
    return deepcopy({k:v for k,v in state.items() if k!='config'})
def current(w,r):
    check(w,r)
    if state.get('workspace')!=w or state.get('revision')!=r: raise HTTPException(409,'Initialize review for current staged tables')
@router.post('/start')
def start(p:Start):
    with lock:
        check(p.workspace,p.revision)
        if state.get('workspace')==p.workspace and state.get('revision')==p.revision: raise HTTPException(409,'Review already initialized')
        tables=list(workspace['tables'].values())
        try: compiled=validate(tables,p,{})
        except (ValueError,sqlite3.Error) as e: raise HTTPException(422,str(e)) from e
        found=discover(tables)
        candidates={str(i):r for i,r in enumerate(found['candidates'])}
        state.clear(); state.update(workspace=p.workspace,revision=p.revision,review_revision=0,config=p,candidates=candidates,discovery= {k:v for k,v in found.items() if k!='candidates'},decisions={},history=[],schema=compiled)
        return response()
@router.get('')
def get(workspace_id:str,revision:int):
    with lock:
        current(workspace_id,revision); return response()
@router.put('/decision')
def change(p:Change):
    with lock:
        current(p.workspace,p.revision)
        if p.review_revision!=state['review_revision']: raise HTTPException(409,'Stale review revision')
        if p.candidate not in state['candidates']: raise HTTPException(404,'Unknown candidate')
        if p.decision not in ('accepted','rejected','pending','undo'): raise HTTPException(422,'Invalid decision')
        if p.relationship is not None and p.decision!='accepted': raise HTTPException(422,'Endpoint edits require acceptance')
        proposed=deepcopy(state['decisions']); old=proposed.get(p.candidate)
        if p.decision=='undo':
            previous=next((h for h in reversed(state['history']) if h['candidate']==p.candidate),None)
            if previous is None: raise HTTPException(422,'No decision to undo')
            if previous['before'] is None: proposed.pop(p.candidate,None)
            else: proposed[p.candidate]=deepcopy(previous['before'])
        else:
            c=state['candidates'][p.candidate]
            rel=p.relationship.model_dump() if p.relationship else (old['relationship'] if old else dict(child=dict(table=c['childId'],columns=c['childColumns']),parent=dict(table=c['parentId'],columns=c['parentColumns'])))
            proposed[p.candidate]=dict(decision=p.decision,relationship=rel)
        try: compiled=validate(list(workspace['tables'].values()),state['config'],proposed)
        except (ValueError,sqlite3.Error) as e: raise HTTPException(422,str(e)) from e
        state['history'].append(dict(candidate=p.candidate,before=old,after=proposed.get(p.candidate),action=p.decision))
        state.update(decisions=proposed,schema=compiled,review_revision=state['review_revision']+1)
        return response()
