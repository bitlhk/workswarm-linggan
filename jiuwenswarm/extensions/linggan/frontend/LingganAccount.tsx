import { useEffect, useRef, useState } from 'react';
import { UserRound } from 'lucide-react';
import './LingganAccount.css';
import { useTranslation } from 'react-i18next';
import type { ElectronLingganAccount } from '../../../channels/web/frontend/src/types/electron';

export function LingganAccount() {
  const { t } = useTranslation();
  const [account, setAccount] = useState<ElectronLingganAccount | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const desktop = window.jiuwenDesktop;

  useEffect(() => {
    let current = true;
    let updated = false;
    const unsubscribe = desktop?.onLingganAccountChange?.((next) => {
      updated = true;
      setAccount(next);
    });
    desktop?.getLingganAccount?.().then((initial) => {
      if (current && !updated) setAccount(initial);
    }).catch(() => {});
    return () => {
      current = false;
      unsubscribe?.();
    };
  }, [desktop]);

  if (!account) return null;

  const label = account.displayName || t('nav.lingganAccount');
  const accountId = account.signedIn && account.id ? t('nav.lingganAccountId', { id: account.id }) : null;
  const accessibleLabel = accountId ? `${label} · ${accountId}` : label;

  async function run(action?: () => Promise<void>) {
    if (!action || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await action();
      setOpen(false);
      trigger.current?.focus();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="linggan-account"
      onBlur={(event) => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && open) {
          setOpen(false);
          trigger.current?.focus();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="icon-rail-nav-item linggan-account__trigger"
        title={accessibleLabel}
        aria-expanded={open}
        aria-label={accessibleLabel}
        onClick={() => setOpen(!open)}
        data-testid="session-sidebar-linggan-account"
      >
        <span className="linggan-account__avatar"><UserRound size={15} aria-hidden /></span>
        <span className="icon-rail-nav-item__label">{label}</span>
        {accountId && (
          <span className="icon-rail-nav-item__label linggan-account__id" data-testid="session-sidebar-linggan-account-id">
            {accountId}
          </span>
        )}
      </button>
      {open && (
        <div className="linggan-account__panel" data-testid="session-sidebar-linggan-account-panel">
          <strong>{label}</strong>
          <button type="button" disabled={busy} onClick={() => void run(desktop?.signInLinggan)}
            data-testid="session-sidebar-linggan-sign-in">
            {t(account.signedIn ? 'nav.lingganRelogin' : 'nav.lingganSignIn')}
          </button>
          {account.signedIn && (
            <button type="button" disabled={busy} onClick={() => void run(desktop?.signOutLinggan)}
              data-testid="session-sidebar-linggan-sign-out">
              {t('nav.lingganSignOut')}
            </button>
          )}
          {failed && <span role="status">{t('nav.lingganAccountActionFailed')}</span>}
        </div>
      )}
    </div>
  );
}
