import type { ComponentType } from 'react';
import type {
  ApplicationPluginConversationPanelProps,
  ApplicationPluginSettingsProps,
  ApplicationPluginTaskInputActionProps,
  ApplicationPluginTaskRuntimeProps,
} from './types';

export type BundledPluginModule = {
  applicationPluginBeforeChatSend?: (sessionId: string) => Promise<void>;
  applicationPluginId?: string;
  applicationPluginSettings?: ComponentType<ApplicationPluginSettingsProps>;
  applicationPluginTaskInputAction?: ComponentType<ApplicationPluginTaskInputActionProps>;
  applicationPluginTaskRuntime?: ComponentType<ApplicationPluginTaskRuntimeProps>;
  applicationPluginSidebarFooter?: ComponentType;
  applicationPluginConversationPanel?: ComponentType<ApplicationPluginConversationPanelProps>;
  default?: ComponentType;
};

export const bundledModules = import.meta.glob<BundledPluginModule>(
  '../../../../../extensions/*/frontend/index.tsx', { eager: true },
);
