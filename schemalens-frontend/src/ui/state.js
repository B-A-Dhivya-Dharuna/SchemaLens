/* Shared helpers, UI state (S) and fetched data (D). The UI never computes domain data itself. */
(function () {
  const h = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const band = c => c == null ? 'info' : c >= 0.8 ? 'ok' : c >= 0.5 ? 'mid' : 'low';
  SF.u = {
    $: s => document.querySelector(s), h, band,
    pill: c => '<span class="pill ' + band(c) + '" style="position:static">' + (c == null ? '—' : c.toFixed(2)) + '</span>',
    head: (t, s) => '<div><h1>' + t + '</h1><p class="sub">' + s + '</p></div>'
  };
  SF.S = { view: 'home', sel: null, w: 60, thr: 0.8, tab: 'orders', filt: 'all', open: -1, rop: {}, nt: 'crow', edit: false, wsPk: {}, ref: '', refPick: {}, refExtra: [], refSrc: '', refOk: false, sop: {}, semF: 'all', semAll: false, zoom: 1 };
  SF.data = { tables: [], rels: [], anoms: [], drift: { changes: [], history: [] }, decisions: {}, sem: null, sql: '', sqlStatus: '', reports: [], evaluation: null, review: null, ws: { snap: null, review: null, disc: null, reviewRev: -1 } };
})();
