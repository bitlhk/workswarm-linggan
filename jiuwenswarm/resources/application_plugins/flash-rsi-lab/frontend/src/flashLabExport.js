// Desktop dual-shell (Electron + PyWebView) export helper with Web <a download> fallback.

const CHUNK_BYTES = 192 * 1024;

function safeRead(fn) {
  try {
    return fn();
  } catch {
    return null;
  }
}

export function bytesToBase64(bytes, win = globalThis) {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes ?? []);
  if (typeof win?.btoa === 'function') {
    let binary = '';
    const sliceSize = 0x8000;
    for (let i = 0; i < arr.length; i += sliceSize) {
      const slice = arr.subarray(i, Math.min(i + sliceSize, arr.length));
      binary += String.fromCharCode(...slice);
    }
    return win.btoa(binary);
  }
  if (typeof Buffer !== 'undefined') {
    return Buffer.from(arr).toString('base64');
  }
  throw new Error('当前环境缺少 Base64 编码能力。');
}

function resolveDesktopBridges(win) {
  const electron = safeRead(() => win?.parent?.jiuwenDesktop) || safeRead(() => win?.jiuwenDesktop) || null;
  const pywebview = safeRead(() => win?.parent?.pywebview?.api) || safeRead(() => win?.pywebview?.api) || null;
  return { electron, pywebview };
}

function isHtmlArtifact(filename, mediaType) {
  const name = String(filename || '');
  const mime = String(mediaType || '').toLowerCase();
  return /\.html?$/i.test(name) || mime.includes('text/html');
}

function normalizeBlobMimeType(filename, mediaType) {
  const name = String(filename || '');
  const raw = String(mediaType || '').split(';')[0].trim().toLowerCase();
  if (/\.zip$/i.test(name) || raw === 'application/x-zip-compressed' || raw === 'application/zip') {
    return 'application/zip';
  }
  return raw || 'application/octet-stream';
}

function normalizeDesktopResult(res, method) {
  if (typeof res === 'boolean') return { ok: res, cancelled: false, method };
  const cancelled = Boolean(res?.cancelled);
  const ok = !cancelled && res?.ok !== false;
  return { ok, cancelled, method };
}

async function saveViaBlobTransfer({ bytes, filename, mediaType, win, begin, append, finish, abort, method }) {
  const started = await begin(filename, mediaType || 'application/octet-stream', bytes.byteLength);
  if (started?.cancelled) return { ok: false, cancelled: true, method };
  if (!started?.ok || !started?.transfer_id) {
    throw new Error('桌面端保存初始化失败。');
  }
  const transferId = started.transfer_id;
  try {
    for (let offset = 0; offset < bytes.byteLength; offset += CHUNK_BYTES) {
      const chunk = bytes.subarray(offset, Math.min(offset + CHUNK_BYTES, bytes.byteLength));
      const appended = await append(transferId, bytesToBase64(chunk, win));
      if (appended === false) throw new Error('桌面端分片写入失败。');
    }
    const finished = await finish(transferId);
    return { ok: finished?.ok !== false && !finished?.cancelled, cancelled: Boolean(finished?.cancelled), method };
  } catch (error) {
    try { await abort?.(transferId); } catch { /* Best-effort abort. */ }
    throw error;
  }
}

export async function saveExportArtifact({ window: win, doc, bytes, filename, mediaType }) {
  const payload = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes ?? []);
  const { electron, pywebview } = resolveDesktopBridges(win);

  if (isHtmlArtifact(filename, mediaType)) {
    const mime = mediaType || 'text/html;charset=utf-8';
    const dataUrl = `data:${mime};base64,${bytesToBase64(payload, win)}`;
    if (typeof electron?.downloadFile === 'function') {
      const res = await electron.downloadFile(dataUrl, filename);
      return normalizeDesktopResult(res, 'electron.downloadFile');
    }
    if (typeof pywebview?.download_file === 'function') {
      const res = await pywebview.download_file(dataUrl, filename);
      return normalizeDesktopResult(res, 'pywebview.download_file');
    }
  } else {
    const normalizedMime = normalizeBlobMimeType(filename, mediaType);
    if (
      typeof electron?.beginBlobSave === 'function'
      && typeof electron?.appendBlobSave === 'function'
      && typeof electron?.finishBlobSave === 'function'
    ) {
      return saveViaBlobTransfer({
        bytes: payload,
        filename,
        mediaType: normalizedMime,
        win,
        begin: electron.beginBlobSave.bind(electron),
        append: electron.appendBlobSave.bind(electron),
        finish: electron.finishBlobSave.bind(electron),
        abort: electron.abortBlobSave?.bind(electron),
        method: 'electron.beginBlobSave',
      });
    }
    if (
      typeof pywebview?.begin_blob_save === 'function'
      && typeof pywebview?.append_blob_save === 'function'
      && typeof pywebview?.finish_blob_save === 'function'
    ) {
      return saveViaBlobTransfer({
        bytes: payload,
        filename,
        mediaType: normalizedMime,
        win,
        begin: pywebview.begin_blob_save.bind(pywebview),
        append: pywebview.append_blob_save.bind(pywebview),
        finish: pywebview.finish_blob_save.bind(pywebview),
        abort: pywebview.abort_blob_save?.bind(pywebview),
        method: 'pywebview.begin_blob_save',
      });
    }
  }

  const documentRef = doc || win.document;
  const url = win.URL.createObjectURL(new win.Blob([payload], { type: mediaType || 'application/octet-stream' }));
  const link = documentRef.createElement('a');
  link.href = url;
  link.download = filename;
  documentRef.body.append(link);
  link.click();
  link.remove();
  win.setTimeout(() => win.URL.revokeObjectURL(url), 1000);
  return { ok: true, cancelled: false, method: 'web.anchor' };
}
