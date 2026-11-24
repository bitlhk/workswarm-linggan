type PanelContext = {
  packageId: string;
  sessionId: string;
  signal: AbortSignal;
};

async function readAudit({ packageId, sessionId, signal }: PanelContext) {
  try {
    const query = new URLSearchParams({ package: packageId, session: sessionId });
    const response = await fetch(`/api/conversation-panel/audit?${query}`, {
      credentials: 'same-origin', cache: 'no-store', signal,
    });
    const value = await response.json();
    if (response.ok && Array.isArray(value.rows)) return { type: 'audit.result', rows: value.rows };
    return { type: 'audit.result', code: value.code ?? 'AUDIT_UNAVAILABLE' };
  } catch {
    return { type: 'audit.result', code: 'AUDIT_UNAVAILABLE' };
  }
}

export const conversationPanelCapabilities: ReadonlyMap<string, (context: PanelContext) => Promise<object>> =
  new Map([['audit.read', readAudit]]);
