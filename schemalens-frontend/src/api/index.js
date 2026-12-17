/* The single seam between UI and data. The UI only ever calls SF.api.*
   SF.ready resolves once the implementation (real backend or mock) has been chosen. */
SF.api = new Proxy({}, { get: (_, k) => (...a) => SF.impl[k](...a) });
SF.ready = (async () => {
  let mode = SF.config.apiMode;
  if (mode === 'auto') {
    try { const r = await fetch(SF.config.baseUrl + '/review', { cache: 'no-store' }); mode = r.ok ? 'http' : 'mock'; } catch (e) { mode = 'mock'; }
  }
  SF.config.apiMode = mode;
  SF.impl = mode === 'http' ? SF.httpApi : SF.mockApi;
})();
