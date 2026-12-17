/* Hover / focus details for schema diagram elements: [data-tt="t:<table>"] or [data-tt="r:<relationshipId>"]. */
(function () {
  const { $, h, pill } = SF.u, D = SF.data, V = () => SF.views;
  const cols = r => r.childColumns || [r.childColumn];
  function html(k) {
    if (k.slice(0, 2) === 'r:') {
      const r = D.rels.find(x => x.id === k.slice(2)); if (!r) return '';
      return '<div><b class="mono">' + h(V().relName(r)) + '</b><div class="metric"><span>Cardinality</span><b>N : 1 · ' + (r.optional ? 'optional' : 'required') + '</b></div><div class="metric"><span>' + (r.fused.score == null ? 'Review status' : 'Confidence') + '</span>' + (r.fused.score == null ? '<b>' + V().dec(r.id) + '</b>' : pill(r.fused.score)) + '</div>' + (r.fused.score == null ? '' : '<div class="metric"><span>Status</span><b>' + V().dec(r.id) + '</b></div>') + '</div>' + V().explain(r);
    }
    const t = D.tables.find(x => x.name === k.slice(2)); if (!t) return '';
    const rs = D.rels.filter(r => r.childTable === t.name || r.parentTable === t.name), real = SF.config.apiMode === 'http';
    const fk = c => D.rels.some(r => (!real || V().dec(r.id) === 'accepted') && r.childTable === t.name && cols(r).includes(c));
    return '<div><b class="mono">' + h(t.name) + '</b> <span class="sub">' + t.rowCount + ' rows · ' + t.columns.length + ' columns</span>' +
      t.columns.slice(0, 8).map(c => '<div class="metric"><span class="mono">' + h(c.name) + (c.isPrimaryKey ? ' · PK' : fk(c.name) ? ' · FK' : '') + '</span><span>' + c.type + (c.nullCount ? ' · ' + c.nullCount + ' null' : '') + '</span></div>').join('') +
      (rs.length ? '<h3 style="margin-top:8px">Relationships and why they exist</h3>' + rs.map(r => '<div style="margin-top:6px"><div class="metric"><span>' + (r.childTable === t.name ? '→ ' + h(r.parentTable) : '← ' + h(r.childTable)) + ' <span class="mono">(' + h(r.childColumn) + ')</span></span>' + (r.fused.score == null ? '<b>' + V().dec(r.id) + '</b>' : pill(r.fused.score)) + '</div><p class="sub" style="margin:0;font-size:12.5px">' + h(r.explanation.why) + '</p></div>').join('') : '') + '</div>';
  }
  function show(el) {
    const b = $('#tt'); b.innerHTML = html(el.getAttribute('data-tt')); b.classList.add('show');
    const r = el.getBoundingClientRect(), w = b.offsetWidth, hh = b.offsetHeight; let x = r.left + r.width / 2 - w / 2, y = r.bottom + 10;
    x = Math.max(8, Math.min(x, innerWidth - w - 8)); if (y + hh > innerHeight - 8) y = Math.max(8, r.top - hh - 10);
    b.style.left = x + 'px'; b.style.top = y + 'px';
  }
  function hide() { const b = $('#tt'); if (b) b.classList.remove('show'); }
  document.addEventListener('mouseover', e => { const el = e.target.closest('[data-tt]'); if (el) show(el); });
  document.addEventListener('mouseout', e => { if (e.target.closest('[data-tt]')) hide(); });
  document.addEventListener('focusin', e => { const el = e.target.closest('[data-tt]'); if (el) show(el); });
  document.addEventListener('focusout', hide);
  SF.tooltip = { hide };
})();
