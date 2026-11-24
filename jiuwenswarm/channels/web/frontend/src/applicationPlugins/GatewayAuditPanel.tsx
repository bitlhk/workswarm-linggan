import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowLeft, Check, ChevronRight, ShieldAlert, ShieldCheck, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import './GatewayAuditPanel.css';

/** The authenticated UAG reader should supply only this display projection. */
export interface GatewayAuditRow {
  callId: string;
  traceId?: string;
  appName: string;
  resourceName: string;
  toolName: string;
  occurredAt: string;
  outcome: 'released' | 'denied' | 'failed';
  reasonCode?: string;
  durationMs?: number;
}

const outcomeIcon = { released: Check, denied: ShieldAlert, failed: TriangleAlert };
const reasonLabel: Partial<Record<string, string>> = {
  ORGANIZATION_USE_REQUIRED: 'permission',
  WORKSWARM_APPLICATION_MISMATCH: 'mismatch',
  LINGGAN_SESSION_INVALID: 'expired',
  CONTROL_UNAVAILABLE: 'unverified',
};
const appLabels: Partial<Record<string, string>> = {
  'uag-uat-wealth': 'wealth',
  'uag-uat-loan': 'loan',
};

function appColor(name: string) {
  if (name === 'uag-uat-wealth') return 0;
  if (name === 'uag-uat-loan') return 1;
  return Array.from(name).reduce((hash, char) => (hash * 31 + char.charCodeAt(0)) % 4, 0);
}

const NO_ROWS: readonly GatewayAuditRow[] = [];
const dateOptions: Intl.DateTimeFormatOptions = { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' };

export function GatewayAuditPanel({
  rows,
  sessionId,
  onClose,
}: {
  rows?: readonly GatewayAuditRow[];
  sessionId?: string;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const displayTime = (value: string) => {
    const time = Date.parse(value);
    return Number.isFinite(time)
      ? new Intl.DateTimeFormat(i18n.language, dateOptions).format(time)
      : t('gatewayAudit.unknownTime');
  };
  const appLabel = (name: string) => appLabels[name] ? t('gatewayAudit.' + appLabels[name]) : name;
  const [liveRows, setLiveRows] = useState(NO_ROWS);
  const [status, setStatus] = useState<'empty' | 'unavailable' | 'notConfigured'>('empty');
  const [selectedApp, setSelectedApp] = useState<string | null>(null);
  useEffect(() => {
    if (rows || !sessionId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const response = await fetch(`/api/workswarm-uat/audit?session=${encodeURIComponent(sessionId)}`, {
          credentials: 'same-origin',
          cache: 'no-store',
          signal: controller.signal,
        });
        const data = await response.json();
        if (!response.ok) {
          if (data.code !== 'AUDIT_NOT_CONFIGURED') throw new Error('Audit unavailable');
          setLiveRows(NO_ROWS);
          setStatus('notConfigured');
          return;
        }
        if (!Array.isArray(data.rows)) throw new Error('Invalid gateway audit response');
        setLiveRows(data.rows);
        setStatus('empty');
      } catch {
        if (!controller.signal.aborted) {
          setLiveRows(NO_ROWS);
          setStatus('unavailable');
        }
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 3500);
      }
    };
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [rows, sessionId]);
  const allRows = rows ?? liveRows;
  const appCounts = new Map<string, number>();
  for (const row of allRows) appCounts.set(row.appName, (appCounts.get(row.appName) ?? 0) + 1);
  const activeApp = selectedApp && appCounts.has(selectedApp) ? selectedApp : null;
  const visibleRows = activeApp ? allRows.filter((row) => row.appName === activeApp) : allRows;
  const passed = visibleRows.filter((row) => row.outcome === 'released').length;
  const denied = visibleRows.filter((row) => row.outcome === 'denied').length;
  const failed = visibleRows.length - passed - denied;
  const list = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);
  const latest = visibleRows[visibleRows.length - 1];
  useLayoutEffect(() => {
    const target = list.current;
    if (target && followLatest.current) target.scrollTop = target.scrollHeight;
  }, [activeApp, visibleRows.length, latest?.callId, latest?.outcome]);

  function selectApp(app: string | null) {
    followLatest.current = true;
    setSelectedApp(app);
  }

  return (
    <section className="uag-audit-panel" aria-label={t('gatewayAudit.title')}>
      <header className="uag-audit-header">
        <div className="uag-audit-title">
          <ShieldCheck size={19} aria-hidden="true" />
          <h2>{t('gatewayAudit.title')}</h2>
          <button type="button" className="uag-audit-back" onClick={onClose}>
            <ArrowLeft size={14} aria-hidden="true" />{t('gatewayAudit.back')}
          </button>
        </div>
        {allRows.length > 0 && (
          <>
            <div className="uag-audit-apps" role="group" aria-label={t('gatewayAudit.filter')}>
              <button type="button" aria-pressed={activeApp === null} onClick={() => selectApp(null)}>
                全部 <span>{allRows.length}</span>
              </button>
              {[...appCounts].map(([name, count]) => (
                <button type="button" key={name} aria-pressed={activeApp === name} onClick={() => selectApp(name)}>
                  <i className="uag-audit-app-dot" data-app-color={appColor(name)} aria-hidden="true" />
                  {appLabel(name)} <span>{count}</span>
                </button>
              ))}
            </div>
            <div className="uag-audit-summary" aria-live="polite">
              <span data-outcome="released">{t('gatewayAudit.passed', {count: passed})}</span>
              {denied > 0 && <span data-outcome="denied">{t('gatewayAudit.denied', {count: denied})}</span>}
              {failed > 0 && <span data-outcome="failed">{t('gatewayAudit.failed', {count: failed})}</span>}
            </div>
          </>
        )}
      </header>
      <div
        className="uag-audit-list"
        ref={list}
        onScroll={(event) => {
          const target = event.currentTarget;
          followLatest.current = target.scrollHeight - target.scrollTop - target.clientHeight < 32;
        }}
      >
        {visibleRows.length === 0 && <p className="uag-audit-empty">{t(`gatewayAudit.${status}`)}</p>}
        {visibleRows.map((row) => {
          const Icon = outcomeIcon[row.outcome];
          const operation = row.toolName === 'read' && row.resourceName === 'HTTP API' ? t('gatewayAudit.read') : row.toolName;
          const app = (
            <span className="uag-audit-app" data-app-color={appColor(row.appName)}>
              <i className="uag-audit-app-dot" aria-hidden="true" />{appLabel(row.appName)}
            </span>
          );
          const outcome = <span className="uag-audit-outcome"><Icon size={13} aria-hidden="true" />{t('gatewayAudit.' + ({ released: 'released', denied: 'rejected', failed: 'error' }[row.outcome]))}</span>;
          const receipt = (
            <dl>
              <dt>{t('gatewayAudit.callId')}</dt><dd><code>{row.callId}</code></dd>
              {appLabels[row.appName] && <><dt>{t('gatewayAudit.appId')}</dt><dd><code>{row.appName}</code></dd></>}
              {row.traceId && <><dt>{t('gatewayAudit.traceId')}</dt><dd><code>{row.traceId}</code></dd></>}
              {row.reasonCode && <><dt>{t('gatewayAudit.reasonCode')}</dt><dd><code>{row.reasonCode}</code></dd></>}
            </dl>
          );
          return (
            <article className="uag-audit-card" key={row.callId} data-outcome={row.outcome} data-testid="application-plugin-gateway-audit-card">
              {row.outcome === 'released' ? (
                <details className="uag-audit-details uag-audit-compact">
                  <summary>
                    <ChevronRight size={14} aria-hidden="true" />
                    {app}
                    <span className="uag-audit-compact-operation" title={`${row.resourceName} · ${operation}`}>{row.resourceName} · {operation}</span>
                    {outcome}
                  </summary>
                  <div className="uag-audit-compact-receipt">
                    <p>{row.resourceName} · {operation}</p>
                    <div className="uag-audit-meta">
                      <time dateTime={row.occurredAt}>{displayTime(row.occurredAt)}</time>
                      {typeof row.durationMs === 'number' && <span>{row.durationMs} ms</span>}
                    </div>
                    {receipt}
                  </div>
                </details>
              ) : (
                <>
                  <header className="uag-audit-card-header">{app}{outcome}</header>
                  <p className="uag-audit-operation"><span>{row.resourceName}</span><strong>{operation}</strong></p>
                  {row.reasonCode && <p className="uag-audit-reason">{reasonLabel[row.reasonCode] ? t('gatewayAudit.' + reasonLabel[row.reasonCode]) : row.reasonCode}</p>}
                  <div className="uag-audit-meta">
                    <time dateTime={row.occurredAt}>{displayTime(row.occurredAt)}</time>
                    {typeof row.durationMs === 'number' && <span>{row.durationMs} ms</span>}
                  </div>
                  <details className="uag-audit-details">
                    <summary><ChevronRight size={14} aria-hidden="true" />{t('gatewayAudit.callDetails')}</summary>
                    {receipt}
                  </details>
                </>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
