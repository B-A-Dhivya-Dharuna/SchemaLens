"""HTTP regression with original student dataset and clearly synthetic multi-file fixtures."""
import os,json,sqlite3,tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from integration_api import app
from urllib.parse import quote

def run():
    checkpoint=json.loads(Path(__file__).with_name('KB_EXPANSION_CHECKPOINT.json').read_text())
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['SCHEMALENS_STORE']=str(Path(tmp)/'test.sqlite3')
        with TestClient(app) as c:
            def req(method,url,**kw):
                r=c.request(method,url,**kw); assert r.is_success,(url,r.status_code,r.text[:500]); return r
            def validate(label):
                req('GET','/');
                for p in ['tables','relationships','anomalies','drift','decisions','review','schema/sql','evaluation']: req('GET','/api/'+p)
                reports={x['id']:json.loads(x['content']) for x in req('GET','/api/reports').json()}; s=reports['semantic']; assert s['active_corpus_size']==checkpoint['trusted'] and s['corpus_size']==checkpoint['total']
                assert all(not f['fusion']['auto_enforce'] for f in s['findings'])
                m=req('GET','/api/schema/migration').json(); assert m['status']=='Passed',m['status']
                with sqlite3.connect(':memory:') as db: db.executescript(m['sql']); assert not db.execute('PRAGMA foreign_key_check').fetchall()
                print(label,': HTTP reports, trusted gate, SQL migration passed; constraint assessments',len(s['findings']))
                return s
            s=validate('Bundled student startup'); assert {f['kind'] for f in s['findings']}=={'FD','PK','CK','FK'}
            rels=req('GET','/api/relationships').json(); w=req('GET','/api/review').json()['workspace']; assert rels
            for dec in ['accepted','rejected','pending']:
                req('PUT','/api/decisions/'+quote(rels[0]['id'],safe=''),json={'workspace':w,'decision':dec}); assert req('GET','/api/schema/migration').json()['status']=='Passed'
            print('Legacy FK review transitions passed.')
            raw=b'ID,Category,Label\n1,A,X\n2,A,X\n3,B,Y\n4,B,Y\n'; req('POST','/api/datasets',files={'file':('synthetic.csv',raw,'text/csv')}); validate('Synthetic upload')
            p=req('POST','/api/projects').json(); pid=p['workspace']; tables={}
            for i,(name,raw) in enumerate([('Parent',b'dept,name\nA,Physics\nB,Math\n'),('Child',b'id,dept\n001,A\n002,A\n003,B\n')]):
                p=req('POST',f'/api/projects/{pid}/tables',params={'revision':i,'name':name},files={'file':(name+'.csv',raw,'text/csv')}).json(); tables[name]=p['tables'][-1]['id']; assert req('GET',f'/api/projects/{pid}/tables/{tables[name]}/raw').content==raw
            f=req('POST',f'/api/projects/{pid}/discover',params={'revision':2}).json(); target=next(r for r in f['candidates'] if r['childTable']=='Child' and r['childColumns']==['dept'] and r['parentColumns']==['dept']); assert target['semanticAssessment']['decision']=='abstain'; assert target['decision']=='pending'
            print('Persistent workspace: lexical preservation and cross-table FK semantic assessment passed.')
            req('DELETE','/api/datasets'); validate('Reset')
if __name__=='__main__': run()
