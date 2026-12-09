import { createContext, Fragment, useContext, useMemo } from 'react';
import type { ReactNode } from 'react';
import type { ApplicationPluginContribution, ApplicationPluginConversationPanelProps } from './types';
import { bundledModules } from './bundledModules';

const ActivePlugins = createContext<ReadonlySet<string>>(new Set());

export function ApplicationPluginHostProvider({ plugins, children }: {
  plugins: ApplicationPluginContribution[];
  children: ReactNode;
}) {
  const active = useMemo(() => new Set(
    plugins.filter(plugin => plugin.enabled !== false).map(plugin => plugin.plugin_id),
  ), [plugins]);
  return <ActivePlugins.Provider value={active}>{children}</ActivePlugins.Provider>;
}

export function ApplicationPluginSidebarFooter() {
  const active = useContext(ActivePlugins);
  return <>{Object.values(bundledModules).map(module => {
    const Component = module.applicationPluginSidebarFooter;
    return module.applicationPluginId && active.has(module.applicationPluginId) && Component
      ? <Component key={module.applicationPluginId} /> : null;
  })}</>;
}

export function ApplicationPluginConversationPanels(props: ApplicationPluginConversationPanelProps) {
  const active = useContext(ActivePlugins);
  return <>{Object.values(bundledModules).map(module => {
    const Component = module.applicationPluginConversationPanel;
    return module.applicationPluginId && active.has(module.applicationPluginId) && Component
      ? <Fragment key={module.applicationPluginId}><Component {...props} /></Fragment> : null;
  })}</>;
}
