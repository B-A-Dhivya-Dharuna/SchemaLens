/* Real backend client for the SchemaLens FastAPI app (integration_api.py).
   Every UI call goes through SF.api, so this is the only file that knows URLs and token handling. */
(function () {
  async function req(path, opt) {
    const r = await fetch(SF.config.baseUrl + path, opt);
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      const d = body.detail;
      throw new Error(typeof d === 'string' ? d : Array.isArray(d) ? d.map(x => x.msg).join('; ') : 'Request failed (' + r.status + ') ' + path);
    }
    return r.json();
  }
  const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  let token;          // single-dataset review workspace token, required by PUT /decisions
  let ws = { id: '', revision: 0 };   // multi-table staging workspace identity
  const remember = snap => { ws = { id: snap.workspace, revision: snap.revision }; return snap; };
  const q = o => Object.keys(o).map(k => k + '=' + encodeURIComponent(o[k])).join('&');
  SF.httpApi = {
    /* single dataset path */
    listTables: () => req('/tables'),
    uploadDataset(file) { const f = new FormData(); f.append('file', file); return req('/datasets', { method: 'POST', body: f }); },
    resetDatasets: () => req('/datasets', { method: 'DELETE' }),
    getRelationships: () => req('/relationships'),
    getAnomalies: () => req('/anomalies'),
    getDrift: () => req('/drift'),
    getReview: async () => { const r = await req('/review'); token = r.workspace; return r; },
    getDecisions: async () => { token = (await req('/review')).workspace; return req('/decisions'); },
    saveDecision: (id, patch) => req('/decisions/' + encodeURIComponent(id), json('PUT', Object.assign({}, patch, { workspace: token }))),
    getSql: () => req('/schema/sql'),
    getReports: () => req('/reports'),
    /* the backend exposes retrieval output as the 'semantic' report (JSON text); parse it here */
    getSemantic: async () => { const rs = await req('/reports'); const r = rs.find(x => x.id === 'semantic'); return r ? JSON.parse(r.content) : null; },
    getEvaluation: () => req('/evaluation'),
    setEvaluationReference: payload => req('/evaluation/reference', json('PUT', payload)),
    clearEvaluationReference: () => req('/evaluation/reference', { method: 'DELETE' }),
    /* multi-table workspace: staging, cross-file FK discovery, revision-bound review */
    wsGet: async () => remember(await req('/workspace')),
    async wsAdd(file) { const f = new FormData(); f.append('file', file); return remember(await req('/workspace/tables?' + q({ workspace_id: ws.id, revision: ws.revision }), { method: 'POST', body: f })); },
    wsRemove: async tid => remember(await req('/workspace/tables/' + tid + '?' + q({ workspace_id: ws.id, revision: ws.revision }), { method: 'DELETE' })),
    wsDiscover: opts => req('/workspace/discover-foreign-keys', json('POST', Object.assign({ workspace: ws.id, revision: ws.revision }, opts))),
    wsReviewStart: cfg => req('/workspace/review/start', json('POST', Object.assign({ workspace: ws.id, revision: ws.revision }, cfg))),
    wsReviewGet: () => req('/workspace/review?' + q({ workspace_id: ws.id, revision: ws.revision })),
    wsReviewDecide: (candidate, decision, reviewRevision) => req('/workspace/review/decision', json('PUT', { workspace: ws.id, revision: ws.revision, review_revision: reviewRevision, candidate, decision }))
  };
})();
