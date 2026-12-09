import { ShieldCheck } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { CollapsibleSection } from '../../../channels/web/frontend/src/components/ToolPanel/CollapsibleSection';
import type { ApplicationPluginConversationPanelProps } from '../../../channels/web/frontend/src/applicationPlugins/types';
import { UagAuditPanel, useUagAuditEnabled } from './UagAuditPanel';

export { LingganAccount as applicationPluginSidebarFooter } from './LingganAccount';
export const applicationPluginId = 'linggan-workbench';

function LingganConversationPanel({ sessionId }: ApplicationPluginConversationPanelProps) {
  const { t } = useTranslation();
  const enabled = useUagAuditEnabled(/^web_[A-Za-z0-9_]{8,96}$/.test(sessionId));
  if (!enabled) return null;

  return (
    <div key={sessionId} data-testid="tool-panel-audit-pane">
      <CollapsibleSection
        title={t('uagAudit.title')}
        icon={<ShieldCheck size={16} aria-hidden="true" />}
        showExpandButton={false}
        dataTestId="tool-panel-audit-section"
      >
        <UagAuditPanel key={sessionId} sessionId={sessionId} />
      </CollapsibleSection>
    </div>
  );
}

export { LingganConversationPanel as applicationPluginConversationPanel };
