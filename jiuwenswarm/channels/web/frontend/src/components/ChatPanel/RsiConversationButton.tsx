import { Sparkles } from 'lucide-react';

import { FLASH_RSI_PLUGIN_ID } from '../../applicationPlugins/rsiHandoff';

export const RSI_BUTTON_DISABLED_TOOLTIP = '请等待当前回复完成后再发起优化';

export interface RsiConversationButtonProps {
  pluginId: string;
  pluginTitle?: string;
  disabled?: boolean;
  disabledReason?: string;
  onClick: () => void;
}

export function RsiConversationButton({
  pluginId,
  pluginTitle,
  disabled = false,
  disabledReason,
  onClick,
}: RsiConversationButtonProps) {
  const isFlash = pluginId === FLASH_RSI_PLUGIN_ID;
  const brand = isFlash ? 'FinRSI' : (pluginTitle?.trim() || 'RSI');
  const label = `${brand} 优化`;
  const tooltip = disabled
    ? (disabledReason?.trim() || RSI_BUTTON_DISABLED_TOOLTIP)
    : isFlash
      ? '使用 FinRSI 优化当前对话的技能插件'
      : `使用 ${brand} 优化当前对话`;

  return (
    <button
      type="button"
      className="chat-header-icon-btn"
      data-testid="chat-panel-header-rsi-optimize"
      data-rsi-entry={pluginId}
      title={tooltip}
      aria-label={disabled ? `${label}（${tooltip}）` : label}
      disabled={disabled}
      onClick={disabled ? undefined : onClick}
      style={{
        width: 'auto',
        padding: '0 10px',
        gap: '5px',
        fontSize: '12px',
        fontWeight: 500,
        whiteSpace: 'nowrap',
      }}
    >
      <Sparkles size={15} strokeWidth={2} aria-hidden />
      <span>{label}</span>
    </button>
  );
}
