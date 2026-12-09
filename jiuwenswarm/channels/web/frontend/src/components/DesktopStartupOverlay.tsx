import { useTranslation } from 'react-i18next';
import { SessionSidebar } from './SessionSidebar';

export function DesktopStartupOverlay({ error }: { error: string | null }) {
  const { t } = useTranslation();
  return (
    <div className="relative min-h-screen text-text" data-testid="app-startup">
      <div className="shell shell--icon-rail" aria-hidden="true" ref={(element) => element?.setAttribute('inert', '')} data-testid="app-startup-workspace">
        <SessionSidebar activeNav="chat" onNavigate={() => {}} showNewSession={false} />
        <main className="content content--chat">
          <div className="flex flex-1 flex-col items-center justify-center gap-8 px-8" data-testid="app-startup-content-preview">
            <div className="text-3xl font-semibold text-text-muted">WorkSwarm</div>
            <div className="h-24 w-full max-w-2xl rounded-2xl border border-border bg-panel" />
          </div>
        </main>
      </div>
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-bg/40 px-6" data-testid="app-startup-overlay">
        <div className="card p-6 shadow-lg" role={error ? 'alert' : 'status'} data-testid="app-startup-status" data-variant={error ? 'error' : 'loading'}>
          <p data-testid="app-startup-message">{error || t('app.desktopConfigLoading')}</p>
          {error && (
            <button type="button" className="mt-4 rounded border border-border px-3 py-1" onClick={() => window.location.reload()} data-testid="app-startup-retry">
              {t('common.retry')}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
