// P5 Business-friendly human verification & local plugin upgrade / one-click rollback drawer.
import { formatGateLabel } from './flashLabPresentation.js';

export const UPGRADE_STATE_LABELS = {
  not_upgraded: { text: '当前仍为优化前原版', cls: 'amber' },
  exported_only: { text: '仅已导出安装包 · 本机未升级', cls: 'amber' },
  precheck_busy: { text: '助手正在运行中，暂不可升级', cls: 'rose' },
  precheck_stale: { text: '助手已被外部修改，请重新检查', cls: 'amber' },
  upgrading: { text: '正在备份旧版并升级助手…', cls: 'blue' },
  installed_pending_reload: { text: '已安装 · 待新会话加载 · 新开对话即可使用', cls: 'blue' },
  loaded_in_new_session: { text: '已在新对话中生效', cls: 'green' },
  upgrade_failed_rolled_back: { text: '升级失败 · 已自动恢复原版', cls: 'rose' },
  rolled_back_pending_reload: { text: '已恢复原版 · 待新会话加载', cls: 'teal' },
  rolled_back_loaded: { text: '已在新对话中恢复原版', cls: 'green' },
  rollback_incomplete: { text: '恢复未完全完成 · 请人工检查插件目录', cls: 'rose' },
  result_unknown: { text: '升级状态待确认 · 请刷新状态核实', cls: 'amber' },
};

function mk(doc, tag, attrs = {}, ...kids) {
  const n = doc.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = String(v);
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of kids.flat()) {
    if (c != null && c !== false) n.appendChild(c.nodeType ? c : doc.createTextNode(String(c)));
  }
  return n;
}

export function unwrapPreflight(preflightPayload) {
  if (!preflightPayload || typeof preflightPayload !== 'object') return null;
  return preflightPayload.preflight && typeof preflightPayload.preflight === 'object'
    ? preflightPayload.preflight
    : preflightPayload;
}

const POST_UPGRADE_STATES = new Set([
  'installed_pending_reload',
  'loaded_in_new_session',
  'rolled_back_pending_reload',
  'rolled_back_loaded',
]);

function normalizeStatusState(statusPayload) {
  const raw = statusPayload?.state || statusPayload?.status || statusPayload?.upgrade_status || 'not_upgraded';
  if (raw === 'not_applied') return 'not_upgraded';
  if (raw === 'applied_pending_reload') return 'installed_pending_reload';
  if (raw === 'rolled_back') return statusPayload?.reloaded_in_new_session ? 'rolled_back_loaded' : 'rolled_back_pending_reload';
  return UPGRADE_STATE_LABELS[raw] ? raw : 'result_unknown';
}

export function deriveUpgradeState(statusPayload, preflightPayload) {
  const normalizedStatus = normalizeStatusState(statusPayload);
  if (POST_UPGRADE_STATES.has(normalizedStatus)) return normalizedStatus;
  if (preflightPayload && preflightPayload.success === false) {
    if (preflightPayload.code === 'PLUGIN_REPLACEMENT_BUSY') return 'precheck_busy';
    if (preflightPayload.code === 'PLUGIN_REPLACEMENT_STALE' || preflightPayload.code === 'PLUGIN_STALE') return 'precheck_stale';
  }
  const pf = unwrapPreflight(preflightPayload);
  if (pf?.code === 'PLUGIN_REPLACEMENT_BUSY') return 'precheck_busy';
  if (pf?.code === 'PLUGIN_REPLACEMENT_STALE' || pf?.code === 'PLUGIN_STALE') return 'precheck_stale';
  return normalizedStatus;
}

export function renderUpgradeDrawer(doc, {
  runId,
  pluginLabel = '当前业务助手',
  capabilities = {},
  accepted = true,
  statusData = null,
  preflightData = null,
  pendingGates = [],
  checks = {},
  busy = false,
  errorText = '',
  onToggleCheck,
  onPreflight,
  onApply,
  onRollback,
  onRefreshStatus,
  onOpenNewChat,
  onClose,
  inline = false,
  versionLabel = '',
  onBackToResult = null,
  publishMode = 'hot',
  onChangePublishMode = null,
  exportNode = null,
}) {
  const handlerReady = Boolean(capabilities?.plugin_upgrade_handler_version || capabilities?.plugin_upgrade);
  const pf = unwrapPreflight(preflightData);
  const stateKey = deriveUpgradeState(statusData, preflightData);
  const info = UPGRADE_STATE_LABELS[stateKey] || UPGRADE_STATE_LABELS.result_unknown;
  const alreadyUpgraded = POST_UPGRADE_STATES.has(stateKey);
  const hidePreUpgradeControls = stateKey === 'loaded_in_new_session' || (alreadyUpgraded && !preflightData);
  const preflightFailed = !alreadyUpgraded && (preflightData?.success === false || pf?.ready === false);
  const blocked = !handlerReady || !accepted || preflightFailed || stateKey === 'precheck_busy' || stateKey === 'precheck_stale' || busy;
  const currentVer = pf?.current_version ?? statusData?.current_version ?? statusData?.installed_version ?? '原版';
  const targetVer = pf?.target_version ?? statusData?.target_version ?? pf?.next_version ?? statusData?.next_version ?? null;
  const fmtTs = (ts) => {
    if (ts == null || ts === '') return '';
    if (typeof ts === 'number' && Number.isFinite(ts)) {
      return new Date(ts > 1e12 ? ts : ts * 1000).toLocaleString();
    }
    return String(ts);
  };
  const backupId = statusData?.backup_id ?? null;
  const backupDir = statusData?.backup_dir ?? null;
  const appliedAt = fmtTs(statusData?.applied_at);
  const receipt = statusData?.loaded_session_receipt && typeof statusData.loaded_session_receipt === 'object'
    ? statusData.loaded_session_receipt
    : null;

  const checkItems = [
    { key: 'compare_ok', text: '我已核对优化前后的效果对比，确认新版本更贴合业务需要' },
    ...pendingGates.map((g, i) => ({
      key: `pending_gate_${i}`,
      text: `待人工核实项 ${i + 1}：${formatGateLabel(g)}${g.excerpt ? ` — ${g.excerpt}` : ''}`,
    })),
    { key: 'reload_ack', text: '我了解升级或恢复后需新开对话生效，且旧版已自动备份随时可一键恢复' },
  ];
  const allChecked = checkItems.every((item) => Boolean(checks[item.key]));

  const containerTag = inline ? 'section' : 'aside';
  const drawer = mk(doc, containerTag, {
    class: inline ? 'panel fr-drawer fr-publish-inline' : 'fr-drawer',
    ...(inline
      ? { 'data-publish-panel': 'true' }
      : { role: 'dialog', 'aria-modal': 'true', 'aria-label': '确认效果并升级插件' }),
  });
  drawer.appendChild(mk(doc, 'div', { class: inline ? 'panel-head' : 'fr-between' },
    mk(doc, 'div', {},
      mk(doc, 'h2', { text: inline ? '升级或发布新版本' : '确认效果并升级插件' }),
      ...(inline ? [mk(doc, 'p', { class: 'hint', text: '支持「原地升级当前插件」或「发布为独立新版本」；升级前自动完整备份原版，支持随时一键回滚。' })] : [])),
    inline
      ? (typeof onBackToResult === 'function' ? mk(doc, 'button', { type: 'button', class: 'btn ghost small', text: '← 返回结论与差异', onclick: onBackToResult }) : null)
      : mk(doc, 'button', { type: 'button', class: 'btn ghost small', text: '关闭', onclick: onClose })));
  if (inline) {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-grid3 fr-publish-summary' },
      mk(doc, 'div', { class: 'fr-callout' },
        mk(doc, 'strong', { text: '1. 拟升级 / 发布版本' }),
        mk(doc, 'div', { class: 'hint', text: versionLabel || (targetVer ? `候选版（${targetVer}）` : '推荐候选版') })),
      mk(doc, 'div', { class: 'fr-callout' },
        mk(doc, 'strong', { text: '2. 目标助手插件' }),
        mk(doc, 'div', { class: 'hint', text: `${pluginLabel}（当前 ${currentVer}）` })),
      mk(doc, 'div', { class: `fr-callout ${info.cls}` },
        mk(doc, 'strong', { text: '3. 当前本机生效状态' }),
        mk(doc, 'div', { class: 'hint', text: info.text }))));
    if (typeof onChangePublishMode === 'function') {
      drawer.appendChild(mk(doc, 'div', { class: 'fr-grid2' },
        mk(doc, 'label', { class: `fr-mode-card${publishMode === 'hot' ? ' active' : ''}` },
          mk(doc, 'input', { type: 'radio', name: 'frPublishMode', value: 'hot', checked: publishMode === 'hot', onchange: () => onChangePublishMode('hot') }),
          mk(doc, 'div', {},
            mk(doc, 'strong', { text: '原地升级当前插件（推荐）' }),
            mk(doc, 'div', { class: 'hint', text: '自动完整备份原版并递增版本号，新开对话立即生效，支持随时一键回滚。' }))),
        mk(doc, 'label', { class: `fr-mode-card${publishMode === 'release' ? ' active' : ''}` },
          mk(doc, 'input', { type: 'radio', name: 'frPublishMode', value: 'release', checked: publishMode === 'release', onchange: () => onChangePublishMode('release') }),
          mk(doc, 'div', {},
            mk(doc, 'strong', { text: '发布为独立新版本' }),
            mk(doc, 'div', { class: 'hint', text: '保留本机当前原版不变，经完整门禁与摘要核验后生成独立新版本安装包。' })))));
    }
  }
  if (inline && publishMode === 'release') {
    if (exportNode) drawer.appendChild(exportNode);
    drawer.appendChild(mk(doc, 'p', { class: 'hint', text: '发布为独立新版本不会修改当前本机运行中的助手插件。' }));
    return drawer;
  }
  if (!inline) {
    drawer.appendChild(mk(doc, 'div', { class: `fr-callout ${info.cls}` },
      `${info.text} · ${pluginLabel}（当前版本 ${currentVer}${targetVer ? ` → 升级后 ${targetVer}` : ''}）`));
  }

  if (!handlerReady) {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-callout amber', text: '宿主插件就地升级链路尚未接通（缺少本机升级能力），请先升级 WorkSwarm 宿主或使用独立的离线安装包导出。' }));
  } else if (!accepted) {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-callout rose', text: '升级已禁用：当前运行尚未产生被接纳的优胜版本，不能替换本机插件。' }));
  } else if (stateKey === 'precheck_busy') {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-callout rose', text: '升级已禁用：该助手正在其他对话中运行，请等待结束后再点击「升级前预检」。' }));
  } else if (stateKey === 'precheck_stale') {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-callout amber', text: '升级已禁用：检测到本机插件文件已被外部修改（PLUGIN_REPLACEMENT_STALE），请重新核对后再试。' }));
  } else if (preflightFailed) {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-callout rose', text: `升级前预检未通过：${preflightData?.error ?? pf?.error ?? '不满足就地替换条件'}` }));
  }
  if (errorText) drawer.appendChild(mk(doc, 'div', { class: 'fr-callout rose', text: errorText }));

  if (pf?.evaluated_patch || pf?.host_generated_metadata) {
    const patchFiles = pf.evaluated_patch?.files ?? [];
    const fromVer = pf.host_generated_metadata?.from_version ?? pf.host_generated_metadata?.current_version ?? currentVer;
    const toVer = pf.host_generated_metadata?.to_version ?? pf.host_generated_metadata?.target_version ?? targetVer ?? '待生成';
    drawer.appendChild(mk(doc, 'div', { class: 'fr-grid2' },
      mk(doc, 'div', { class: 'fr-callout' },
        mk(doc, 'strong', { text: `本次优化能力项（共 ${patchFiles.length} 处规则更新）` }),
        mk(doc, 'div', { class: 'hint', text: '已按业务评分标准完成优胜规则合并与合规红线核验，升级后新开对话立即生效。' })),
      mk(doc, 'div', { class: 'fr-callout blue' },
        mk(doc, 'strong', { text: '版本变更与安全保障' }),
        mk(doc, 'div', { class: 'hint', text: `版本号 ${fromVer} → ${toVer} · 已预留原版完整备份，支持随时一键回滚。` }))));
    drawer.appendChild(mk(doc, 'details', { class: 'fold fr-tech-meta-fold' },
      mk(doc, 'summary', {},
        mk(doc, 'span', { text: `展开技术核验详情（${patchFiles.length} 个文件清单与版本校验）` }),
        mk(doc, 'span', { class: 'fr-badge', text: '研发参考' })),
      mk(doc, 'div', { class: 'fold-body' },
        mk(doc, 'div', { class: 'fr-grid2' },
          mk(doc, 'div', { class: 'fr-callout' },
            mk(doc, 'strong', { text: `评估补丁内容（${patchFiles.length} 个文件）` }),
            mk(doc, 'div', { class: 'hint', text: patchFiles.map((f) => f.path).join('、') || '无补丁文件变更' })),
          mk(doc, 'div', { class: 'fr-callout blue' },
            mk(doc, 'strong', { text: '宿主单调版本号（与补丁分离）' }),
            mk(doc, 'div', { class: 'hint', text: `manifest.json: ${fromVer} → ${toVer}` }))))));
  }

  if (!hidePreUpgradeControls) {
    drawer.appendChild(mk(doc, 'div', { class: 'field' },
      mk(doc, 'span', { text: '升级前逐项人工复验（全部勾选后启用升级）' }),
      ...checkItems.map((item) => mk(doc, 'label', { class: 'fr-check-row' },
        mk(doc, 'input', { type: 'checkbox', checked: Boolean(checks[item.key]), onchange: (e) => onToggleCheck?.(item.key, e.target.checked) }),
        mk(doc, 'span', { text: item.text })))));
  }

  if (backupId || receipt) {
    const infoCards = [];
    if (backupId) {
      infoCards.push(mk(doc, 'div', { class: 'fr-callout' },
        mk(doc, 'strong', { text: '自动备份信息（随时可一键恢复）' }),
        mk(doc, 'div', { class: 'hint', text: `备份编号：${backupId}${appliedAt ? ` · 升级时间：${appliedAt}` : ''}` }),
        backupDir ? mk(doc, 'div', { class: 'hint', text: `备份位置：${backupDir}` }) : null));
    }
    if (receipt) {
      const fp = receipt.fingerprint ? String(receipt.fingerprint).slice(0, 12) : null;
      const loadedAtTxt = fmtTs(receipt.loaded_at);
      infoCards.push(mk(doc, 'div', { class: 'fr-callout green' },
        mk(doc, 'strong', { text: '新对话热加载回执' }),
        mk(doc, 'div', { class: 'hint', text: `生效版本：${receipt.loaded_version ?? targetVer ?? '新版'}${receipt.session_id ? ` · 会话：${receipt.session_id}` : ''}` }),
        mk(doc, 'div', { class: 'hint', text: `${loadedAtTxt ? `生效时间：${loadedAtTxt}` : ''}${fp ? `${loadedAtTxt ? ' · ' : ''}指纹：${fp}` : ''}` })));
    }
    drawer.appendChild(mk(doc, 'div', { class: infoCards.length > 1 ? 'fr-grid2' : 'field' }, ...infoCards));
  }

  if ((stateKey === 'installed_pending_reload' || stateKey === 'loaded_in_new_session') && typeof onOpenNewChat === 'function') {
    drawer.appendChild(mk(doc, 'div', { class: 'fr-callout blue' },
      mk(doc, 'strong', { text: stateKey === 'loaded_in_new_session' ? '新版助手已在 WorkSwarm 新对话中生效' : '下一步：去 WorkSwarm 新开对话试用新版（无需重启）' }),
      mk(doc, 'div', { class: 'hint', text: '① 点击下方按钮立即新开对话体验优化后效果；② 返回本页时系统会自动刷新并点亮绿色生效回执。' }),
      mk(doc, 'div', { class: 'lab-actions', style: 'margin-top:6px' },
        mk(doc, 'button', { type: 'button', class: 'btn primary small', 'data-action': 'open-new-chat', text: '去 WorkSwarm 新开对话试用新版', onclick: onOpenNewChat }))));
  }

  const rollbackConfirmBox = mk(doc, 'div', { class: 'fr-callout rose', hidden: true });
  const showRollbackConfirm = () => {
    rollbackConfirmBox.hidden = false;
    rollbackConfirmBox.replaceChildren(
      mk(doc, 'strong', { text: `确认恢复原版？（将还原备份 ${backupId || ''} 并需新开对话生效）` }),
      mk(doc, 'div', { class: 'lab-actions', style: 'margin-top:6px' },
        mk(doc, 'button', { type: 'button', class: 'btn small lab-error', 'data-action': 'confirm-rollback', text: '确认恢复原版', onclick: () => { rollbackConfirmBox.hidden = true; onRollback?.(); } }),
        mk(doc, 'button', { type: 'button', class: 'btn ghost small', text: '取消', onclick: () => { rollbackConfirmBox.hidden = true; } })));
  };

  drawer.appendChild(mk(doc, 'div', { class: 'lab-actions' },
    ...(!hidePreUpgradeControls ? [
      mk(doc, 'button', { type: 'button', class: 'btn ghost small', disabled: !handlerReady || busy, text: '升级前预检', onclick: onPreflight }),
      mk(doc, 'button', { type: 'button', class: 'btn primary small', disabled: !allChecked || blocked, text: targetVer ? `确认升级插件（升至 ${targetVer}）` : '确认升级插件', onclick: onApply }),
    ] : []),
    mk(doc, 'button', { type: 'button', class: 'btn ghost small', disabled: !handlerReady || busy, text: '刷新生效状态', onclick: onRefreshStatus }),
    mk(doc, 'button', { type: 'button', class: 'btn small lab-error', disabled: !backupId || busy, text: '一键恢复原版', onclick: showRollbackConfirm })));
  drawer.appendChild(rollbackConfirmBox);

  drawer.appendChild(mk(doc, 'p', { class: 'hint', text: inline ? '就地升级与独立版本导出相互独立，旧版自动备份且版本号单调递增不复用。' : `运行记录 ${runId} · 就地升级与离线 ZIP 导出相互独立，升级版本号单调递增不复用。` }));
  return drawer;
}
