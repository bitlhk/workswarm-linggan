import { initialRunState, applyEvent } from './flashLabState.js';

const terminal = new Set(['run.completed', 'run.failed', 'run.terminated']);
export function createEventPoller({ api, runId, initial = initialRunState(), onUpdate, onError = () => {}, delay = 1500, setTimer = setTimeout, clearTimer = clearTimeout }) {
  let state = initial, stopped = false, done = false, timer = null, inFlight = null;
  async function tick() {
    if (stopped || done) return;
    try {
      let page, pages = 0;
      do {
        page = await api.events(runId, state.lastSeq, 200);
        if (stopped) return;
        if (page.success === false) throw new Error(`${page.code}: ${page.error}`);
        const previous = state.lastSeq;
        for (const event of page.events ?? []) { state = applyEvent(state, event); if (state.gap) break; }
        if (state.gap || (page.has_more && state.lastSeq === previous)) throw new Error('事件前缀存在缺口，保留最后连续 seq 并重试。');
        pages++;
      } while (page.has_more && pages < 20);
      const detail = await api.run(runId);
      if (stopped) return;
      if (detail.success === false) throw new Error(`${detail.code}: ${detail.error}`);
      done = !page.has_more && (state.events.some(event => terminal.has(event.type)) || (Array.isArray(detail.missing) && !detail.missing.includes('final')));
      onUpdate({ state, detail, incompleteTail: page.incomplete_tail, hasMore: page.has_more });
    } catch (error) { if (!stopped) onError(error); }
    if (!stopped && !done) timer = setTimer(() => { timer = null; inFlight = tick(); return inFlight; }, delay);
  }
  return {
    start() { if (stopped || done) return Promise.resolve(); if (!inFlight) inFlight = tick(); return inFlight; },
    stop() { stopped = true; if (timer !== null) clearTimer(timer); timer = null; },
    state: () => state,
  };
}
