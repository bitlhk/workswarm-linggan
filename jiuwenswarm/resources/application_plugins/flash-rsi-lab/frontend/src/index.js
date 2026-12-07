import { createLabApi } from './flashLabApi.js';
import { createLabApp } from './flashLabApp.js';
import { createWsBridge } from './flashLabBridge.js';
import { rubricRows, capabilityNotes, viewModel } from './flashLabPresentation.js';
export { createLabApp, createWsBridge };
export { collectDraft } from './flashLabForm.js';
export { createEventPoller } from './flashLabPolling.js';

export function createPage(bridge) {
  const api = createLabApi(bridge);
  return { async load() {
    const [meta,bootstrap] = await Promise.all([api.meta(),api.bootstrap()]);
    return { title:'FinRSI', plugin:meta.plugin??null, readiness:bootstrap.readiness??meta.readiness??null, catalog:bootstrap.catalog??null, notes:capabilityNotes(bootstrap.catalog,bootstrap.capabilities) };
  }, rubric:rubricRows, result:viewModel };
}
export function boot(window) {
  let app;
  const bridge = createWsBridge({ window, onState:(text,kind)=>app?.hostState(text,kind) });
  app = createLabApp({ window, root:window.document.getElementById('flash-rsi-lab'), api:createLabApi(bridge.call) });
  const destroy=app.destroy;
  app.destroy=()=>{destroy();bridge.close();};
  window.addEventListener('pagehide',()=>bridge.close(),{once:true});
  app.ready=app.start();
  return app;
}
if (typeof window !== 'undefined' && window.document.getElementById('flash-rsi-lab')) boot(window);
