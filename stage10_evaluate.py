"""Offline diagnostic coverage comparison, not a semantic accuracy benchmark."""
import json
from collections import Counter
from pathlib import Path
from rag_sources import authentication
from semantic import assess
from rag_entail import claim
from rag_fusion import fuse

ROOT=Path(__file__).parent

def evaluate():
    docs=json.loads((ROOT/'knowledge.json').read_text())
    trusted=[d for d in docs if authentication(d)['eligible_for_semantic_fusion']]
    cases=[('education','StudentID','StudentName',['CourseID','CourseName']),('education','CourseID','Faculty',['StudentID','StudentName']),('healthcare','Patient_ID','Encounter_ID',['Diagnosis','Hospital']),('healthcare','Patient_ID','Diagnosis',['Encounter_ID','Hospital']),('media','Release Date','ReleaseTime',['MovieName','Genre']),('commerce','ProductID','ProductName',['OrderID','CustomerID']),('corporate','EmployeeID','DepartmentName',['Salary','Manager']),('finance','AccountID','Currency',['TransactionID','Balance'])]
    rows=[]
    for label,a,b,extra in cases:
        r=dict(lhs=[a],rhs=b,status='supported',full_exact=True,full_coverage=1)
        cols=[a,b,*extra]
        t=assess([r],columns=cols)['findings'][0]; q=assess([r],columns=cols,trusted_only=False)['findings'][0]
        rows.append(dict(domain=label,claim=t['claim'],trusted_hits=len(t['retrieved']),archive_hits=len(q['retrieved']),trusted_decision=t['decision'],archive_decision=q['decision'],trusted_passage_ids=[h['id'] for h in t['retrieved']],archive_passage_ids=[h['id'] for h in q['retrieved']]))
    return dict(corpus=dict(total=len(docs),source_supported=sum(authentication(d)['status']=='source_supported' for d in docs),trusted=len(trusted),quarantined=len(docs)-len(trusted),trusted_domains=dict(Counter(d['domain'] for d in trusted))),case_count=len(rows),trusted_with_hits=sum(r['trusted_hits']>0 for r in rows),archive_with_hits=sum(r['archive_hits']>0 for r in rows),trusted_hit_total=sum(r['trusted_hits'] for r in rows),archive_hit_total=sum(r['archive_hits'] for r in rows),cases=rows,limitations=['Hand-selected diagnostic queries, not independently labelled relevance judgments.','Archive retrieval is a quarantined diagnostic, not a deployable comparison corpus.','Hit counts measure coverage only; no precision, recall or accuracy claims.','Observed structural metrics in query fixtures are synthetic.'])
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('--output',default='stage10_coverage.json'); a=p.parse_args(); report=evaluate(); Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
