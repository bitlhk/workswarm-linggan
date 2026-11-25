import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import './UagAuditPanel.css';

type Outcome = 'released' | 'denied' | 'failed';
type Receipt = {
  callId: string;
  traceId: string;
  appId: string;
  appName: string;
  resourceName: string;
  toolName: string;
  outcome: Outcome;
  phase?: string | null;
  reasonCode?: string | null;
  occurredAt: string;
  durationMs: number;
};

export function useUagAuditEnabled(active: boolean) {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    void fetch('/api/uag/audit/config', { cache: 'no-store', signal: controller.signal })
      .then(async response => response.ok && (await response.json()).enabled === true)
      .then(value => { if (!controller.signal.aborted) setEnabled(value); })
      .catch(() => { if (!controller.signal.aborted) setEnabled(false); });
    return () => controller.abort();
  }, [active]);
  return active && enabled;
}

function isReceipt(value: unknown): value is Receipt {
  if (typeof value !== 'object' || value === null) return false;
  const row = value as Partial<Receipt>;
  return Boolean(typeof row.callId === 'string' && row.callId && typeof row.appId === 'string' && row.appId &&
    typeof row.appName === 'string' && typeof row.resourceName === 'string' && typeof row.toolName === 'string' &&
    typeof row.traceId === 'string' && typeof row.occurredAt === 'string' && typeof row.durationMs === 'number' &&
    (row.phase == null || typeof row.phase === 'string') && (row.reasonCode == null || typeof row.reasonCode === 'string') &&
    (row.outcome === 'released' || row.outcome === 'denied' || row.outcome === 'failed'));
}

export function UagAuditPanel({ sessionId, onClose }: { sessionId: string; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const [rows, setRows] = useState<Receipt[]>([]);
  const [status, setStatus] = useState<'loading' | 'empty' | 'unavailable'>('loading');
  const [selectedApp, setSelectedApp] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const query = new URLSearchParams({ session: sessionId });
    let timer: ReturnType<typeof setTimeout>;
    async function readReceipts() {
      try {
        const response = await fetch(`/api/uag/audit/receipts?${query}`, { cache: 'no-store', signal });
        if (!response.ok) throw new Error('Audit unavailable');
        const { rows: receipts } = await response.json();
        if (!Array.isArray(receipts)) throw new Error('Invalid audit receipts');
        if (!signal.aborted) {
          setRows(receipts.filter(isReceipt));
          setStatus('empty');
        }
      } catch {
        if (!signal.aborted) {
          setRows([]);
          setStatus('unavailable');
        }
      } finally {
        if (!signal.aborted) timer = setTimeout(() => void readReceipts(), 3500);
      }
    }
    void readReceipts();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [sessionId]);

  const applications = new Map<string, { name: string; count: number }>();
  for (const row of rows) {
    applications.set(row.appId, { name: row.appName, count: (applications.get(row.appId)?.count ?? 0) + 1 });
  }
  const filter = applications.has(selectedApp) ? selectedApp : '';
  const visible = filter ? rows.filter(row => row.appId === filter) : rows;
  const counts = { released: 0, denied: 0, failed: 0 };
  for (const row of visible) counts[row.outcome] += 1;

  return (
    <section className="uag-audit-panel" data-testid="tool-panel-uag-audit" aria-label={t('uagAudit.title')}>
      <header className="uag-audit-header">
        <div className="uag-audit-title">
          <h2>{t('uagAudit.title')}</h2>
          <button type="button" className="ml-auto rounded px-2 py-1 text-sm" data-testid="tool-panel-uag-audit-back" onClick={onClose}>
            {t('uagAudit.back')}
          </button>
        </div>
        {applications.size > 0 && (
          <div className="uag-audit-apps" role="group" aria-label={t('uagAudit.filter')}>
            <button type="button" data-testid="tool-panel-uag-audit-filter-all" aria-pressed={!filter} onClick={() => setSelectedApp('')}>
              {t('uagAudit.all')} {rows.length}
            </button>
            {[...applications].map(([id, app]) => (
              <button key={id} type="button" data-testid="tool-panel-uag-audit-filter-app" data-variant={id} title={id} aria-pressed={filter === id} onClick={() => setSelectedApp(id)}>
                {app.name} {app.count}
              </button>
            ))}
          </div>
        )}
        {visible.length > 0 && (
          <div className="uag-audit-summary">
            {(['released', 'denied', 'failed'] as const).map(outcome => (
              <span key={outcome} data-outcome={outcome}>{t(`uagAudit.count.${outcome}`, { count: counts[outcome] })}</span>
            ))}
          </div>
        )}
      </header>
      <div className="uag-audit-list">
        {visible.length === 0 && <p className="uag-audit-empty" data-testid="tool-panel-uag-audit-status" data-variant={status} role="status">{t(`uagAudit.${status}`)}</p>}
        {visible.map(row => {
          const released = row.outcome === 'released';
          const appColor = [...row.appId].reduce((hash, char) => (hash * 31 + char.charCodeAt(0)) % 4, 0);
          const time = new Date(row.occurredAt);
          const receiptFields = [['callId', row.callId], ['traceId', row.traceId], ['appId', row.appId],
            ['phase', row.phase], ['reason', row.reasonCode]];
          return (
            <article key={row.callId} data-testid="tool-panel-uag-audit-receipt" data-call-id={row.callId} data-outcome={row.outcome} className="uag-audit-card">
              <details className={`uag-audit-details${released ? ' uag-audit-compact' : ''}`}>
                <summary data-testid="tool-panel-uag-audit-receipt-details">
                  <span className="uag-audit-app" data-app-color={appColor} title={row.appId}>
                    <i className="uag-audit-app-dot" />{row.appName}
                  </span>
                  <span className="uag-audit-compact-operation" title={row.toolName}>{row.resourceName} · {row.toolName}</span>
                  <span className="uag-audit-outcome">{t(`uagAudit.outcome.${row.outcome}`)}</span>
                </summary>
                <div className="uag-audit-compact-receipt">
                  <p className="uag-audit-meta">
                    {Number.isFinite(time.getTime()) && time.toLocaleTimeString(i18n.language)}
                    {' · '}{t('uagAudit.duration', { duration: row.durationMs })}
                  </p>
                  <dl>
                    {receiptFields.filter(([, value]) => value).map(([name, value]) => (
                      <div key={name} className="contents"><dt>{t(`uagAudit.${name}`)}</dt><dd><code>{value}</code></dd></div>
                    ))}
                  </dl>
                </div>
              </details>
              {!released && row.reasonCode && <p className="uag-audit-reason">{row.reasonCode}</p>}
            </article>
          );
        })}
      </div>
    </section>
  );
}
