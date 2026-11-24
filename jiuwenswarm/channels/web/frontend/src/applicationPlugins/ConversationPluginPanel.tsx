import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { conversationPanelCapabilities } from './conversationPanelCapabilities';

const POLICY = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
  + "img-src data:; base-uri 'none'; form-action 'none'; navigate-to 'none'";

export function ConversationPluginPanel({ packageId, title, sessionId, onClose }: {
  packageId: string;
  title: string;
  sessionId: string;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [panel, setPanel] = useState<{ document: string; capabilities: string[] } | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const lifetime = useRef<AbortController | null>(null);
  const port = useRef<MessagePort | null>(null);
  const loaded = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    const query = new URLSearchParams({ package: packageId });
    void fetch(`/api/conversation-panel/document?${query}`, {
      credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
    }).then(async response => {
      if (!response.ok) throw new Error('Panel unavailable');
      const value = await response.json();
      if (typeof value.document !== 'string' || !Array.isArray(value.capabilities)) throw new Error('Invalid panel');
      if (!controller.signal.aborted) setPanel(value);
    }).catch(() => {
      if (!controller.signal.aborted) setUnavailable(true);
    });
    return () => {
      controller.abort();
      port.current?.close();
    };
  }, [packageId]);

  function connect(frame: HTMLIFrameElement) {
    port.current?.close();
    const signal = lifetime.current?.signal;
    if (loaded.current || !panel || !signal || signal.aborted || !frame.contentWindow) return;
    loaded.current = true;
    const channel = new MessageChannel();
    port.current = channel.port1;
    let pending = false;
    channel.port1.onmessage = async ({ data }) => {
      if (signal.aborted || pending || !panel.capabilities.includes(data?.type)) return;
      const invoke = conversationPanelCapabilities.get(data.type);
      if (!invoke) return;
      pending = true;
      try {
        const result = await invoke({ packageId, sessionId, signal });
        if (!signal.aborted) channel.port1.postMessage(result);
      } finally {
        pending = false;
      }
    };
    // The sandbox has an opaque origin. Transfer the port only to the first
    // document load, then close it if the frame navigates.
    frame.contentWindow.postMessage({
      type: 'conversation-panel.connect', locale: i18n.resolvedLanguage ?? i18n.language,
      capabilities: panel.capabilities,
    }, '*', [channel.port2]);
  }

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label={title}>
      <div className="flex items-center justify-between border-b px-4 py-2 text-sm">
        <span>{title}</span>
        <button type="button" onClick={onClose}>{t('conversationPluginPanel.back')}</button>
      </div>
      {panel ? (
        <iframe
          title={title}
          className="min-h-0 w-full flex-1 border-0"
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          srcDoc={`<!doctype html><meta http-equiv="Content-Security-Policy" content="${POLICY}">${panel.document}`}
          onLoad={event => connect(event.currentTarget)}
        />
      ) : <p className="px-4 py-3 text-sm" role="status">{t(unavailable
        ? 'conversationPluginPanel.unavailable' : 'conversationPluginPanel.loading')}</p>}
    </section>
  );
}
