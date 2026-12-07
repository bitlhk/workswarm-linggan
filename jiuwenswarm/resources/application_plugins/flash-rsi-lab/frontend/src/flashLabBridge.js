// Gateway frame protocol adapted from the Huawei CO-RSI Lab host bridge.
// Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
// See ../NOTICE.md and the bundled upstream license.
export function createWsBridge({ window, WebSocket = window.WebSocket, onState = () => {}, timeout = 120000, connectTimeout = 8000 }) {
  let socket = null;
  let connecting = null;
  let sequence = 0;
  let disposed = false;
  const pending = new Map();
  const fail = message => {
    for (const request of pending.values()) { window.clearTimeout(request.timer); request.reject(new Error(message)); }
    pending.clear();
  };
  function connect() {
    if (disposed) return Promise.reject(new Error('宿主连接已关闭。'));
    if (socket?.readyState === 1) return Promise.resolve();
    if (connecting) return connecting;
    const page = new URL(window.location.href);
    if (!['http:', 'https:'].includes(page.protocol)) return Promise.reject(new Error('请通过 WorkSwarm 同源页面打开 FinRSI。'));
    const url = new URL('/ws', page); url.protocol = page.protocol === 'https:' ? 'wss:' : 'ws:';
    let resolveConnect, rejectConnect;
    connecting = new Promise((resolve, reject) => { resolveConnect = resolve; rejectConnect = reject; });
    const promise = connecting;
    let next;
    try { next = new WebSocket(url.href); } catch (error) { connecting = null; rejectConnect(error); return promise; }
    socket = next;
    onState('连接宿主…', 'idle');
    const timer = window.setTimeout(() => { rejectConnect(new Error('宿主连接超时。')); next.close(); }, connectTimeout);
    next.addEventListener('open', () => {
      if (socket !== next || disposed) return;
      window.clearTimeout(timer); connecting = null; onState('宿主就绪', 'ok'); resolveConnect();
    });
    next.addEventListener('message', event => {
      if (socket !== next) return;
      let frame; try { frame = JSON.parse(event.data); } catch { return; }
      if (frame?.type !== 'res' || !pending.has(frame.id)) return;
      const request = pending.get(frame.id); pending.delete(frame.id); window.clearTimeout(request.timer);
      if (frame.ok === true) request.resolve(frame.payload ?? {});
      else request.reject(Object.assign(new Error(frame.error || '宿主请求失败。'), { code: frame.code }));
    });
    next.addEventListener('close', () => {
      window.clearTimeout(timer);
      if (socket !== next) return;
      socket = null; connecting = null; rejectConnect(new Error('宿主连接已断开。'));
      fail('宿主连接已断开。'); onState('宿主断开 · 下次读取将重连', 'bad');
    });
    next.addEventListener('error', () => { if (socket === next) onState('宿主连接异常', 'warn'); });
    return promise;
  }
  async function call({ rpc, params = {} }) {
    if (!['plugin.flash_rsi_lab.meta', 'plugin.flash_rsi_lab.http'].includes(rpc)) throw new Error('拒绝非 FinRSI RPC。');
    await connect();
    return new Promise((resolve, reject) => {
      const id = `flash-lab-${++sequence}`;
      const timer = window.setTimeout(() => { pending.delete(id); reject(new Error('宿主请求超时。请读取状态核对，勿自动重复写入。')); }, timeout);
      pending.set(id, { resolve, reject, timer });
      try { socket.send(JSON.stringify({ type: 'req', id, method: rpc, params })); }
      catch (error) { window.clearTimeout(timer); pending.delete(id); reject(error); }
    });
  }
  return { call, connect, close() { disposed = true; fail('宿主连接已关闭。'); socket?.close(); } };
}
