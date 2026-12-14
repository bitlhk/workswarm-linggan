import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertCircle, Check, ChevronRight, ShieldAlert } from 'lucide-react';
import './UagAuditPanel.css';

type Outcome = 'released' | 'denied' | 'failed';
type ParameterEdit = { field: string; action: 'add' | 'replace' | 'remove' | 'mask' };
type ResultCounts = { field?: string; action: 'filter' | 'count'; beforeCount: number; afterCount: number };
type ParameterChanges = { revision?: number; input?: ParameterEdit[]; output?: (ParameterEdit | ResultCounts)[] };
type ParameterStatus = { input?: 'modified'; output?: 'modified' | 'filtered' | 'blocked' | 'empty' };

export type Receipt = {
  callId: string;
  traceId: string;
  appId?: string | null;
  appName?: string | null;
  agentId?: string | null;
  agentName?: string | null;
  resourceName: string;
  toolName: string;
  outcome: Outcome;
  phase?: string | null;
  reasonCode?: string | null;
  occurredAt: string;
  durationMs: number;
  parameterChanges?: ParameterChanges;
  parameterStatus?: ParameterStatus;
};

type PanelData = { sessionId: string; rows: Receipt[]; status: 'loading' | 'empty' | 'unavailable' };

const appColor = (id: string) => [...id].reduce((hash, char) => (hash * 31 + char.charCodeAt(0)) % 4, 0);
const groupId = (row: Receipt) => row.agentId ? `agent:${row.agentId}` : (row.appId ?? '');
const applicationLabel = (row: Receipt) =>
  row.agentId ? (row.agentName?.trim() || row.agentId)
    : row.agentName?.trim() ? `${row.appName} / ${row.agentName}` : (row.appName ?? '');

function displayState(row: Receipt) {
  if (row.outcome !== 'released') return row.outcome;
  const details = row.parameterChanges;
  const status = row.parameterStatus;
  const output = details?.output ?? [];
  if (status?.output === 'blocked' || output.some(e => e.action === 'filter' && !e.afterCount)) return 'blocked';
  const inputChanged = Boolean(status?.input || details?.input?.length);
  const outputChanged = status?.output === 'modified' || status?.output === 'filtered' ||
    output.some(e => e.action !== 'count');
  if (inputChanged && outputChanged) return 'bothChanged';
  if (inputChanged) return 'inputChanged';
  if (outputChanged) return 'outputChanged';
  if (status?.output === 'empty' || (output.length && output.every(e => e.action === 'count' && !e.beforeCount))) {
    return 'empty';
  }
  return 'released';
}

function validChanges(row: Partial<Receipt>): boolean {
  const status = row.parameterStatus;
  const changes = row.parameterChanges;
  if (status !== undefined) {
    return !!status && typeof status === 'object' && changes === undefined &&
      (status.input === undefined || status.input === 'modified') &&
      (status.output === undefined || ['modified', 'filtered', 'blocked', 'empty'].includes(status.output));
  }
  if (changes === undefined) return true;
  if (!changes || typeof changes !== 'object' || Array.isArray(changes)) return false;
  if (changes.revision !== undefined && (!Number.isSafeInteger(changes.revision) || changes.revision <= 0)) return false;
  return (['input', 'output'] as const).every(direction => {
    const edits = changes[direction];
    if (edits === undefined) return true;
    return Array.isArray(edits) && edits.length <= 16 && edits.every((edit: ParameterEdit | ResultCounts) => {
      if (!edit || typeof edit !== 'object') return false;
      const field = edit.field;
      if (field !== undefined && (typeof field !== 'string' || field.length > 96 ||
        !/^[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*$/.test(field))) return false;
      if (edit.action === 'filter' || edit.action === 'count') {
        const { beforeCount, afterCount } = edit;
        return direction === 'output' && Number.isSafeInteger(beforeCount) && Number.isSafeInteger(afterCount) &&
          afterCount >= 0 && beforeCount >= afterCount && (edit.action === 'filter') === (beforeCount > afterCount);
      }
      return !!field && ['add', 'replace', 'remove', 'mask'].includes(edit.action);
    });
  });
}

function ParameterSummary({ row }: { row: Receipt }) {
  const { t } = useTranslation();
  const details = row.parameterChanges;
  const status = row.parameterStatus;
  if (row.outcome !== 'released') return null;
  // Status-only receipts need extra context only when the badge cannot show both outcomes.
  if (!details) {
    if (!status?.input || (status.output !== 'blocked' && status.output !== 'empty')) return null;
    return (
      <div className="uag-parameter-changes">
        {t(status.output === 'blocked' ? 'uagAudit.outcome.inputChanged' : 'uagAudit.outcome.empty')}
      </div>
    );
  }
  return (
    <div className="uag-parameter-changes">
      {details.revision && <span className="uag-policy-version">V{details.revision}</span>}
      {(['input', 'output'] as const).map(direction => {
        const edits = details[direction];
        if (!edits?.length) return null;
        return (
          <div key={direction} data-direction={direction}>
            <strong>{t('uagAudit.parameters.' + direction)}</strong>
            <div>
              {edits.map((edit, index) => (
                <div key={index}>
                  {edit.action === 'filter' || edit.action === 'count' ? (
                    <>
                      {edit.field && <code>{edit.field} </code>}
                      {t('uagAudit.parameters.' + edit.action, {
                        before: edit.beforeCount, after: edit.afterCount, removed: edit.beforeCount - edit.afterCount,
                      })}
                    </>
                  ) : (
                    <>{t('uagAudit.parameters.' + edit.action)} <code>{edit.field}</code></>
                  )}
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function UagAuditCard({ row }: { row: Receipt }) {
  const { t, i18n } = useTranslation();
  const state = displayState(row);
  const released = row.outcome === 'released';
  const time = new Date(row.occurredAt);
  const dateText = Number.isFinite(time.getTime())
    ? time.toLocaleString(i18n.language, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
    : '';
  const mcpToolFailed = row.outcome === 'failed' && row.reasonCode === 'UPSTREAM_MCP_TOOL_FAILED';
  const upstreamHttpFailed = row.outcome === 'failed' && /^UPSTREAM_HTTP_[1-5]\d{2}$/.test(row.reasonCode ?? '');
  const legacySourceDenied = row.outcome === 'denied' && row.phase === 'RESPONSE'
    && row.reasonCode === 'UPSTREAM_AUTHORIZATION_REJECTED';
  const reason = mcpToolFailed ? t('uagAudit.reasons.upstreamMcpFailed')
    : upstreamHttpFailed ? t('uagAudit.reasons.upstreamHttpFailed')
    : row.reasonCode === 'UPSTREAM_TIMEOUT' ? t('uagAudit.reasons.upstreamTimeout')
    : row.reasonCode === 'APPROVAL_REQUIRED' ? t('uagAudit.reasons.approvalRequired')
    : legacySourceDenied ? t('uagAudit.reasons.legacySourceDenied')
    : row.outcome === 'denied' && row.phase === 'RESPONSE' ? t('uagAudit.reasons.responseDenied')
    : row.outcome === 'denied' ? t('uagAudit.reasons.denied')
    : row.reasonCode === 'RESPONSE_SCOPE_REJECTED' ? t('uagAudit.reasons.responseRejected')
    : t('uagAudit.reasons.failed');
  const stage = mcpToolFailed || upstreamHttpFailed ? t('uagAudit.stages.upstreamResponse')
    : row.phase === 'REQUEST' ? t('uagAudit.stages.request')
    : row.phase === 'RESPONSE' ? t('uagAudit.stages.response') : '';
  const receiptFields = [['callId', row.callId], ['traceId', row.traceId], [row.agentId ? 'agentId' : 'appId', row.agentId ?? row.appId],
    ['toolName', row.toolName], ['phase', row.phase], ['reason', row.reasonCode]];
  const label = applicationLabel(row);
  const app = <span className="uag-audit-app" data-app-color={appColor(groupId(row))} title={label}>
    <i className="uag-audit-app-dot" aria-hidden="true" /><span className="uag-audit-app-name">{label}</span>
  </span>;
  const operation = <span className="uag-audit-operation" title={`${row.resourceName} · ${row.toolName}`}>
    <span>{row.resourceName}</span><strong>{row.toolName}</strong>
  </span>;
  const Icon = state === 'released' ? Check : state === 'denied' || state === 'blocked' ? ShieldAlert : AlertCircle;
  const badge = <span className="uag-audit-outcome"><Icon size={13} aria-hidden="true" />{t(`uagAudit.outcome.${state}`)}</span>;
  const details = <dl>
    {receiptFields.filter(([, value]) => value).map(([name, value]) => (
      <div key={name} className="contents"><dt>{name==='agentId'?'Agent ID':t(`uagAudit.${name}`)}</dt><dd><code>{value}</code></dd></div>
    ))}
  </dl>;
  return (
    <article data-testid="tool-panel-uag-audit-receipt" data-call-id={row.callId} data-outcome={state} className="uag-audit-card">
      {released ? (
        <>
          <details className="uag-audit-details uag-audit-compact">
            <summary data-testid="tool-panel-uag-audit-receipt-details"><ChevronRight className="uag-audit-chevron" size={14} aria-hidden="true" />{app}{operation}{badge}</summary>
            <div className="uag-audit-compact-receipt">
              <p className="uag-audit-meta">{dateText} · {t('uagAudit.duration', { duration: row.durationMs })}</p>
              {details}
            </div>
          </details>
          <ParameterSummary row={row} />
        </>
      ) : (
        <div className="uag-audit-exception">
          <div className="uag-audit-exception-heading">{app}{badge}</div>
          {operation}
          <p className="uag-audit-reason">{reason}</p>
          <p className="uag-audit-meta">{[stage, dateText].filter(Boolean).join(' · ')}</p>
          <details className="uag-audit-details uag-audit-expanded">
            <summary data-testid="tool-panel-uag-audit-receipt-details"><ChevronRight className="uag-audit-chevron" size={14} aria-hidden="true" />{t('uagAudit.details')}</summary>
            <div className="uag-audit-compact-receipt">
              <p className="uag-audit-meta">{t('uagAudit.duration', { duration: row.durationMs })}</p>
              {details}
            </div>
          </details>
        </div>
      )}
    </article>
  );
}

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

export function isReceipt(value: unknown): value is Receipt {
  if (typeof value !== 'object' || value === null) return false;
  const row = value as Partial<Receipt>;
  const workbench = typeof row.agentId === 'string' && row.agentId.length <= 32
    && /^[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*$/.test(row.agentId) && row.appId == null && row.appName == null;
  const application = row.agentId == null && typeof row.appId === 'string' && row.appId && typeof row.appName === 'string';
  return Boolean(validChanges(row) && typeof row.callId === 'string' && row.callId && (workbench || application) &&
    typeof row.resourceName === 'string' && typeof row.toolName === 'string' &&
    typeof row.traceId === 'string' && typeof row.occurredAt === 'string' && typeof row.durationMs === 'number' &&
    (row.agentName == null || typeof row.agentName === 'string') &&
    (row.phase == null || typeof row.phase === 'string') && (row.reasonCode == null || typeof row.reasonCode === 'string') &&
    (row.outcome === 'released' || row.outcome === 'denied' || row.outcome === 'failed'));
}

export function UagAuditPanel({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const [data, setData] = useState<PanelData>({ sessionId, rows: [], status: 'loading' });
  const [selection, setSelection] = useState({ sessionId, appId: '' });
  // A new conversation must not display the previous one's receipts even
  // for the render before the asynchronous request completes.
  const rows = data.sessionId === sessionId ? data.rows : [];
  const status = data.sessionId === sessionId ? data.status : 'loading';
  const selectedApp = selection.sessionId === sessionId ? selection.appId : '';
  const setSelectedApp = (appId: string) => setSelection({ sessionId, appId });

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
          setData({ sessionId, rows: receipts.filter(isReceipt), status: 'empty' });
        }
      } catch {
        if (!signal.aborted) {
          setData({ sessionId, rows: [], status: 'unavailable' });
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
    const id=groupId(row);
    applications.set(id, { name: applicationLabel(row), count: (applications.get(id)?.count ?? 0) + 1 });
  }
  const filter = applications.has(selectedApp) ? selectedApp : '';
  const visible = filter ? rows.filter(row => groupId(row) === filter) : rows;
  const counts = { released: 0, inputChanged: 0, outputChanged: 0, bothChanged: 0, blocked: 0, empty: 0, denied: 0, failed: 0 };
  for (const row of visible) counts[displayState(row)] += 1;

  return (
    <section className="uag-audit-panel" data-testid="tool-panel-uag-audit" aria-label={t('uagAudit.title')}>
      {(applications.size > 0 || visible.length > 0) && <header className="uag-audit-header">
        {applications.size > 0 && (
          <div className="uag-audit-apps" role="group" aria-label={t('uagAudit.filter')}>
            <button type="button" data-testid="tool-panel-uag-audit-filter-all" aria-pressed={!filter} onClick={() => setSelectedApp('')}>
              {t('uagAudit.all')} {rows.length}
            </button>
            {[...applications].map(([id, app]) => (
              <button key={id} type="button" data-testid="tool-panel-uag-audit-filter-app" data-variant={id} title={app.name} data-app-color={appColor(id)} aria-pressed={filter === id} onClick={() => setSelectedApp(id)}>
                <i className="uag-audit-app-dot" aria-hidden="true" /><span className="uag-audit-filter-name">{app.name}</span><span className="uag-audit-filter-count">{app.count}</span>
              </button>
            ))}
          </div>
        )}
        {visible.length > 0 && (
          <div className="uag-audit-summary">
            {(['released', 'inputChanged', 'outputChanged', 'bothChanged', 'blocked', 'empty', 'denied', 'failed'] as const).filter(outcome => counts[outcome] > 0).map(outcome => (
              <span key={outcome} data-outcome={outcome}>{t(`uagAudit.count.${outcome}`, { count: counts[outcome] })}</span>
            ))}
          </div>
        )}
      </header>}
      <div className="uag-audit-list">
        {visible.length === 0 && <p className="uag-audit-empty" data-testid="tool-panel-uag-audit-status" data-variant={status} role="status">{t(`uagAudit.${status}`)}</p>}
        {visible.map(row => <UagAuditCard key={row.callId} row={row} />)}
      </div>
    </section>
  );
}
