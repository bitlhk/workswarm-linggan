import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { pluginPackagesApi, type LingganPlugin } from '../../services/pluginPackagesApi';
import { PageCard } from '../ui/PageCard/PageCard';
import { usePluginPackageStore } from '../../stores/pluginPackageStore';

interface LingganSquareProps {
  query: string;
  onOpenPluginDetail: (id: string) => void;
}

export function LingganSquare({ query, onOpenPluginDetail }: LingganSquareProps) {
  const { t } = useTranslation();
  const [packages, setPackages] = useState<LingganPlugin[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [imported, setImported] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const installing = useRef(false);
  const installed = usePluginPackageStore((state) => state.installed);
  const installingIds = usePluginPackageStore((state) => state.installingIds);
  const pending = usePluginPackageStore((state) => state.installPendingMap);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    void pluginPackagesApi.listLinggan().then((items) => {
      if (!cancelled) setPackages(items);
    }).catch(() => {
      if (!cancelled) setError(t('connectorMarket.linggan.loadFailed'));
    }).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => { cancelled = true; };
  }, [revision, t]);

  async function install(pkg: LingganPlugin) {
    if (installing.current) return;
    installing.current = true;
    const reference = `${pkg.name}@${pkg.version}`;
    setBusy(reference);
    setErrors((current) => ({ ...current, [reference]: '' }));
    try {
      let id = imported[reference];
      if (!id) {
        const result = await pluginPackagesApi.importLocal({ path: `npm:linggan:${reference}` });
        if (!result.id) throw new Error(t('connectorMarket.linggan.installFailed'));
        id = result.id;
        setImported((current) => ({ ...current, [reference]: id }));
      }
      await usePluginPackageStore.getState().install(id);
      const state = usePluginPackageStore.getState();
      if (!state.installed[id] && !state.installPendingMap[id]?.length && !state.replacement) {
        throw new Error(state.error || t('connectorMarket.linggan.installFailed'));
      }
      await usePluginPackageStore.getState().loadList('mine', { silent: true });
    } catch (reason) {
      setErrors((current) => ({
        ...current,
        [reference]: reason instanceof Error ? reason.message : t('connectorMarket.linggan.installFailed'),
      }));
    } finally {
      installing.current = false;
      setBusy(null);
    }
  }

  const search = query.trim().toLowerCase();
  const visible = packages.filter((pkg) => `${pkg.name} ${pkg.description}`.toLowerCase().includes(search));
  const waiting = Object.values(imported).some((id) => installingIds[id] || pending[id]?.length);

  return (
    <section className="page-scroll min-h-0 flex-1 overflow-y-auto" data-testid="connector-market-linggan-square">
      <div className="mb-4 flex items-center justify-between gap-3">
        <p className="text-sm text-text-muted" data-testid="connector-market-linggan-description">{t('connectorMarket.linggan.description')}</p>
        <button type="button" className="rounded-md border border-border px-3 py-1 text-sm text-text" disabled={loading} onClick={() => setRevision((value) => value + 1)} data-testid="connector-market-linggan-refresh">{t('connectorMarket.linggan.refresh')}</button>
      </div>
      {loading ? <p role="status" data-testid="connector-market-linggan-loading">{t('connectorMarket.linggan.loading')}</p> : error ? (
        <p role="alert" className="text-danger" data-testid="connector-market-linggan-error">{error}</p>
      ) : (
        <div className="card-grid-auto" data-testid="connector-market-linggan-list">
          {visible.map((pkg) => {
            const reference = `${pkg.name}@${pkg.version}`;
            const id = imported[reference];
            const complete = !!id && !!installed[id];
            const active = busy === reference || (!!id && (!!installingIds[id] || !!pending[id]?.length));
            return (
              <div key={pkg.name} data-testid="connector-market-linggan-card" data-variant={pkg.name}>
                <PageCard
                  avatar={{ name: pkg.name, testId: 'connector-market-linggan-avatar' }}
                  title={pkg.name}
                  label={[pkg.version]}
                  description={pkg.description || t('connectorMarket.linggan.noDescription')}
                  testId="connector-market-linggan-package"
                  variant={pkg.name}
                  headerTestId="connector-market-linggan-header"
                  actionSlot={
                    <button
                      type="button"
                      className="shrink-0 rounded-lg border border-border px-3 py-1 text-sm text-text disabled:opacity-60"
                      disabled={active || (!complete && (!!busy || waiting))}
                      aria-busy={active}
                      onClick={() => complete ? onOpenPluginDetail(id) : void install(pkg)}
                      data-testid="connector-market-linggan-install"
                    >
                      {active ? t('connectorMarket.linggan.installing') : complete ? t('connectorMarket.linggan.installed') : t('connectorMarket.linggan.install')}
                    </button>
                  }
                />
                {errors[reference] && <p role="alert" className="mt-2 text-sm text-danger" data-testid="connector-market-linggan-install-error">{errors[reference]}</p>}
              </div>
            );
          })}
          {visible.length === 0 && <p className="col-span-full text-text-muted" data-testid="connector-market-linggan-empty">{t('connectorMarket.linggan.empty')}</p>}
        </div>
      )}
    </section>
  );
}
