/* MOCK BACKEND (used only when the real backend is unreachable). Stands in for FastAPI plus the SchemaLens engine
   (profiling, statistical evidence, semantic evidence, fusion, anomaly and drift detection).
   It implements the same methods and JSON shapes as httpApi.js. Delete this file when the real backend is live. */
(function () {
  let sd = 7;
  const rnd = () => (sd = sd * 16807 % 2147483647) / 2147483647;
  const ri = (a, b) => a + Math.floor(rnd() * (b - a + 1));
  const mk = (n, f) => Array.from({ length: n }, (_, i) => f(i));
  const wait = v => new Promise(r => setTimeout(() => r(v), 40));

  function sample() {
    sd = 7;
    const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Pune', 'Chennai'], STATUS = ['paid', 'shipped', 'pending', 'returned'];
    return {
      customers: mk(40, i => ({ customer_id: i + 1, email: 'user' + (i + 1) + '@mail.com', city: CITIES[ri(0, 4)], created_at: '2025-0' + ri(1, 9) + '-1' + ri(0, 9) })),
      stores: mk(4, i => ({ store_id: i + 1, name: 'Store ' + (i + 1) })),
      products: mk(15, i => ({ product_id: i + 1, name: 'Product ' + (i + 1), category: ['Home', 'Tech', 'Toys'][ri(0, 2)], price: ri(199, 2999) })),
      orders: mk(120, i => ({ order_id: i + 1, customer_id: ri(1, 40), store_id: ri(1, 6), status: STATUS[ri(0, 3)], ordered_at: '2026-0' + ri(1, 9) + '-0' + ri(1, 9) })),
      order_items: mk(300, i => ({ order_id: ri(1, 120), product_id: ri(1, 17), quantity: i % 75 === 3 ? null : ri(1, 5), unit_price: i % 100 === 7 ? 99999 : ri(199, 2999) }))
    };
  }
  const V2_COLUMNS = { customers: ['customer_id', 'email', 'city', 'phone'], orders: ['order_id', 'customer_id', 'status', 'ordered_at'], order_items: ['order_id', 'product_id', 'quantity', 'unit_price'], products: ['product_id', 'name', 'price'] };
  const V2_RELS = ['orders.customer_id', 'order_items.order_id', 'order_items.product_id'];
  const GROUND_TRUTH = ['orders.customer_id', 'orders.store_id', 'order_items.order_id', 'order_items.product_id'];

  let tables = sample(), cache = null, decisions = {};
  try { decisions = JSON.parse(localStorage.getItem('sf-decisions') || '{}'); } catch (e) {}
  const persist = () => { try { localStorage.setItem('sf-decisions', JSON.stringify(decisions)); } catch (e) {} };

  function profile(rows) {
    return Object.keys(rows[0] || {}).map(name => {
      const v = rows.map(r => r[name]), nn = v.filter(x => x !== null && x !== ''),
        num = nn.length > 0 && nn.every(x => !isNaN(+x)), dt = nn.length > 0 && nn.every(x => /^\d{4}-\d\d-\d\d/.test(x));
      let min, max;
      if (num) { const a = nn.map(Number); min = Math.min(...a); max = Math.max(...a); }
      else { const a = nn.map(String).sort(); min = a[0]; max = a[a.length - 1]; }
      return { name, type: dt ? 'date' : num ? (nn.every(x => Number.isInteger(+x)) ? 'integer' : 'decimal') : 'text', nullCount: v.length - nn.length, rowCount: v.length, distinct: new Set(nn.map(String)).size, min, max, isNumeric: num && !dt };
    });
  }

  function analyze() {
    const prof = {}, pk = {}, cands = [];
    for (const t in tables) {
      prof[t] = profile(tables[t]);
      pk[t] = prof[t].filter(p => p.nullCount === 0 && p.distinct === p.rowCount && /id$/i.test(p.name)).map(p => p.name);
    }
    for (const t in tables) for (const p of prof[t]) {
      if (!/id$/i.test(p.name) || pk[t].includes(p.name)) continue;
      for (const q in tables) {
        if (q === t || !pk[q].includes(p.name)) continue;
        const set = new Set(tables[q].map(r => String(r[p.name]))),
          vals = tables[t].map(r => r[p.name]).filter(x => x !== null && x !== ''),
          miss = vals.filter(x => !set.has(String(x))),
          inc = vals.length ? 1 - miss.length / vals.length : 0, nr = p.nullCount / p.rowCount;
        cands.push({ t, c: p.name, q, inc, orph: miss.length, samples: [...new Set(miss)].slice(0, 5), nr, vals: vals.length,
          stat: Math.round(inc * (1 - nr) * 100) / 100, sem: p.name === q.replace(/s$/, '') + '_id' ? 0.95 : 0.8 });
      }
    }
    cache = { prof, pk, cands };
  }

  function explain(r, f, w) {
    const pct = x => (x * 100).toFixed(1) + '%', strong = r.inc >= 0.98;
    const semNote = r.sem >= 0.9 ? 'The column name equals the singular of the parent table plus _id, a strong naming convention.' : 'The column name matches the parent key but not the table name, so semantic support is moderate.';
    return {
      how: [
        'Name match: “' + r.c + '” in ' + r.t + ' is the primary key name of ' + r.q + '.',
        'Value check: ' + (r.vals - r.orph) + ' of ' + r.vals + ' values (' + pct(r.inc) + ') exist in ' + r.q + '.' + r.c + (r.orph ? ', leaving ' + r.orph + ' orphan value' + (r.orph > 1 ? 's' : '') + '.' : '.'),
        'Key check: ' + r.q + '.' + r.c + ' is unique with no nulls, so each child value points to one parent row.',
        'Semantic check (simulated LLM / RAG): ' + r.sem.toFixed(2) + '. ' + semNote,
        'Fusion: ' + w + '% statistical (' + r.stat.toFixed(2) + ') + ' + (100 - w) + '% semantic (' + r.sem.toFixed(2) + ') = ' + f.toFixed(2) + '.'
      ],
      why: strong
        ? 'Almost every value in ' + r.t + '.' + r.c + ' exists in a unique key of ' + r.q + ' and the name follows the convention, so it behaves like a many-to-one foreign key.'
        : 'The names and meaning point to a foreign key, but ' + r.orph + ' of ' + r.vals + ' values have no parent row, which lowers confidence. Review before accepting.'
    };
  }

  function relationships(w) {
    const wt = w / 100;
    return cache.cands.map(r => {
      const f = Math.round((wt * r.stat + (1 - wt) * r.sem) * 100) / 100;
      return {
        id: r.t + '.' + r.c, childTable: r.t, childColumn: r.c, parentTable: r.q, parentColumn: r.c,
        cardinality: 'many-to-one', optional: r.nr > 0, suggestedConstraintName: 'fk_' + r.t + '_' + r.c,
        statistical: { score: r.stat, valueInclusion: r.inc, orphanCount: r.orph, valueCount: r.vals, nullRate: r.nr, orphanSamples: r.samples },
        semantic: { score: r.sem, rationale: r.sem >= 0.9 ? 'The column name equals the singular of the parent table plus _id, a strong convention.' : 'The column name matches the parent key but not the table name, so semantic support is moderate.' },
        fused: { score: f, weightStatistical: w }, explanation: explain(r, f, w)
      };
    });
  }

  function anomalies() {
    const L = [];
    for (const t in tables) for (const p of cache.prof[t]) {
      if (p.nullCount > 0) L.push({ severity: p.nullCount / p.rowCount > 0.05 ? 'medium' : 'low', type: 'Missing values', location: t + '.' + p.name, message: p.nullCount + ' of ' + p.rowCount + ' values are null', detail: 'Null rate ' + (p.nullCount / p.rowCount * 100).toFixed(1) + '%. Clean or impute before adding NOT NULL.' });
      if (p.isNumeric && !/id$/i.test(p.name)) {
        const a = tables[t].map(r => r[p.name]).filter(x => x !== null && x !== '').map(Number).sort((x, y) => x - y),
          q1 = a[Math.floor(a.length * 0.25)], q3 = a[Math.floor(a.length * 0.75)], hi = q3 + 3 * (q3 - q1), lo = q1 - 3 * (q3 - q1), o = a.filter(x => x > hi || x < lo);
        if (o.length) L.push({ severity: 'medium', type: 'Outliers', location: t + '.' + p.name, message: o.length + ' extreme values', detail: 'Beyond ' + Math.round(hi) + ' (3 x IQR). Examples: ' + o.slice(0, 5).join(', ') });
      }
    }
    cache.cands.filter(r => r.orph > 0).forEach(r => L.push({ severity: r.orph / r.vals > 0.1 ? 'high' : 'medium', type: 'Orphan keys', location: r.t + '.' + r.c, message: r.orph + ' rows point to a missing ' + r.q + ' record', detail: 'Missing key values include: ' + r.samples.join(', ') + '. Fix the data or reject this relationship.' }));
    const o = { high: 0, medium: 1, low: 2 };
    return L.sort((a, b) => o[a.severity] - o[b.severity]).map((a, i) => Object.assign({ id: 'a' + i }, a));
  }

  function drift() {
    const D = [];
    for (const t in tables) {
      const cs = cache.prof[t].map(p => p.name);
      if (!V2_COLUMNS[t]) D.push({ kind: 'added', category: 'table', item: 'Table ' + t, note: cs.length + ' columns' });
      else {
        cs.filter(c => !V2_COLUMNS[t].includes(c)).forEach(c => D.push({ kind: 'added', category: 'column', item: 'Column ' + t + '.' + c, note: 'new in v3' }));
        V2_COLUMNS[t].filter(c => !cs.includes(c)).forEach(c => D.push({ kind: 'removed', category: 'column', item: 'Column ' + t + '.' + c, note: 'dropped in v3' }));
      }
    }
    const cur = cache.cands.map(r => r.t + '.' + r.c);
    cur.filter(k => !V2_RELS.includes(k)).forEach(k => D.push({ kind: 'added', category: 'dependency', item: 'Dependency ' + k, note: 'new relationship' }));
    V2_RELS.filter(k => !cur.includes(k)).forEach(k => D.push({ kind: 'removed', category: 'dependency', item: 'Dependency ' + k, note: 'no longer detected' }));
    return { fromVersion: 'v2', toVersion: 'v3', changes: D, history: [{ version: 'v3', label: 'current', detail: D.length + ' changes' }, { version: 'v2', label: 'added products', detail: '3 dependencies' }, { version: 'v1', label: 'initial upload', detail: 'baseline' }] };
  }

  function sqlText(w) {
    const L = ['-- SchemaLens output, PostgreSQL'];
    for (const t in tables) cache.pk[t].slice(0, 1).forEach(c => L.push('ALTER TABLE ' + t + ' ADD PRIMARY KEY (' + c + ');'));
    L.push('');
    relationships(w).forEach(r => {
      const d = decisions[r.id] || {}, st = d.decision || 'pending', nm = d.constraintName || r.suggestedConstraintName;
      L.push(st === 'rejected' ? '-- rejected: ' + r.id + ' -> ' + r.parentTable
        : 'ALTER TABLE ' + r.childTable + ' ADD CONSTRAINT ' + nm + '\n  FOREIGN KEY (' + r.childColumn + ') REFERENCES ' + r.parentTable + ' (' + r.parentColumn + ');  -- ' + r.fused.score.toFixed(2) + (st === 'pending' ? ', pending' : ''));
    });
    return L.join('\n');
  }

  function csv(x) {
    const R = []; let r = [], f = '', q = false;
    for (let i = 0; i < x.length; i++) {
      const c = x[i];
      if (q) { if (c === '"') { if (x[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c; }
      else if (c === '"') q = true; else if (c === ',') { r.push(f); f = ''; }
      else if (c === '\n') { r.push(f); R.push(r); r = []; f = ''; } else if (c !== '\r') f += c;
    }
    if (f || r.length) { r.push(f); R.push(r); }
    return R;
  }

  analyze();
  const NEEDS_BACKEND = () => Promise.reject(new Error('This feature needs the SchemaLens backend. Start it and reload.'));
  SF.mockApi = {
    getSemantic: () => wait(null),
    getReview: () => wait({ status: 'Passed', enforced: [], pending: [], rejected: [] }),
    setEvaluationReference: NEEDS_BACKEND, clearEvaluationReference: NEEDS_BACKEND,
    wsGet: NEEDS_BACKEND, wsAdd: NEEDS_BACKEND, wsRemove: NEEDS_BACKEND, wsDiscover: NEEDS_BACKEND, wsReviewStart: NEEDS_BACKEND, wsReviewGet: NEEDS_BACKEND, wsReviewDecide: NEEDS_BACKEND,
    listTables: () => wait(Object.keys(tables).map(n => ({ name: n, rowCount: tables[n].length, columns: cache.prof[n].map(p => Object.assign({ isPrimaryKey: cache.pk[n].includes(p.name) }, p)), preview: tables[n].slice(0, 5) }))),
    uploadDataset: file => new Promise((resolve, reject) => {
      const rd = new FileReader();
      rd.onload = () => {
        const R = csv(String(rd.result)).filter(x => x.length > 1);
        if (R.length < 2) return reject(new Error('No rows found in ' + file.name));
        const hd = R[0].map(x => x.trim()), name = file.name.replace(/\.[^.]+$/, '').replace(/\W+/g, '_').toLowerCase();
        tables[name] = R.slice(1, 5001).map(r => { const o = {}; hd.forEach((c, i) => { let v = r[i] === undefined || r[i].trim() === '' ? null : r[i]; if (v !== null && !isNaN(+v)) v = +v; o[c] = v; }); return o; });
        analyze(); resolve({ name, rowCount: tables[name].length });
      };
      rd.onerror = () => reject(new Error('Could not read file'));
      rd.readAsText(file);
    }),
    resetDatasets: () => { tables = sample(); analyze(); return wait({ ok: true }); },
    getRelationships: ({ weightStatistical }) => wait(relationships(weightStatistical)),
    getAnomalies: () => wait(anomalies()),
    getDrift: () => wait(drift()),
    getDecisions: () => wait(JSON.parse(JSON.stringify(decisions))),
    saveDecision: (id, patch) => { decisions[id] = Object.assign({ decision: 'pending' }, decisions[id], patch); persist(); return wait(decisions[id]); },
    getSql: ({ weightStatistical }) => wait({ sql: sqlText(weightStatistical), status: 'Passed' }),
    getEvaluation({ threshold, weightStatistical }) {
      const rels = relationships(weightStatistical),
        pred = rels.filter(r => { const d = (decisions[r.id] || {}).decision; return d === 'accepted' || (d !== 'rejected' && r.fused.score >= threshold); }).map(r => r.id),
        tp = pred.filter(k => GROUND_TRUTH.includes(k)).length, precision = pred.length ? tp / pred.length : null, recall = tp / GROUND_TRUTH.length,
        f1 = precision && recall ? 2 * precision * recall / (precision + recall) : 0;
      return wait({ threshold, precision, recall, f1, rows: rels.map(r => { const p = pred.includes(r.id), g = GROUND_TRUTH.includes(r.id); return { id: r.id, predicted: p, groundTruth: g, result: p && g ? 'true positive' : p ? 'false positive' : g ? 'missed' : 'correct skip' }; }) });
    },
    getReports({ weightStatistical }) {
      const rels = relationships(weightStatistical), an = anomalies(), dr = drift();
      return wait([
        { id: 'sql', title: 'SQL schema', description: 'Primary and foreign key statements', content: sqlText(weightStatistical) },
        { id: 'evidence', title: 'Evidence report', description: 'Evidence and reasoning per candidate, as JSON', content: JSON.stringify(rels.map(r => ({ relationship: r.id + ' -> ' + r.parentTable, statistical: r.statistical.score, semantic: r.semantic.score, fused: r.fused.score, decision: (decisions[r.id] || {}).decision || 'pending', how: r.explanation.how, why: r.explanation.why })), null, 2) },
        { id: 'anomalies', title: 'Anomaly report', description: 'Findings by severity', content: an.map(a => '[' + a.severity.toUpperCase() + '] ' + a.location + ': ' + a.message).join('\n') || 'No anomalies' },
        { id: 'drift', title: 'Drift report', description: 'Changes between v2 and v3', content: dr.changes.map(d => d.kind + ': ' + d.item + ' (' + d.note + ')').join('\n') }
      ]);
    }
  };
})();
