// Universal business-friendly renderers (zero innerHTML, pure DOM construction).

export const BIZ_FIELD_LABELS = {
  wechat_script: '微信沟通话术',
  wechat: '微信沟通话术',
  meeting_opener: '面谈开场白',
  meeting: '面谈话术',
  phone_followup: '电话跟进要点',
  phone: '电话跟进话术',
  risk_and_compliance: '风险与合规提示',
  risk_warning: '风险提示',
  next_actions: '下一步跟进建议',
  next_action: '下一步建议动作',
  compliance_disclosure: '合规披露核验',
  risk_disclosure: '合规披露核验',
  channel: '沟通渠道',
  reply: '建议回复话术',
  summary: '核心摘要',
  recommendation: '配置建议',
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

function appendInlineMd(doc, parent, text) {
  const parts = String(text).split(/(\*\*[^*]+\*\*)/g);
  for (const p of parts) {
    if (p.startsWith('**') && p.endsWith('**')) parent.appendChild(mk(doc, 'strong', { text: p.slice(2, -2) }));
    else if (p) parent.appendChild(doc.createTextNode(p));
  }
}

function parseTableCells(line) {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((c) => c.trim());
}

function isTableSeparator(line) {
  if (!line.includes('|')) return false;
  const cells = parseTableCells(line);
  return cells.length >= 2 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

export function renderBizMarkdown(doc, text) {
  const box = mk(doc, 'div', { class: 'fr-md-view' });
  const lines = String(text ?? '').replace(/\r\n/g, '\n').split('\n');
  let ul = null;
  for (let i = 0; i < lines.length; i += 1) {
    const ln = lines[i].trim();
    if (!ln) { ul = null; continue; }
    if (ln.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1].trim())) {
      ul = null;
      const headers = parseTableCells(ln);
      const thead = mk(doc, 'thead', {}, mk(doc, 'tr', {}, ...headers.map((h) => {
        const th = mk(doc, 'th');
        appendInlineMd(doc, th, h);
        return th;
      })));
      const tbody = mk(doc, 'tbody');
      i += 2;
      while (i < lines.length) {
        const rowLn = lines[i].trim();
        if (!rowLn || !rowLn.includes('|')) { i -= 1; break; }
        const cells = parseTableCells(rowLn);
        const tr = mk(doc, 'tr');
        for (let c = 0; c < Math.max(headers.length, cells.length); c += 1) {
          const td = mk(doc, 'td');
          appendInlineMd(doc, td, cells[c] ?? '');
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
        i += 1;
      }
      box.appendChild(mk(doc, 'div', { class: 'lab-table-scroll' }, mk(doc, 'table', { class: 'lab-table' }, thead, tbody)));
      continue;
    }
    if (/^#{1,6}\s+/.test(ln)) {
      ul = null;
      box.appendChild(mk(doc, 'h4', { text: ln.replace(/^#+\s*/, '') }));
    } else if (/^[-*]\s+/.test(ln)) {
      if (!ul) { ul = mk(doc, 'ul'); box.appendChild(ul); }
      const li = mk(doc, 'li');
      appendInlineMd(doc, li, ln.slice(2));
      ul.appendChild(li);
    } else if (/^>\s*/.test(ln)) {
      ul = null;
      const q = mk(doc, 'div', { class: 'fr-callout' });
      appendInlineMd(doc, q, ln.replace(/^>\s*/, ''));
      box.appendChild(q);
    } else {
      ul = null;
      const p = mk(doc, 'p');
      appendInlineMd(doc, p, ln);
      box.appendChild(p);
    }
  }
  return box;
}

export function tryParseBizJson(raw) {
  if (raw && typeof raw === 'object') return raw;
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed.startsWith('{') && !trimmed.startsWith('[')) return null;
  try {
    const parsed = JSON.parse(trimmed);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

export function renderBizContent(doc, raw, { isImproved = false, showRawJson = false } = {}) {
  const parsed = tryParseBizJson(raw);
  if (parsed && showRawJson) {
    return mk(doc, 'pre', { class: 'lab-pre', 'data-view': 'raw-json', text: JSON.stringify(parsed, null, 2) });
  }
  if (!parsed) return renderBizMarkdown(doc, raw);
  const wrap = mk(doc, 'div', { class: 'fr-biz-card', 'data-view': 'biz-json' });
  const entries = Array.isArray(parsed) ? parsed.map((v, i) => [`第 ${i + 1} 项`, v]) : Object.entries(parsed);
  for (const [k, v] of entries) {
    const label = BIZ_FIELD_LABELS[k] || k;
    const isHi = isImproved && ['next_actions', 'next_action', 'risk_and_compliance', 'compliance_disclosure', 'risk_disclosure'].includes(k);
    const sec = mk(doc, 'div', { class: `fr-biz-sec${isHi ? ' highlight' : ''}` });
    sec.appendChild(mk(doc, 'div', { class: 'fr-biz-k' },
      mk(doc, 'span', { text: label }),
      isHi ? mk(doc, 'span', { class: 'fr-badge green', text: '优化亮点' }) : null));
    if (Array.isArray(v)) {
      sec.appendChild(mk(doc, 'ul', {}, ...v.map((it) => mk(doc, 'li', { text: typeof it === 'object' ? JSON.stringify(it) : String(it) }))));
    } else if (typeof v === 'boolean') {
      sec.appendChild(mk(doc, 'span', { class: `fr-badge ${v ? 'green' : ''}`.trim(), text: v ? '是' : '否' }));
    } else if (v && typeof v === 'object') {
      sec.appendChild(renderBizContent(doc, v, { isImproved, showRawJson: false }));
    } else {
      sec.appendChild(mk(doc, 'div', { text: v == null ? '未提供' : String(v) }));
    }
    wrap.appendChild(sec);
  }
  return wrap;
}

export function renderDialogueComparison(doc, baselineTurns = [], candidateTurns = [], {
  candidateLabel = '当前版本',
  showRawJson = false,
  onToggleRaw = null,
} = {}) {
  const wrap = mk(doc, 'div', { class: 'lab-panel-body' });
  if (typeof onToggleRaw === 'function') {
    wrap.appendChild(mk(doc, 'div', { class: 'fr-between' },
      mk(doc, 'span', { class: 'hint', text: '左右双栏逐轮对比：左栏为优化前原版，右栏为当前选中版本' }),
      mk(doc, 'button', { type: 'button', class: 'btn ghost small', text: showRawJson ? '返回结构化内容视图' : '查看原始 JSON（技术视图）', onclick: onToggleRaw })));
  }
  const mkCol = (turns, title, improved) => {
    const col = mk(doc, 'div', { class: `fr-chat-col${improved ? ' improved' : ''}` },
      mk(doc, 'strong', { text: title }));
    for (let i = 0; i < turns.length; i += 1) {
      const t = turns[i] || {};
      const idx = t.turn_index ?? t.idx ?? (i + 1);
      if (t.user || t.prompt) {
        col.appendChild(mk(doc, 'div', { class: 'fr-bubble user' },
          mk(doc, 'div', { class: 'hint', text: `第 ${idx} 轮 · 业务提问` }),
          mk(doc, 'div', { text: t.user ?? t.prompt })));
      }
      col.appendChild(mk(doc, 'div', { class: 'fr-bubble' },
        mk(doc, 'div', { class: 'hint', text: `第 ${idx} 轮 · 助手回复` }),
        renderBizContent(doc, t.output ?? t.reply ?? t.text ?? '', { isImproved: improved, showRawJson })));
    }
    return col;
  };
  wrap.appendChild(mk(doc, 'div', { class: 'fr-grid2' },
    mkCol(baselineTurns, '优化前（原始版本）', false),
    mkCol(candidateTurns, `当前查看（${candidateLabel}）`, true)));
  return wrap;
}

export function renderRowAlignedDialogueDiff(doc, baselineTurns = [], candidateTurns = [], dlgDiff = {}, opts = {}) {
  const {
    candidateLabel = '当前版本',
    baselineScore = null,
    candidateScore = null,
    totalDelta = 0,
    activeIsBaseline = false,
    filterMode = 'changed',
    onChangeFilter = null,
    showRawJson = false,
    onToggleRaw = null,
  } = opts;
  const count = Math.max(baselineTurns.length, candidateTurns.length, dlgDiff.turns?.length ?? 0);
  const changedIndices = dlgDiff.changedTurnIndices ?? [];
  const unchangedIndices = dlgDiff.unchangedTurnIndices ?? [];
  const totalTurns = dlgDiff.totalTurns ?? count;
  const canFilter = !activeIsBaseline && changedIndices.length > 0 && changedIndices.length < totalTurns;
  const effectiveMode = canFilter ? filterMode : 'all';

  const wrap = mk(doc, 'div', { class: 'lab-panel-body' });

  // Toolbar: legend + filter pills + raw JSON toggle
  const legendNode = (!activeIsBaseline && changedIndices.length > 0)
    ? mk(doc, 'div', { class: 'fr-compare-legend' },
      mk(doc, 'span', { class: 'fr-legend-dot' }, mk(doc, 'span', { class: 'fr-swatch fix' }), '原版待改进 / 差异表述'),
      mk(doc, 'span', { class: 'fr-legend-dot' }, mk(doc, 'span', { class: 'fr-swatch add' }), '候选版新增 / 强化表述'))
    : mk(doc, 'span', { class: 'hint', text: activeIsBaseline ? '当前查看原版基线，切换右侧版本可对比业务输出差异' : '各轮对话表述与原版整体接近' });

  const filterBar = mk(doc, 'div', { class: 'fr-filter-pills' },
    ...(canFilter ? [
      mk(doc, 'button', {
        type: 'button',
        class: 'fr-filter-pill',
        'data-turn-filter': 'changed',
        'aria-pressed': String(effectiveMode === 'changed'),
        text: `只看核心变化轮次 (${changedIndices.length}/${totalTurns} 轮)`,
        onclick: () => onChangeFilter?.('changed'),
      }),
      mk(doc, 'button', {
        type: 'button',
        class: 'fr-filter-pill',
        'data-turn-filter': 'all',
        'aria-pressed': String(effectiveMode === 'all'),
        text: `显示全部 ${totalTurns} 轮原文`,
        onclick: () => onChangeFilter?.('all'),
      }),
    ] : []),
    ...(typeof onToggleRaw === 'function' ? [
      mk(doc, 'button', {
        type: 'button',
        class: 'btn ghost small',
        text: showRawJson ? '返回结构化内容视图' : '查看原始 JSON',
        onclick: onToggleRaw,
      }),
    ] : []));

  wrap.appendChild(mk(doc, 'div', { class: 'fr-compare-toolbar' }, legendNode, filterBar));

  // Column headers
  const rightClass = !activeIsBaseline && totalDelta > 0 ? 'after' : 'neutral';
  const deltaText = activeIsBaseline
    ? '基线'
    : totalDelta > 0 ? `+${totalDelta} 分` : totalDelta < 0 ? `${totalDelta} 分` : '持平';
  const deltaBadgeCls = !activeIsBaseline && totalDelta > 0 ? 'green' : !activeIsBaseline && totalDelta < 0 ? 'rose' : '';
  wrap.appendChild(mk(doc, 'div', { class: 'fr-col-headers' },
    mk(doc, 'div', { class: 'fr-col-head-box before' },
      mk(doc, 'span', { text: `优化前 · 原版 B0${baselineScore != null ? `（${baselineScore} 分）` : ''}` }),
      mk(doc, 'span', { class: 'fr-badge amber', text: '基线' })),
    mk(doc, 'div', { class: `fr-col-head-box ${rightClass}` },
      mk(doc, 'span', { text: activeIsBaseline ? '原版基线 B0' : `优化后 · ${candidateLabel}${candidateScore != null ? `（${candidateScore} 分）` : ''}` }),
      mk(doc, 'span', { class: `fr-badge ${deltaBadgeCls}`.trim(), text: deltaText }))));

  // Row-aligned turns
  for (let i = 0; i < count; i += 1) {
    const bTurn = baselineTurns[i] || {};
    const cTurn = candidateTurns[i] || {};
    const tDiff = dlgDiff.turns?.[i] || { index: i + 1, isChanged: false, changePct: 0, addedHighlights: [], removedHighlights: [] };
    const turnIdx = tDiff.index ?? cTurn.turn_index ?? bTurn.turn_index ?? (i + 1);
    const fullPrompt = String(cTurn.prompt ?? cTurn.user ?? bTurn.prompt ?? bTurn.user ?? '').replace(/\s+/g, ' ').trim();
    const isCollapsed = effectiveMode === 'changed' && !tDiff.isChanged;
    const bRaw = bTurn.output ?? bTurn.reply ?? bTurn.text ?? '';
    const cRaw = cTurn.output ?? cTurn.reply ?? cTurn.text ?? '';

    const leftCellKids = [];
    if (!activeIsBaseline && tDiff.removedHighlights?.length) {
      leftCellKids.push(mk(doc, 'div', { class: 'fr-diff-weak' },
        mk(doc, 'span', { class: 'fr-diff-weak-tag', text: '原版差异点' }),
        tDiff.removedHighlights.join('；')));
    }
    leftCellKids.push(renderBizContent(doc, bRaw, { isImproved: false, showRawJson }));

    const rightCellKids = [];
    if (!activeIsBaseline && tDiff.addedHighlights?.length) {
      rightCellKids.push(mk(doc, 'div', { class: 'fr-diff-ins' },
        mk(doc, 'span', { class: 'fr-diff-ins-tag', text: '新版新增/强化' }),
        tDiff.addedHighlights.join('；')));
    }
    rightCellKids.push(renderBizContent(doc, cRaw, { isImproved: !activeIsBaseline && totalDelta > 0, showRawJson }));

    wrap.appendChild(mk(doc, 'article', {
      class: `fr-turn-row${tDiff.isChanged ? ' is-key' : ''}${isCollapsed ? ' collapsed' : ''}`,
      'data-turn-index': String(turnIdx),
      'data-turn-changed': String(Boolean(tDiff.isChanged)),
    },
      mk(doc, 'div', { class: 'fr-turn-row-bar' },
        mk(doc, 'span', { class: 'fr-turn-prompt', text: `第 ${turnIdx} 轮提问：${fullPrompt || '—'}` }),
        mk(doc, 'div', { style: 'display:flex;gap:6px;align-items:center' },
          mk(doc, 'span', { class: `fr-badge ${tDiff.isChanged ? 'green' : ''}`.trim(), text: tDiff.isChanged ? '★ 核心变化轮' : '与原版基本一致' }),
          mk(doc, 'span', { class: 'fr-badge', text: `改动度 ${tDiff.changePct ?? 0}%` }))),
      mk(doc, 'div', { class: 'fr-turn-grid' },
        mk(doc, 'div', { class: 'fr-turn-cell' }, ...leftCellKids),
        mk(doc, 'div', { class: 'fr-turn-cell' }, ...rightCellKids))));
  }

  if (effectiveMode === 'changed' && unchangedIndices.length > 0) {
    wrap.appendChild(mk(doc, 'button', {
      type: 'button',
      class: 'fr-collapsed-turns-bar',
      'data-action': 'expand-all-turns',
      onclick: () => onChangeFilter?.('all'),
    },
      mk(doc, 'span', { text: `已默认收起 ${unchangedIndices.length} 轮与原版基本一致的对话（第 ${unchangedIndices.join('、')} 轮）` }),
      mk(doc, 'span', { style: 'color:var(--fr-blue)', text: `点击展开全部 ${totalTurns} 轮原文 ▾` })));
  }

  return wrap;
}

const HTML_MARKER_RE = /<!doctype\s+html|<html\b|<body\b|<div\b|<section\b|<article\b|<table\b|<h[1-6]\b|<p\b|<main\b|<header\b|<style\b/i;

function isHtmlReport({ text = '', artifactId = '', outputKind = '', mediaType = '' } = {}) {
  const name = String(artifactId || '').toLowerCase();
  const kind = String(outputKind || '').toLowerCase();
  const mime = String(mediaType || '').toLowerCase();
  if (/\.(md|markdown|txt)$/i.test(name)) return false;
  if (kind === 'markdown' || kind === 'text' || mime.includes('text/markdown') || mime.includes('text/plain')) return false;
  if (HTML_MARKER_RE.test(String(text || ''))) return true;
  if (!String(text || '').trim() && (/\.(html|htm)$/i.test(name) || kind === 'html' || mime.includes('text/html'))) return true;
  return false;
}

export function renderReportSandbox(doc, {
  baselineHtml = '',
  candidateHtml = '',
  candidateLabel = '当前版本',
  summary = '',
  onDownload = null,
  baselineArtifactId = '',
  candidateArtifactId = '',
  outputKind = '',
  baselineMediaType = '',
  candidateMediaType = '',
} = {}) {
  const wrap = mk(doc, 'div', { class: 'lab-panel-body' });
  const bIsHtml = isHtmlReport({ text: baselineHtml, artifactId: baselineArtifactId, outputKind, mediaType: baselineMediaType });
  const cIsHtml = isHtmlReport({ text: candidateHtml, artifactId: candidateArtifactId, outputKind, mediaType: candidateMediaType });
  const anyHtml = bIsHtml || cIsHtml;
  wrap.appendChild(mk(doc, 'div', { class: 'fr-between fr-callout green' },
    mk(doc, 'span', { text: `${summary ? `核心改善：${summary} · ` : ''}${anyHtml ? '内嵌预览已隔离脚本，保障工作台安全' : '已按文档结构与表格排版渲染，左右双栏对照更清晰'}` }),
    typeof onDownload === 'function'
      ? mk(doc, 'button', { type: 'button', class: 'btn small primary', text: anyHtml ? '安全下载完整报告 (.html)' : '安全下载完整报告', onclick: onDownload })
      : null));
  const mkPane = (label, content, asHtml) => {
    let body;
    if (!content) {
      body = mk(doc, 'div', { class: 'fr-callout', text: '尚未加载该版本报告内容' });
    } else if (asHtml) {
      body = mk(doc, 'iframe', { sandbox: '', srcdoc: content, title: label, style: 'width:100%;height:420px;border:1px solid var(--border);border-radius:8px;background:#fff' });
    } else {
      body = mk(doc, 'div', { class: 'fr-report-md', style: 'max-height:520px;overflow:auto;padding:14px;border:1px solid var(--border);border-radius:8px;background:var(--surface)' }, renderBizMarkdown(doc, content));
    }
    return mk(doc, 'div', { class: 'field' }, mk(doc, 'span', { text: label }), body);
  };
  wrap.appendChild(mk(doc, 'div', { class: 'fr-grid2' },
    mkPane('优化前（原始版本）', baselineHtml, bIsHtml),
    mkPane(`当前查看（${candidateLabel}）`, candidateHtml, cIsHtml)));
  return wrap;
}
