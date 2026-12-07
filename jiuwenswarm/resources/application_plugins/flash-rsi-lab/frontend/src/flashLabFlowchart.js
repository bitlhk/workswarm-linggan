// Pure SVG interactive flowchart LR for Flash RSI evolution decisions.
import { formatCardRejectionReason, formatDecisionText, formatVersionBizTitle } from './flashLabPresentation.js';
import { computeDimensionDiffs, extractProposalSummary } from './flashLabDiffSummary.js';
// Zero innerHTML; hover updates CSS classes in-place without triggering full re-render.

const SVG_NS = 'http://www.w3.org/2000/svg';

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

function getLineage(versions, targetRef) {
  const nodes = new Set(), edges = new Set();
  const walk = (ref) => {
    if (!ref || nodes.has(ref)) return;
    nodes.add(ref);
    const v = versions.find((x) => x.ref === ref);
    if (!v) return;
    if (v.parentRef) { edges.add(`${v.parentRef}->${v.ref}`); walk(v.parentRef); }
    if (v.secondaryParentRef) { edges.add(`${v.secondaryParentRef}->${v.ref}`); walk(v.secondaryParentRef); }
  };
  walk(targetRef);
  return { nodes, edges };
}

export function applyLineageClasses(versions, canvas, focusRef) {
  const lin = getLineage(versions, focusRef);
  canvas.querySelectorAll('.fr-node[data-node-id]').forEach((n) => {
    n.classList.toggle('dimmed', !lin.nodes.has(n.dataset.nodeId));
  });
  canvas.querySelectorAll('.fr-edge[data-edge-key]').forEach((e) => {
    e.classList.toggle('dimmed', !lin.edges.has(e.dataset.edgeKey));
  });
  canvas.querySelectorAll('.fr-edge-orb[data-edge-key]').forEach((o) => {
    o.classList.toggle('dimmed', !lin.edges.has(o.dataset.edgeKey));
  });
}

const RUNTIME_ERR_RE = /NATIVE_PROCESS_FAILED|RUNTIME_ERROR|mcp\s*server|server_config=|cleanup_errors|LLM stream timeout|APIConnectionError/i;

function nodeVisualState(v) {
  if (v.selected) return { cls: 'selected', badgeText: v.elitismRetained ? '沿用优版·推荐' : '推荐采用', badgeCls: 'blue' };
  if (v.round === 0) return { cls: 'baseline', badgeText: '原始基线', badgeCls: '' };
  if (v.vetoed) {
    if (RUNTIME_ERR_RE.test(String(v.rejectionReason ?? ''))) {
      return { cls: 'vetoed', badgeText: '执行异常·已隔离', badgeCls: 'amber' };
    }
    return { cls: 'vetoed', badgeText: v.rejectionReason ? '红线/格式否决' : '红线否决', badgeCls: 'rose' };
  }
  if (v.roundStatus === 'accepted') return { cls: 'accepted', badgeText: '本轮入围', badgeCls: 'green' };
  return { cls: 'pruned', badgeText: '合规未入选', badgeCls: '' };
}

export function renderEvolutionFlowchart(doc, versions = [], { selectedRef = null, onSelect = null } = {}) {
  const rounds = [...new Set(versions.map((v) => v.round ?? 0))].sort((a, b) => a - b);
  const colGap = 408, colLeft = 20, nodeW = 340, rowPitch = 216;
  const colX = Object.fromEntries(rounds.map((r, i) => [r, colLeft + i * colGap]));
  const rowCounts = Object.fromEntries(rounds.map((r) => [r, 0]));
  const fallbackPos = {};
  for (const v of versions) {
    const r = v.round ?? 0;
    fallbackPos[v.ref] = { x: colX[r], y: 68 + (rowCounts[r]++) * rowPitch, w: nodeW, h: 192 };
  }
  const hasElitism = versions.some((v) => v.elitismRetained);
  const activeRef = selectedRef || versions.find((v) => v.selected)?.ref || versions[0]?.ref || null;

  const svg = doc.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', 'fr-graph-svg');
  const colsWrap = mk(doc, 'div', { class: 'fr-graph-cols' });
  const canvas = mk(doc, 'div', { class: 'fr-graph-canvas fr-graph-adaptive' }, svg, colsWrap);
  const nodeEls = new Map();

  const baselineVer = versions.find((x) => x.round === 0 || x.label === 'baseline') || versions[0] || null;
  for (const r of rounds) {
    const title = r === 0 ? '原始版本' : `第 ${r} 轮探索`;
    const sub = r === 0 ? '优化前基准' : (r === rounds[rounds.length - 1] && hasElitism ? '未超越·沿用优版' : '思路并行对比');
    const col = mk(doc, 'div', { class: 'fr-round-col', 'data-round-col': String(r) },
      mk(doc, 'div', { class: 'fr-col-pill' },
        mk(doc, 'span', { text: title }), mk(doc, 'span', { class: 'hint', text: sub })));
    for (const v of versions.filter((x) => (x.round ?? 0) === r)) {
      const vis = nodeVisualState(v);
      const scoreTxt = v.total == null ? '未完成评分' : String(v.total);
      const ch = v.decisionChain ?? {};
      const diff = computeDimensionDiffs(baselineVer, v);
      const isBase = !baselineVer || v.ref === baselineVer.ref || v.round === 0;
      const deltaChip = (!isBase && v.total != null && diff.baselineTotal != null)
        ? mk(doc, 'span', {
          class: `fr-badge ${diff.totalDelta > 0 ? 'green' : diff.totalDelta < 0 ? 'rose' : ''}`.trim(),
          text: diff.totalDelta > 0 ? `较原版 +${diff.totalDelta}` : diff.totalDelta < 0 ? `较原版 ${diff.totalDelta}` : '与原版持平',
        })
        : null;
      const dimChipNodes = isBase
        ? (diff.unchangedBelowMax.length
          ? diff.unchangedBelowMax.map((d) => mk(doc, 'span', { class: 'fr-dim-chip', text: `${d.name} ${d.candidateScore}/${d.maxScore}` }))
          : [mk(doc, 'span', { class: 'fr-dim-chip', text: '所有维度均为基线起点' })])
        : (diff.changedChips.length
          ? [
            mk(doc, 'span', { class: 'fr-dim-chips-lbl', text: '分项变化：' }),
            ...diff.changedChips.map((chipTxt) => mk(doc, 'span', {
              class: `fr-dim-chip${chipTxt.includes('+') ? ' up' : chipTxt.includes('-') ? ' down' : ''}`,
              text: chipTxt,
            })),
          ]
          : [mk(doc, 'span', {
            class: 'fr-dim-chip',
            text: v.total == null
              ? formatCardRejectionReason(v.rejectionReason || ch.selection_rationale || '未完成有效评分')
              : '各维度分值与原版持平',
          })]);
      const opLabel = (v.operator === 'task_patch' || v.operatorLabel === 'task_patch')
        ? '单轮快速补丁'
        : (v.operatorLabel || '');
      const rawTitle = formatVersionBizTitle(v);
      const titleTxt = (v.operator === 'task_patch' && /\btask_patch\b/i.test(rawTitle))
        ? rawTitle.replace(/\btask_patch\b/gi, '单轮快速补丁')
        : rawTitle;
      const proposalText = !isBase ? extractProposalSummary(v) : '';
      const rawFallbackReason = ch.selection_rationale || ch.decision || v.rejectionReason || opLabel || '';
      const safeFallbackReason = RUNTIME_ERR_RE.test(String(v.rejectionReason ?? '')) || RUNTIME_ERR_RE.test(String(rawFallbackReason))
        ? formatCardRejectionReason(v.rejectionReason || rawFallbackReason)
        : formatDecisionText(rawFallbackReason);
      const desc = (isBase && diff.unchangedBelowMax.length)
        ? `优化重点：优先突破 ${diff.unchangedBelowMax.map((d) => d.name).join('、')}`
        : proposalText
          ? `优化重点 · 改法：${proposalText}`
          : safeFallbackReason;

      const nodeBtn = mk(doc, 'button', {
        type: 'button',
        class: `fr-node ${vis.cls}`,
        'data-node-id': v.ref,
        'data-version-node': v.versionId ?? v.ref,
        'aria-pressed': String(activeRef === v.ref),
        onclick: () => { if (typeof onSelect === 'function') onSelect(v.ref); },
        onmouseenter: () => applyLineageClasses(versions, canvas, v.ref),
        onmouseleave: () => applyLineageClasses(versions, canvas, activeRef),
      },
        mk(doc, 'div', { class: 'fr-between', style: 'gap:8px;flex-wrap:nowrap' },
          mk(doc, 'span', { class: 'fr-node-title', text: titleTxt }),
          mk(doc, 'span', { class: `fr-badge ${vis.badgeCls}`, text: vis.badgeText })),
        mk(doc, 'div', { class: 'fr-between', style: 'gap:8px;align-items:center;flex-wrap:wrap' },
          mk(doc, 'div', { class: 'fr-row', style: 'gap:6px;align-items:baseline' },
            mk(doc, 'span', { class: 'fr-node-score', text: scoreTxt }),
            deltaChip),
          mk(doc, 'span', { class: 'fr-op-tag', text: opLabel })),
        mk(doc, 'div', { class: 'fr-dim-chips' }, ...dimChipNodes),
        mk(doc, 'div', { class: 'fr-node-desc', text: desc }));
      nodeEls.set(v.ref, nodeBtn);
      col.appendChild(nodeBtn);
    }
    colsWrap.appendChild(col);
  }

  const win = doc.defaultView;
  let ro = null;
  canvas._cleanup = () => {
    try { ro?.disconnect(); } catch { /* Ignore observer cleanup errors. */ }
  };
  const drawDynamicEdges = () => {
    const cRect = typeof canvas.getBoundingClientRect === 'function' ? canvas.getBoundingClientRect() : null;
    const cOriginX = cRect ? cRect.left + (canvas.clientLeft || 0) : 0;
    const cOriginY = cRect ? cRect.top + (canvas.clientTop || 0) : 0;
    const nodeRects = new Map();
    let hasDomRect = false;
    for (const [ref, elNode] of nodeEls.entries()) {
      const r = typeof elNode.getBoundingClientRect === 'function' ? elNode.getBoundingClientRect() : null;
      if (r && r.width > 0 && r.height > 0 && cRect && cRect.width > 0) {
        hasDomRect = true;
        nodeRects.set(ref, {
          x: r.left - cOriginX,
          y: r.top - cOriginY,
          w: r.width,
          h: r.height,
        });
      }
    }
    const measured = hasDomRect || Boolean(canvas.scrollWidth > 0 && [...nodeEls.values()].some((n) => n.offsetWidth > 0));
    const maxY = Math.max(220, ...Object.values(fallbackPos).map((p) => p.y));
    const maxRectRight = hasDomRect ? Math.max(0, ...[...nodeRects.values()].map((r) => r.x + r.w + 24)) : 0;
    const maxRectBottom = hasDomRect ? Math.max(0, ...[...nodeRects.values()].map((r) => r.y + r.h + 24)) : 0;
    const stageW = measured
      ? Math.max(canvas.scrollWidth || 0, colsWrap.scrollWidth || 0, Math.ceil(cRect?.width || 0), Math.ceil(maxRectRight))
      : Math.max(720, colLeft * 2 + rounds.length * nodeW + Math.max(0, rounds.length - 1) * (colGap - nodeW));
    const stageH = measured
      ? Math.max(canvas.scrollHeight || 0, colsWrap.scrollHeight || 0, Math.ceil(cRect?.height || 0), Math.ceil(maxRectBottom))
      : (maxY + 210);
    svg.setAttribute('width', String(stageW));
    svg.setAttribute('height', String(stageH));
    svg.setAttribute('viewBox', `0 0 ${stageW} ${stageH}`);

    const defs = doc.createElementNS(SVG_NS, 'defs');
    [['fr-arr-blue', 'var(--fr-blue)'], ['fr-arr-green', 'var(--fr-green)'], ['fr-arr-rose', 'var(--fr-rose)'], ['fr-arr-gray', 'var(--fr-neutral-border)'], ['fr-arr-teal', 'var(--fr-teal)']].forEach(([id, fill]) => {
      const mkEl = doc.createElementNS(SVG_NS, 'marker');
      mkEl.setAttribute('id', id); mkEl.setAttribute('viewBox', '0 0 10 10'); mkEl.setAttribute('refX', '8'); mkEl.setAttribute('refY', '5');
      mkEl.setAttribute('markerWidth', '6'); mkEl.setAttribute('markerHeight', '6'); mkEl.setAttribute('orient', 'auto-start-reverse');
      const pt = doc.createElementNS(SVG_NS, 'path'); pt.setAttribute('d', 'M 0 1.5 L 8.5 5 L 0 8.5 z'); pt.setAttribute('fill', fill);
      mkEl.appendChild(pt); defs.appendChild(mkEl);
    });

    const lin = getLineage(versions, activeRef);
    const svgKids = [defs];

    const boxOf = (ref) => {
      if (nodeRects.has(ref)) return nodeRects.get(ref);
      const elNode = nodeEls.get(ref);
      if (measured && elNode && elNode.offsetWidth > 0) {
        let left = 0;
        let top = 0;
        let cur = elNode;
        while (cur && cur !== canvas) {
          left += cur.offsetLeft || 0;
          top += cur.offsetTop || 0;
          cur = cur.offsetParent;
        }
        return { x: left, y: top, w: elNode.offsetWidth, h: elNode.offsetHeight };
      }
      return fallbackPos[ref];
    };

    const addEdge = (fromRef, toRef, stroke, dash, width, marker, yRatio = 0.5) => {
      const fr = boxOf(fromRef), to = boxOf(toRef);
      if (!fr || !to) return;
      const x1 = fr.x + fr.w, y1 = fr.y + fr.h * yRatio, x2 = to.x - 5, y2 = to.y + to.h * yRatio, mx = (x1 + x2) / 2;
      const d = `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
      const key = `${fromRef}->${toRef}`;
      const dim = !lin.edges.has(key);

      const basePath = doc.createElementNS(SVG_NS, 'path');
      basePath.setAttribute('class', `fr-edge${dim ? ' dimmed' : ''}`);
      basePath.setAttribute('data-edge-key', key);
      basePath.setAttribute('d', d);
      basePath.setAttribute('fill', 'none');
      basePath.setAttribute('stroke', stroke);
      basePath.setAttribute('stroke-width', String(width));
      if (dash) basePath.setAttribute('stroke-dasharray', dash);
      if (marker) basePath.setAttribute('marker-end', `url(#${marker})`);
      svgKids.push(basePath);

      const flowPath = doc.createElementNS(SVG_NS, 'path');
      flowPath.setAttribute('class', `fr-edge fr-edge-flow${dim ? ' dimmed' : ''}`);
      flowPath.setAttribute('data-edge-key', key);
      flowPath.setAttribute('d', d);
      flowPath.setAttribute('fill', 'none');
      flowPath.setAttribute('stroke', stroke);
      flowPath.setAttribute('stroke-width', String(width));
      svgKids.push(flowPath);

      const orb = doc.createElementNS(SVG_NS, 'circle');
      orb.setAttribute('class', `fr-edge-orb${dim ? ' dimmed' : ''}`);
      orb.setAttribute('data-edge-key', key);
      orb.setAttribute('r', width > 2 ? '3.8' : '2.6');
      orb.setAttribute('fill', stroke);
      const motion = doc.createElementNS(SVG_NS, 'animateMotion');
      motion.setAttribute('dur', width > 2 ? '1.8s' : '2.8s');
      motion.setAttribute('repeatCount', 'indefinite');
      motion.setAttribute('path', d);
      orb.appendChild(motion);
      svgKids.push(orb);
    };

    for (const v of versions) {
      if (v.parentRef) {
        const vis = nodeVisualState(v);
        const col = vis.cls === 'selected' ? 'var(--fr-blue)' : vis.cls === 'vetoed' ? 'var(--fr-rose)' : vis.cls === 'accepted' ? 'var(--fr-green)' : 'var(--fr-neutral-border)';
        const arr = vis.cls === 'selected' ? 'fr-arr-blue' : vis.cls === 'vetoed' ? 'fr-arr-rose' : vis.cls === 'accepted' ? 'fr-arr-green' : 'fr-arr-gray';
        const dash = (vis.cls === 'vetoed' || vis.cls === 'pruned') ? '6 4' : '';
        addEdge(v.parentRef, v.ref, col, dash, vis.cls === 'selected' ? 2.4 : 1.7, arr, 0.5);
      }
      if (v.secondaryParentRef) addEdge(v.secondaryParentRef, v.ref, 'var(--fr-teal)', '4 4', 1.6, 'fr-arr-teal', 0.62);
    }

    svg.replaceChildren(...svgKids);
    applyLineageClasses(versions, canvas, activeRef);
    if (measured && typeof win?.ResizeObserver === 'function' && !canvas._roBound) {
      canvas._roBound = true;
      ro = new win.ResizeObserver(() => drawDynamicEdges());
      ro.observe(colsWrap);
      ro.observe(canvas);
    }
  };

  drawDynamicEdges();
  if (win && typeof win.requestAnimationFrame === 'function') {
    win.requestAnimationFrame(() => drawDynamicEdges());
  }
  if (win && typeof win.setTimeout === 'function' && typeof win.requestAnimationFrame === 'function') {
    win.setTimeout(() => {
      if (canvas.isConnected !== false) drawDynamicEdges();
    }, 80);
  }

  const wrap = mk(doc, 'div', { class: 'fr-graph-wrap' }, canvas);
  wrap._cleanup = canvas._cleanup;
  return wrap;
}
