import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { PendingConnectorModals, usePendingConnectorFlow } from '../../../components/ConnectorMarket/usePendingConnectorFlow';
import { Select } from '../../../components/ui';
import { pluginPackagesApi } from '../../../services/pluginPackagesApi';
import { localizedText, type PluginPackageDetail, type PluginPackageSummary } from '../../../types/pluginPackage';

interface PluginTargetProps {
  disabled: boolean;
  onChange: (packageId: string, ready: boolean) => void;
  onAuthorize: (active: boolean) => void;
}

export function PluginTarget({ disabled, onChange, onAuthorize }: PluginTargetProps) {
  const { t, i18n } = useTranslation();
  const [plugins, setPlugins] = useState<PluginPackageSummary[]>([]);
  const [selected, setSelected] = useState<PluginPackageSummary | null>(null);
  const [detail, setDetail] = useState<PluginPackageDetail | null>(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const refresh = () => setRevision((value) => value + 1);
  const flow = usePendingConnectorFlow(refresh);
  const authorizing = Boolean(flow.authTarget || flow.tokenTarget);
  useEffect(() => {
    onAuthorize(authorizing);
    return () => onAuthorize(false);
  }, [authorizing, onAuthorize]);

  useEffect(() => {
    let active = true;
    setFailed(false);
    setLoading(true);
    async function load() {
      try {
        if (!selected) {
          const list = await pluginPackagesApi.list('mine', '', { refresh: true });
          if (active) setPlugins(list.filter((item) => item.installed && item.runtimePackageName));
        } else {
          const info = await pluginPackagesApi.show(selected.id);
          if (!active) return;
          if (!info.installed || info.runtimePackageName !== selected.runtimePackageName) {
            setFailed(true);
            return;
          }
          setDetail(info);
          const ready = info.connectionState === 'connected' && !info.pendingConnectors?.length;
          onChange(selected.runtimePackageName, ready && info.mcps.length === 0);
        }
      } catch {
        if (active) setFailed(true);
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [selected, revision, onChange]);

  const name = (item: PluginPackageSummary) => localizedText(item.displayName, i18n.language) || item.runtimePackageName;
  const pending = detail?.pendingConnectors ?? [];
  const ready = detail?.connectionState === 'connected' && !pending.length;
  return (
    <div data-testid="rsi-plugin-target">
      <Select
        data-testid="rsi-plugin-select"
        aria-label={t('rsi.createDialog.pluginLabel')}
        value={selected?.id ?? ''}
        disabled={disabled || flow.active || (!selected && loading)}
        onChange={(id) => {
          const next = plugins.find((item) => item.id === id) ?? null;
          setSelected(next);
          setDetail(null);
          onChange(next?.runtimePackageName ?? '', !next);
        }}
        options={[
          { value: '', label: t('rsi.createDialog.pluginDefault') },
          ...plugins.map((item) => ({
            value: item.id,
            label: name(item),
            title: item.runtimePackageName,
            trailing: item.connectionState !== 'connected' && !(item.id === selected?.id && ready) ? (
              <span className="rsi-select__badge" data-testid="rsi-plugin-pending" data-variant={item.id}>
                {t('rsi.createDialog.pluginPending')}
              </span>
            ) : undefined,
          })),
        ]}
        showSelectedCheck
      />
      <div className="rsi-plugin-status" aria-live="polite" data-testid="rsi-plugin-status">
        {loading ? t('rsi.createDialog.pluginLoading') : failed ? (
          <>
            {t('rsi.createDialog.pluginFailed')}
            <button type="button" onClick={refresh} data-testid="rsi-plugin-retry">
              {t('rsi.createDialog.pluginRetry')}
            </button>
          </>
        ) : detail ? (
          <>
            <div data-testid="rsi-plugin-capabilities">
              {detail.version && <span>{detail.version} · </span>}
              {t('rsi.createDialog.pluginSummary', {
                skills: detail.skills.length, tools: detail.tools.length, rails: detail.rails.length, mcps: detail.mcps.length,
              })}
            </div>
            {detail.mcps.length > 0 && (
              <div className="rsi-plugin-mcps" data-testid="rsi-plugin-mcps">
                {detail.mcps.map((mcp) => (
                  <span key={mcp.id} data-testid="rsi-plugin-mcp" data-variant={mcp.id}>
                    {localizedText(mcp.displayName, i18n.language) || mcp.id}
                    {' · '}
                    {t(pending.includes(mcp.id) ? 'rsi.createDialog.pluginPending'
                      : mcp.kind === 'connector' ? 'rsi.createDialog.pluginConnected' : 'rsi.createDialog.pluginBundled')}
                  </span>
                ))}
              </div>
            )}
            {!ready ? (
              <div data-testid="rsi-plugin-connection">
                {t('rsi.createDialog.pluginPending')} {pending.join(', ')}
                <button
                  type="button"
                  data-testid="rsi-plugin-connect"
                  disabled={disabled || flow.active}
                  onClick={() => pending.length ? flow.start(pending) : refresh()}
                >
                  {t(pending.length ? 'rsi.createDialog.pluginConnect' : 'rsi.createDialog.pluginRetry')}
                </button>
              </div>
            ) : detail.mcps.length > 0 && (
              <label className="rsi-plugin-notice" data-testid="rsi-plugin-notice">
                <input
                  type="checkbox"
                  data-testid="rsi-plugin-mcp-consent"
                  disabled={disabled}
                  onChange={(event) => onChange(detail.runtimePackageName, event.target.checked)}
                />
                {t('rsi.createDialog.pluginNotice')}
              </label>
            )}
          </>
        ) : !plugins.length ? t('rsi.createDialog.pluginEmpty') : null}
      </div>
      <div className="rsi-plugin-status" data-testid="rsi-host-tools-notice">
        {t('rsi.createDialog.hostToolsNotice')}
      </div>
      <PendingConnectorModals flow={flow} />
    </div>
  );
}
