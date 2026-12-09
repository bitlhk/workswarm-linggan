import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { pluginPackagesApi, type LingganPlugin } from '../../services/pluginPackagesApi';
import { PageCard } from '../ui/PageCard/PageCard';
import { Dialog } from '../ui/Dialog/Dialog';
import { usePluginPackageStore } from '../../stores/pluginPackageStore';
import './LingganSquare.css';

interface LingganSquareProps {
  query: string;
  course?: LingganCourse;
  onOpenPluginDetail: (id: string) => void;
}

export type LingganCourse = 'all' | 'course-baseline' | 'course-development' | 'other';

const filters = ['all', 'installed', 'updatable'] as const;
type LingganFilter = (typeof filters)[number];

export function LingganSquare({ query, course = 'course-baseline', onOpenPluginDetail }: LingganSquareProps) {
  const { t } = useTranslation();
  const [packages, setPackages] = useState<LingganPlugin[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [filter, setFilter] = useState<LingganFilter>('all');
  const [preview, setPreview] = useState<LingganPlugin | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [imported, setImported] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const installing = useRef(false);
  const installed = usePluginPackageStore((state) => state.installed);
  const installingIds = usePluginPackageStore((state) => state.installingIds);
  const pending = usePluginPackageStore((state) => state.installPendingMap);
  const connectionStates = usePluginPackageStore((state) => state.connectionStateMap);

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

  useEffect(() => usePluginPackageStore.subscribe((next, previous) => {
    if (!installing.current && next.installed !== previous.installed && next.successMessage !== null) {
      setRevision((value) => value + 1);
    }
  }), []);

  async function installOrUpdate(pkg: LingganPlugin) {
    if (installing.current) return;
    installing.current = true;
    const reference = `${pkg.name}@${pkg.version}`;
    setBusy(reference);
    setErrors((current) => ({ ...current, [reference]: '' }));
    try {
      let id = pkg.local?.id ?? imported[reference];
      if (!id) {
        const result = await pluginPackagesApi.importLocal({ path: `npm:linggan:${reference}` });
        if (!result.id) throw new Error(t('connectorMarket.linggan.installFailed'));
        id = result.id;
        setImported((current) => ({ ...current, [reference]: id }));
      }
      await usePluginPackageStore.getState().install(id, pkg.local?.update_available ? {
        linggan_package: pkg.name,
        linggan_current_version: pkg.local.version,
        linggan_version: pkg.version,
      } : undefined);
      const state = usePluginPackageStore.getState();
      if (state.error || (!state.installed[id] && !state.installPendingMap[id]?.length && !state.replacement)) {
        throw new Error(state.error || t(pkg.local?.update_available
          ? 'connectorMarket.linggan.updateFailed' : 'connectorMarket.linggan.installFailed'));
      }
      await usePluginPackageStore.getState().loadList('mine', { silent: true });
      if (state.installed[id] && !state.installPendingMap[id]?.length && !state.replacement) {
        setRevision((value) => value + 1);
      }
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

  function isInstalled(pkg: LingganPlugin): boolean {
    if (pkg.local?.installed) return true;
    const id = pkg.local?.id ?? imported[`${pkg.name}@${pkg.version}`];
    return !!id && !!installed[id];
  }

  const search = query.trim().toLowerCase();
  const visible = packages.filter((pkg) => `${pkg.name} ${pkg.displayName ?? ''} ${pkg.description}`.toLowerCase().includes(search)
    && (course === 'all' || (course === 'other'
      ? !pkg.catalogLabels?.some((label) => label === 'course-baseline' || label === 'course-development')
      : pkg.catalogLabels?.includes(course)))
    && (filter === 'all' || (filter === 'installed' ? isInstalled(pkg) : pkg.local?.update_available)));
  const waiting = packages.some((pkg) => {
    const id = pkg.local?.id ?? imported[`${pkg.name}@${pkg.version}`];
    return !!id && (!!installingIds[id] || !!pending[id]?.length);
  });

  return (
    <section className="page-scroll min-h-0 flex-1 overflow-y-auto" data-testid="connector-market-linggan-square">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <select
          aria-label={t('connectorMarket.linggan.filterLabel')}
          className="rounded-md border border-border bg-surface px-3 py-1 text-sm text-text"
          value={filter}
          onChange={(event) => setFilter(event.target.value as LingganFilter)}
          data-testid="connector-market-linggan-filter"
        >
          {filters.map((value) => <option key={value} value={value}>{t(`connectorMarket.linggan.filter.${value}`)}</option>)}
        </select>
        <button type="button" className="rounded-md border border-border px-3 py-1 text-sm text-text" disabled={loading} onClick={() => setRevision((value) => value + 1)} data-testid="connector-market-linggan-refresh">{t('connectorMarket.linggan.refresh')}</button>
      </div>
      {loading ? <p role="status" data-testid="connector-market-linggan-loading">{t('connectorMarket.linggan.loading')}</p> : error ? (
        <p role="alert" className="text-danger" data-testid="connector-market-linggan-error">{error}</p>
      ) : (
        <div className="card-grid-auto" data-testid="connector-market-linggan-list">
          {visible.map((pkg) => {
            const scopedName = /^(@[^/]+)\/(.+)$/.exec(pkg.name);
            const title = pkg.displayName?.trim() || scopedName?.[2] || pkg.name;
            const author = [pkg.authorName?.trim(), pkg.authorAccountId?.trim()].filter(Boolean).join('-');
            const reference = `${pkg.name}@${pkg.version}`;
            const id = pkg.local?.id ?? imported[reference];
            const complete = isInstalled(pkg);
            const updateAvailable = !!pkg.local?.update_available;
            const connectionState = id ? connectionStates?.[id] ?? pkg.local?.connection_state : undefined;
            const needsConnection = complete && connectionState === 'disconnected';
            const active = busy === reference || (!!id && (!!installingIds[id] || !!pending[id]?.length));
            const labelVersion = pkg.local?.version ?? pkg.version;
            const labels = updateAvailable
              ? [t('connectorMarket.linggan.versionChange', { current: labelVersion, target: pkg.version })]
              : [t('connectorMarket.linggan.latestVersion', { version: pkg.version })];
            if (complete && !updateAvailable && labelVersion !== pkg.version) {
              labels.push(t('connectorMarket.linggan.installedVersion', { version: labelVersion }));
            }
            if (needsConnection) labels.push(t('connectorMarket.linggan.connectionRequired'));
            const action = active
              ? (updateAvailable ? 'updating' : 'installing')
              : updateAvailable ? 'update' : complete ? 'installed' : 'install';
            return (
              <div key={pkg.name} data-testid="connector-market-linggan-card" data-variant={pkg.name}>
                <PageCard
                  className="linggan-package-card"
                  avatar={{ name: title, testId: 'connector-market-linggan-avatar' }}
                  title={title}
                  interactive
                  ariaLabel={t('connectorMarket.linggan.viewDetails', { name: pkg.name })}
                  onClick={() => id ? onOpenPluginDetail(id) : setPreview(pkg)}
                  label={labels}
                  description={pkg.description || t('connectorMarket.linggan.noDescription')}
                  metaExtra={author ? (
                    <span className="linggan-package-card__author" data-testid="connector-market-linggan-author">
                      {t('connectorMarket.linggan.author', { author })}
                    </span>
                  ) : undefined}
                  testId="connector-market-linggan-package"
                  variant={pkg.name}
                  headerTestId="connector-market-linggan-header"
                  actionSlot={
                    <div onClick={(event) => event.stopPropagation()}>
                    <button
                      type="button"
                      className="shrink-0 rounded-lg border border-border px-3 py-1 text-sm text-text disabled:opacity-60"
                      disabled={active || (complete && !updateAvailable) || !!busy || waiting}
                      aria-busy={active}
                      onClick={() => void installOrUpdate(pkg)}
                      data-testid="connector-market-linggan-install"
                    >
                      {complete && !updateAvailable && !active ? '✓ ' : ''}{t(`connectorMarket.linggan.${action}`)}
                    </button>
                    </div>
                  }
                />
                {errors[reference] && <p role="alert" className="mt-2 text-sm text-danger" data-testid="connector-market-linggan-install-error">{errors[reference]}</p>}
              </div>
            );
          })}
          {visible.length === 0 && <p className="col-span-full text-text-muted" data-testid="connector-market-linggan-empty">{t('connectorMarket.linggan.empty')}</p>}
        </div>
      )}
      {preview && (
        <Dialog open titleId="linggan-package-preview-title" onCancel={() => setPreview(null)} onBackdropClick={() => setPreview(null)}>
          <div className="p-6" data-testid="connector-market-linggan-preview">
            <h2 id="linggan-package-preview-title" className="text-lg font-semibold break-all">{preview.name}</h2>
            <p className="mt-2 text-sm text-text-muted">{t('connectorMarket.linggan.latestVersion', { version: preview.version })}</p>
            <p className="mt-4">{preview.description || t('connectorMarket.linggan.noDescription')}</p>
            <button type="button" className="mt-4 rounded border border-border px-3 py-1" onClick={() => setPreview(null)} data-testid="connector-market-linggan-preview-close">{t('common.close')}</button>
          </div>
        </Dialog>
      )}
    </section>
  );
}
