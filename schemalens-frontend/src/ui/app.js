/* Controller: loads data through SF.api, keeps UI state, renders views, handles events.
   Works against the real SchemaLens backend or the in-browser mock; SF.config.apiMode tells which. */
(function () {
  const { $, h } = SF.u, S = SF.S, D = SF.data, api = SF.api, V = SF.views;
  const NAMES = ['home', 'upload', 'workspace', 'profiling', 'evidence', 'semantic', 'schema', 'anomalies', 'drift', 'evaluation', 'reports'];
  const LABEL = { home: 'Overview', upload: 'Upload', workspace: 'Multi-file', profiling: 'Profiling', evidence: 'Evidence', semantic: 'Semantic', schema: 'Schema', anomalies: 'Anomalies', drift: 'Drift', evaluation: 'Evaluation', reports: 'Reports' };
  const real = () => SF.config.apiMode === 'http';
  try { const theme=localStorage.getItem('sl-theme'); if(theme==='light'||theme==='dark') document.documentElement.dataset.theme=theme; } catch(e) {}
  try { const s = JSON.parse(localStorage.getItem('sf-ui') || '{}'); if (typeof s.w === 'number') S.w = s.w; } catch (e) {}
  const saveUi = () => { try { localStorage.setItem('sf-ui', JSON.stringify({ w: S.w })); } catch (e) {} };
  const opts = () => ({ weightStatistical: S.w });

  async function refresh() {
    const [tables, rels, anoms, drift, decisions, review, sem] = await Promise.all([api.listTables(), api.getRelationships(opts()), api.getAnomalies(), api.getDrift(), api.getDecisions(), api.getReview(), api.getSemantic().catch(() => null)]);
    Object.assign(D, { tables, rels, anoms, drift, decisions, review, sem });
    if (!D.rels.find(r => r.id === S.sel)) S.sel = D.rels[0] ? D.rels[0].id : null;
    if (!D.tables.find(t => t.name === S.tab)) S.tab = D.tables[0] ? D.tables[0].name : '';
  }
  async function loadView() {
    if (S.view === 'schema' || S.view === 'home') { const r = await api.getSql(opts()); D.sql = r.sql; D.sqlStatus = r.status; }
    if (S.view === 'reports') D.reports = await api.getReports(opts());
    if (S.view === 'evaluation' || S.view === 'home') D.evaluation = await api.getEvaluation({ threshold: S.thr, weightStatistical: S.w });
    if (S.view === 'evaluation' && real() && !S.ref) S.ref = '';
    if (S.view === 'workspace' && real()) {
      const W = D.ws; W.snap = await api.wsGet();
      if (W.reviewRev !== W.snap.revision) {
        W.reviewRev = W.snap.revision; W.review = null; W.disc = null;
        if (W.snap.tables.length) { try { W.review = await api.wsReviewGet(); } catch (e) { W.review = null; } }
      }
    }
  }
  let tok = 0;
  async function render() {
    const t = ++tok;
    try { await loadView(); } catch (err) { fail(err); return; }
    if (t !== tok) return;
    SF.tooltip.hide();
    $('#nav').innerHTML = V.sidebar(NAMES, LABEL);
    $('#mode').textContent = real() ? 'Live backend' : 'Demo mode';
    $('#view').setAttribute('aria-busy','false');
    const k = D.rels.filter(r => V.dec(r.id) !== 'rejected');
    if (real()) { $('#ovl').textContent = 'Accepted'; $('#ov').textContent = D.rels.filter(r => V.dec(r.id) === 'accepted').length + ' / ' + D.rels.length; }
    else { $('#ovl').textContent = 'Overall'; $('#ov').textContent = k.length && k.every(r => r.fused.score != null) ? (k.reduce((a, r) => a + r.fused.score, 0) / k.length).toFixed(2) : '—'; }
    $('#wbox').hidden = real(); $('#fnote').hidden = !real();
    $('#w').value = S.w; $('#wv').textContent = S.w;
    $('#dsn').textContent = real() ? ((D.drift.history.slice(-1)[0] || {}).label || 'dataset') : 'retail_sample';
    $('#dsv').textContent = D.drift.toVersion || 'v1';
    $('#view').innerHTML = V[S.view]();
  }
  function fail(err) { $('#view').setAttribute('aria-busy','false'); $('#view').innerHTML = '<div class="card"><h2>Could not load data</h2><p class="sub">' + h(err.message) + '. Check that the backend is running, or set SF.config in src/config.js.</p></div>'; }
  function toast(m) { const t = $('#toast'); t.textContent = m; t.className = 'show'; clearTimeout(toast.t); toast.t = setTimeout(() => t.className = '', 3200); }
  function copy(text) {
    const done = () => toast('Copied to clipboard');
    const fb = () => { const a = document.createElement('textarea'); a.value = text; document.body.appendChild(a); a.select(); try { document.execCommand('copy'); done(); } catch (e) { toast('Copy not available here'); } a.remove(); };
    try { navigator.clipboard.writeText(text).then(done, fb); } catch (e) { fb(); }
  }
  function applyZoom() { const b = $('#zbox'); if (!b) return; b.style.width = (+b.dataset.w * S.zoom) + 'px'; b.style.height = (+b.dataset.h * S.zoom) + 'px'; $('#zcanvas').style.transform = 'scale(' + S.zoom + ')'; $('#zlabel').textContent = Math.round(S.zoom * 100) + '%'; }
  function zoomTo(z) { S.zoom = Math.max(0.3, Math.min(2.5, Math.round(z * 100) / 100)); applyZoom(); }
  function fitZoom() { const w = $('#zwrap'), b = $('#zbox'); return w && b ? Math.min(1.5, (w.clientWidth - 4) / +b.dataset.w) : 1; }
  async function upload(file) { try { const r = await api.uploadDataset(file); S.tab = r.name; S.edit = false; await refresh(); toast('Loaded ' + r.name + ' (' + r.rowCount + ' rows)'); render(); } catch (err) { toast(err.message); } }
  async function wsAdd(files) {
    for (const f of files) { try { D.ws.snap = await api.wsAdd(f); toast('Staged ' + f.name); } catch (err) { toast(f.name + ': ' + err.message); } }
    D.ws.reviewRev = -1; render();
  }
  async function wsStart() {
    const pk = Object.keys(S.wsPk).filter(k => S.wsPk[k]).map(k => ({ table: k, columns: [S.wsPk[k]] }));
    try { D.ws.review = await api.wsReviewStart({ primary_keys: pk }); D.ws.reviewRev = D.ws.snap.revision; }
    catch (err) { if (/already initialized/i.test(err.message)) D.ws.review = await api.wsReviewGet(); else throw err; }
  }

  document.addEventListener('click', async e => {
    if(e.target.closest('.skip')) {e.preventDefault(); $('#view').focus(); return;}
    const b = e.target.closest('[data-act]'); if (!b) return; const a = b.dataset.act, v = b.dataset.v;
    try {
      if (a === 'theme') { const r = document.documentElement, d = r.dataset.theme === 'dark' || (!r.dataset.theme && matchMedia('(prefers-color-scheme:dark)').matches); r.dataset.theme = d ? 'light' : 'dark'; try {localStorage.setItem('sl-theme',r.dataset.theme);} catch(e) {} return; }
      if (a === 'zin' || a === 'zout' || a === 'zreset' || a === 'zfit') { zoomTo(a === 'zin' ? S.zoom + 0.15 : a === 'zout' ? S.zoom - 0.15 : a === 'zreset' ? 1 : fitZoom()); return; }
      if (a === 'sel') { S.sel = v; S.edit = false; }
      else if (a === 'node') { const r = D.rels.find(x => x.childTable === v || x.parentTable === v); if (r) { S.sel = r.id; S.edit = false; } }
      else if (a === 'acc' || a === 'rej' || a === 'undo') { const id = S.sel, patch = { decision: a === 'acc' ? 'accepted' : a === 'rej' ? 'rejected' : 'pending' }; if (S.edit && a === 'acc' && $('#cn')) patch.constraintName = $('#cn').value; D.decisions[id] = await api.saveDecision(id, patch); S.edit = false; }
      else if (a === 'edit') { if (S.edit && $('#cn')) D.decisions[S.sel] = await api.saveDecision(S.sel, { constraintName: $('#cn').value }); S.edit = !S.edit; }
      else if (a === 'tab') S.tab = v;
      else if (a === 'filt') { S.filt = v; S.open = -1; }
      else if (a === 'open') S.open = S.open === +v ? -1 : +v;
      else if (a === 'nt') S.nt = v;
      else if (a === 'rtog') { e.preventDefault(); S.rop[v] = !S.rop[v]; }
      else if (a === 'reset') { await api.resetDatasets(); await refresh(); toast('Bundled sample restored'); }
      else if (a === 'copy') { e.preventDefault(); copy(D.reports[+v].content); return; }
      else if (a === 'evref') {
        let p; try { p = JSON.parse(S.ref || $('#refjson').value); } catch (err) { throw new Error('Reference is not valid JSON'); }
        if (!S.refOk) throw new Error('Confirm that the reference is complete and independent');
        await api.setEvaluationReference(Object.assign({ dataset_sha256: D.evaluation.dataset_sha256, complete: true }, p));
      }
      else if (a === 'evclear') { await api.clearEvaluationReference(); }
      else if (a === 'evbuild') {
        if (!S.refSrc.trim()) throw new Error('Describe where the reference comes from');
        if (!S.refOk) throw new Error('Confirm that the reference is complete and independent');
        const rels = D.rels.filter(r => S.refPick[r.id]).map(r => JSON.parse(r.id)).concat(S.refExtra.map(x => [x.c[0], [x.c[1]], x.p[0], [x.p[1]]]));
        await api.setEvaluationReference({ dataset_sha256: D.evaluation.dataset_sha256, complete: true, source: S.refSrc.trim(), relationships: rels });
      }
      else if (a === 'refadd') { const c = $('#refc'), p = $('#refp'); if (!c || !c.value) throw new Error('No columns to choose from'); S.refExtra.push({ c: JSON.parse(c.value), p: JSON.parse(p.value) }); }
      else if (a === 'refrm') S.refExtra.splice(+v, 1);
      else if (a === 'stog') { e.preventDefault(); S.sop[v] = !S.sop[v]; }
      else if (a === 'semf') { S.semF = v; S.semAll = false; }
      else if (a === 'semall') S.semAll = true;
      else if (a === 'wsrm') { D.ws.snap = await api.wsRemove(v); delete S.wsPk[v]; D.ws.reviewRev = -1; }
      else if (a === 'wsdisc') { D.ws.disc = await api.wsDiscover({}); }
      else if (a === 'wsstart') { await wsStart(); }
      else if (a === 'wsd') { const [cand, dcs] = v.split('|'); D.ws.review = await api.wsReviewDecide(cand, dcs, D.ws.review.review_revision); }
      render();
    } catch (err) { toast(err.message); render(); }
  });
  let wTok = 0, evTok = 0;
  document.addEventListener('input', e => {
    const t = e.target;
    if (t.id === 'w') { S.w = +t.value; saveUi(); const k = ++wTok; api.getRelationships(opts()).then(rels => { if (k === wTok) { D.rels = rels; render(); } }).catch(err => toast(err.message)); }
    else if (t.id === 'thr') { S.thr = +t.value; $('#tv').textContent = S.thr.toFixed(2); const k = ++evTok; api.getEvaluation({ threshold: S.thr, weightStatistical: S.w }).then(ev => { if (k === evTok) { D.evaluation = ev; $('#evres').innerHTML = V.evres(ev); } }).catch(err => toast(err.message)); }
    else if (t.id === 'refjson') S.ref = t.value;
    else if (t.id === 'refsrc') S.refSrc = t.value;
  });
  document.addEventListener('change', e => {
    const t = e.target;
    if (t.id === 'file' && t.files[0]) upload(t.files[0]);
    else if (t.id === 'wsfile' && t.files.length) wsAdd(Array.from(t.files));
    else if (t.dataset && t.dataset.pk) S.wsPk[t.dataset.pk] = t.value;
    else if (t.dataset && t.dataset.refpick) S.refPick[t.dataset.refpick] = t.checked;
    else if (t.id === 'refok') S.refOk = t.checked;
  });
  document.addEventListener('dragover', e => { if (e.target.closest('#dz')) { e.preventDefault(); $('#dz').classList.add('over'); } });
  document.addEventListener('dragleave', () => { const z = $('#dz'); if (z) z.classList.remove('over'); });
  document.addEventListener('drop', e => { if (e.target.closest('#dz')) { e.preventDefault(); $('#dz').classList.remove('over'); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); } });
  document.addEventListener('wheel', e => { if (e.target.closest && e.target.closest('#zwrap') && (e.ctrlKey || e.metaKey)) { e.preventDefault(); zoomTo(S.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1)); } }, { passive: false });
  let pan = null;
  document.addEventListener('mousedown', e => { const w = e.target.closest && e.target.closest('#zwrap'); if (!w || e.target.closest('button,[data-act]')) return; pan = { x: e.clientX, y: e.clientY, l: w.scrollLeft, t: w.scrollTop, w }; w.style.cursor = 'grabbing'; });
  document.addEventListener('mousemove', e => { if (pan) { pan.w.scrollLeft = pan.l - (e.clientX - pan.x); pan.w.scrollTop = pan.t - (e.clientY - pan.y); } });
  document.addEventListener('mouseup', () => { if (pan) { pan.w.style.cursor = ''; pan = null; } });
  function route() { window.scrollTo(0,0); const v = location.hash.slice(1); S.view = NAMES.includes(v) ? v : 'home'; render(); }
  addEventListener('hashchange', route);
  SF.ready.then(refresh).then(route).catch(fail);
})();
