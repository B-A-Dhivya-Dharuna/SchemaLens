/* Runtime configuration.
   apiMode 'auto' (default): use the FastAPI backend at baseUrl when it answers, otherwise fall back to the in-browser mock.
   Force a mode with ?api=http or ?api=mock, or set window.SF_CONFIG before this script. */
window.SF = window.SF || {};
SF.config = Object.assign({ apiMode: 'auto', baseUrl: '/api' }, window.SF_CONFIG || {});
(function () {
  const q = new URLSearchParams(location.search).get('api');
  if (q) SF.config.apiMode = q;
})();
