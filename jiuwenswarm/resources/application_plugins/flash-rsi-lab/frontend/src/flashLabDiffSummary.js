// Generic, domain-agnostic comparison & executive diff summary helpers for FlashRSI P4.
// Pure data transforms; zero innerHTML, zero plugin/industry hardcoding.

function cleanText(raw) {
  return String(raw ?? '').replace(/\s+/g, ' ').trim();
}

export function extractProposalSummary(ver) {
  const ch = ver?.decisionChain ?? ver?.decision_chain ?? {};
  const candidates = [
    ch.proposal_summary,
    typeof ch.proposed_rationale === 'object' ? ch.proposed_rationale?.value : ch.proposed_rationale,
    ch.rationale,
    ch.change,
  ];
  for (const c of candidates) {
    const t = cleanText(c);
    if (t && t !== '未记录' && !/^skills?\//i.test(t)) return t;
  }
  const actual = cleanText(ch.actual_change_summary);
  if (actual && actual !== '未记录') return actual;
  return '';
}

export function extractRuleFiles(ver) {
  const files = (ver?.patchFiles ?? ver?.patch?.files ?? []).map((f) => cleanText(f?.path)).filter(Boolean);
  if (files.length) return [...new Set(files)];
  const actual = cleanText(ver?.decisionChain?.actual_change_summary ?? ver?.decision_chain?.actual_change_summary);
  if (actual && /[/.]/.test(actual) && actual.length < 120 && !/\s/.test(actual)) return [actual];
  return [];
}

export function extractExpectedImpact(ver) {
  const raw = cleanText(ver?.decisionChain?.expected_impact ?? ver?.decision_chain?.expected_impact ?? ver?.patch?.expected_impact ?? '');
  if (!raw || raw === '未记录') return '';
  return raw
    .replace(/\b(?:d0?|dim[_-]?)(\d+)(?:\/(?:d0?|dim[_-]?)(\d+))+\s*/gi, '其余维度')
    .replace(/\b(?:d0?|dim[_-]?)(\d+)\s+/gi, '')
    .trim();
}

export function parseUnifiedDiff(diffText) {
  const rawLines = String(diffText ?? '').replace(/\r\n/g, '\n').split('\n');
  let added = 0;
  let removed = 0;
  const lines = [];
  for (const line of rawLines) {
    if (line.startsWith('--- ') || line.startsWith('+++ ')) {
      lines.push({ type: 'meta', text: line });
    } else if (line.startsWith('@@')) {
      lines.push({ type: 'hunk', text: line });
    } else if (line.startsWith('+')) {
      added += 1;
      lines.push({ type: 'add', text: line });
    } else if (line.startsWith('-')) {
      removed += 1;
      lines.push({ type: 'del', text: line });
    } else if (line.length > 0 || lines.length > 0) {
      lines.push({ type: 'ctx', text: line });
    }
  }
  while (lines.length && lines[lines.length - 1].type === 'ctx' && !lines[lines.length - 1].text) lines.pop();
  return { added, removed, lines };
}

export function computeDimensionDiffs(baselineVer, candidateVer) {
  const bDims = Array.isArray(baselineVer?.dimensions) ? baselineVer.dimensions : [];
  const cDims = Array.isArray(candidateVer?.dimensions) ? candidateVer.dimensions : [];
  const isSameAsBaseline = !baselineVer || !candidateVer || baselineVer.ref === candidateVer.ref;
  const matchedBaseline = new Set();
  const buildRow = (c, b, idx) => {
    const bScore = typeof b?.score === 'number' ? b.score : null;
    const cScore = typeof c?.score === 'number' ? c.score : null;
    const maxScore = typeof c?.max_score === 'number' ? c.max_score : (typeof b?.max_score === 'number' ? b.max_score : null);
    const delta = (!isSameAsBaseline && bScore != null && cScore != null) ? Number((cScore - bScore).toFixed(1)) : 0;
    const rawId = c?.id ?? b?.id ?? c?.name ?? b?.name ?? `dim_${idx}`;
    return {
      id: String(rawId),
      name: c?.name ?? b?.name ?? c?.id ?? b?.id ?? `维度 ${idx + 1}`,
      baselineScore: bScore,
      candidateScore: cScore,
      maxScore,
      delta,
      baselineRationale: cleanText(b?.rationale ?? b?.reason ?? ''),
      candidateRationale: cleanText(c?.rationale ?? c?.reason ?? ''),
      evidenceBasis: c?.evidence_basis ?? b?.evidence_basis ?? '',
      state: c?.state ?? c?.status ?? null,
      baselineState: b?.state ?? b?.status ?? null,
    };
  };
  const rows = cDims.map((c, idx) => {
    const bIdx = bDims.findIndex((x, i) => !matchedBaseline.has(i) && ((x.id && c.id && String(x.id) === String(c.id)) || (x.name && c.name && x.name === c.name)));
    const b = bIdx >= 0 ? bDims[bIdx] : null;
    if (bIdx >= 0) matchedBaseline.add(bIdx);
    return buildRow(c, b, idx);
  });
  bDims.forEach((b, i) => {
    if (!matchedBaseline.has(i)) rows.push(buildRow(null, b, rows.length));
  });
  const improved = rows.filter((r) => r.delta > 0);
  const regressed = rows.filter((r) => r.delta < 0);
  const unchangedMax = rows.filter((r) => r.delta === 0 && r.candidateScore != null && r.maxScore != null && r.candidateScore >= r.maxScore);
  const unchangedBelowMax = rows.filter((r) => r.delta === 0 && r.candidateScore != null && (r.maxScore == null || r.candidateScore < r.maxScore));
  const unscored = rows.filter((r) => r.delta === 0 && r.candidateScore == null);
  const bTotal = typeof baselineVer?.total === 'number' ? baselineVer.total : null;
  const cTotal = typeof candidateVer?.total === 'number' ? candidateVer.total : null;
  const maxParts = rows.map((r) => r.maxScore).filter((n) => typeof n === 'number' && n > 0);
  const isWeightedAvg100 = rows.length > 1 && maxParts.length === rows.length && maxParts.every((n) => Math.abs(n - 100) < 1e-6);
  const totalMax = isWeightedAvg100
    ? 100
    : (maxParts.length === rows.length && maxParts.length > 0
      ? Number(maxParts.reduce((a, b) => a + b, 0).toFixed(1))
      : 100);
  const totalDelta = (!isSameAsBaseline && bTotal != null && cTotal != null) ? Number((cTotal - bTotal).toFixed(1)) : 0;
  const changedChips = [...improved, ...regressed].map((r) => `${r.name} ${r.delta > 0 ? `+${r.delta}` : r.delta}`);
  return {
    isSameAsBaseline,
    baselineTotal: bTotal,
    candidateTotal: cTotal,
    totalMax,
    totalDelta,
    rows,
    improved,
    regressed,
    unchangedMax,
    unchangedBelowMax,
    unscored,
    changedChips,
  };
}

export function extractFocusExcerpt(rationale, { preferDeduction = false, maxLen = 200 } = {}) {
  const text = cleanText(rationale);
  if (!text) return '未记录评审说明';
  if (text.length <= maxLen) return text;
  if (preferDeduction) {
    const explicitIdx = text.search(/(?:主要扣分|扣分点|扣分原因|失分点|主要不足|不足之处|扣分项|问题在于|存在以下不足|唯一扣分|扣\s*\d+\s*分|deducted|main\s+issue|missing)[：:，,\s]?/i);
    if (explicitIdx >= 0) {
      const tail = text.slice(explicitIdx).trim();
      return tail.length > maxLen ? `${tail.slice(0, maxLen - 1)}…` : tail;
    }
  }
  const parts = text.split(/(?<=[。！？；;.!?])\s*/).map((s) => s.trim()).filter(Boolean);
  const stripPositiveNeg = (s) => s.replace(/未编造|未断言|未虚构|未外推|未发现|未见明显|未直接列示|无明显|没有把|也没有|no\s+fabrication|no\s+hallucination/gi, '');
  const deductRe = /扣分|不足|缺失|缺少|遗漏|错误|不一致|偏差|超限|截断|待核|风险未|外推|模糊|不支撑|不可复算|降档|仅取|扣\s*\d|但|然而|不过|deduct|missing|lack|error|inconsistent|vague|incomplete|issue|weak|however/i;
  const gainRe = /改进|补齐|避免|未编造|未断言|准确|具体|清晰|有依据|完整|符合|取\s*\d+\s*分?|满\s*分|达标|通过|无明显|均已|已核实|improved|accurate|complete|verified|passed|full\s*score/i;
  const matched = preferDeduction
    ? parts.filter((p) => deductRe.test(stripPositiveNeg(p)))
    : parts.filter((p) => gainRe.test(p));
  const chosen = matched.length
    ? (preferDeduction ? matched.slice(-2) : matched)
    : (preferDeduction ? parts.slice(-2) : [parts[0], parts[parts.length - 1]].filter(Boolean));
  let out = '';
  for (const s of chosen) {
    const next = out ? `${out} ${s}` : s;
    if (next.length > maxLen) {
      if (!out) out = `${s.slice(0, maxLen - 1)}…`;
      break;
    }
    out = next;
  }
  return out || `${text.slice(0, maxLen - 1)}…`;
}

function extractKeywords(texts = []) {
  const joined = texts.map(cleanText).join(' ');
  const tokens = new Set();
  const zhChunks = joined.match(/[\u4e00-\u9fff]{2,8}/g) ?? [];
  for (const ch of zhChunks) {
    tokens.add(ch);
    if (ch.length >= 4) {
      for (let i = 0; i <= ch.length - 2; i += 2) tokens.add(ch.slice(i, i + 2));
    }
  }
  const enWords = joined.toLowerCase().match(/[a-z0-9_-]{3,}/g) ?? [];
  for (const w of enWords) tokens.add(w);
  return [...tokens].slice(0, 60);
}

function stripHtmlToStructuredText(html) {
  const src = String(html ?? '');
  const urls = new Set((src.match(/https?:\/\/[^\s"'<>)\]]+/gi) ?? []).map((u) => u.replace(/[.,;]+$/, '')));
  const noScript = src
    .replace(/<script[\s\S]*?<\/script>/gi, '\n')
    .replace(/<style[\s\S]*?<\/style>/gi, '\n')
    .replace(/<!--[\s\S]*?-->/g, '\n');
  const headings = [];
  const hRe = /<h[1-3][^>]*>([\s\S]*?)<\/h[1-3]>/gi;
  let m;
  while ((m = hRe.exec(noScript)) !== null) {
    const h = cleanText(m[1].replace(/<[^>]+>/g, ' '));
    if (h && h.length <= 80) headings.push(h);
  }
  const blockText = noScript
    .replace(/<\/(p|div|li|tr|h[1-6]|section|article|blockquote|br)>/gi, '\n')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"');
  return { text: blockText, headings, urlCount: urls.size };
}

function parsePlainOrMarkdown(raw) {
  const src = String(raw ?? '');
  const urls = new Set((src.match(/https?:\/\/[^\s"'<>)\]]+/gi) ?? []).map((u) => u.replace(/[.,;]+$/, '')));
  const headings = [];
  for (const line of src.split(/\r?\n/)) {
    const hm = /^#{1,3}\s+(.+)$/.exec(line.trim());
    if (hm) {
      const h = cleanText(hm[1].replace(/[*`#]/g, ''));
      if (h && h.length <= 80) headings.push(h);
    }
  }
  return { text: src, headings, urlCount: urls.size };
}

function splitMeaningfulSegments(text) {
  const out = [];
  const seen = new Set();
  for (const line of String(text ?? '').split(/\r?\n/)) {
    const cleaned = cleanText(line.replace(/^[-*•#>\d.)\s]+/, '').replace(/\*\*/g, ''));
    if (cleaned.length < 16) continue;
    const sentences = cleaned.length > 140 ? cleaned.split(/(?<=[。！？；;])\s*/) : [cleaned];
    for (const s of sentences) {
      const t = cleanText(s);
      if (t.length < 16 || t.length > 220) continue;
      if (!seen.has(t)) {
        seen.add(t);
        out.push(t);
      }
    }
  }
  return out;
}

function normalizeForMatch(s) {
  return cleanText(s).replace(/[\s，。、：；！？（）()【】\[\]"'“”‘’\-—·.,:;!?]/g, '').toLowerCase();
}

function bigrams(s) {
  const norm = normalizeForMatch(s);
  const set = new Set();
  for (let i = 0; i < norm.length - 1; i += 1) set.add(norm.slice(i, i + 2));
  return set;
}

function jaccardSimilarity(a, b) {
  const sa = bigrams(a);
  const sb = bigrams(b);
  if (!sa.size && !sb.size) return 1;
  if (!sa.size || !sb.size) return 0;
  let inter = 0;
  for (const x of sa) if (sb.has(x)) inter += 1;
  return inter / (sa.size + sb.size - inter);
}

function pickSalientDiffSegments(beforeSegs, afterSegs, focusKeywords = [], maxAdded = 3, maxRemoved = 2) {
  const beforeNorm = new Set(beforeSegs.map(normalizeForMatch));
  const afterNorm = new Set(afterSegs.map(normalizeForMatch));
  const scoreSeg = (seg) => {
    let sc = 0;
    const low = seg.toLowerCase();
    for (const kw of focusKeywords) {
      if (kw.length >= 2 && low.includes(kw.toLowerCase())) sc += kw.length >= 4 ? 3 : 1;
    }
    if (/\d/.test(seg)) sc += 1;
    if (seg.length >= 28 && seg.length <= 140) sc += 1;
    return sc;
  };
  const added = afterSegs
    .filter((s) => !beforeNorm.has(normalizeForMatch(s)))
    .filter((s) => beforeSegs.every((b) => jaccardSimilarity(s, b) < 0.78))
    .map((s) => ({ text: s, score: scoreSeg(s) }))
    .sort((a, b) => b.score - a.score)
    .slice(0, maxAdded)
    .map((x) => x.text);
  const removed = beforeSegs
    .filter((s) => !afterNorm.has(normalizeForMatch(s)))
    .filter((s) => afterSegs.every((a) => jaccardSimilarity(s, a) < 0.78))
    .map((s) => ({ text: s, score: scoreSeg(s) }))
    .sort((a, b) => b.score - a.score)
    .slice(0, maxRemoved)
    .map((x) => x.text);
  return { added, removed };
}

export function summarizeDocumentDiff(baselineRaw, candidateRaw, { isHtml = false, focusTexts = [] } = {}) {
  const bParsed = isHtml ? stripHtmlToStructuredText(baselineRaw) : parsePlainOrMarkdown(baselineRaw);
  const cParsed = isHtml ? stripHtmlToStructuredText(candidateRaw) : parsePlainOrMarkdown(candidateRaw);
  const bChars = cleanText(bParsed.text).length;
  const cChars = cleanText(cParsed.text).length;
  const bHeadSet = new Set(bParsed.headings.map(normalizeForMatch));
  const addedHeadings = cParsed.headings.filter((h) => !bHeadSet.has(normalizeForMatch(h))).slice(0, 5);
  const bSegs = splitMeaningfulSegments(bParsed.text).slice(0, 450);
  const cSegs = splitMeaningfulSegments(cParsed.text).slice(0, 450);
  const focusKeywords = extractKeywords(focusTexts);
  const { added, removed } = pickSalientDiffSegments(bSegs, cSegs, focusKeywords, 3, 2);
  const identical = normalizeForMatch(bParsed.text) === normalizeForMatch(cParsed.text);
  const diffPairs = [];
  const pairCount = Math.min(2, Math.max(added.length, removed.length));
  for (let i = 0; i < pairCount; i += 1) {
    diffPairs.push({ before: removed[i] || '', after: added[i] || '' });
  }
  return {
    identical,
    charsBefore: bChars,
    charsAfter: cChars,
    charDeltaPct: bChars > 0 ? Math.round(((cChars - bChars) / bChars) * 100) : 0,
    headingsBefore: bParsed.headings.length,
    headingsAfter: cParsed.headings.length,
    addedHeadings,
    urlsBefore: bParsed.urlCount,
    urlsAfter: cParsed.urlCount,
    addedHighlights: added,
    removedHighlights: removed,
    diffPairs,
  };
}

export function summarizeDialogueDiff(baselineTurns = [], candidateTurns = [], { focusTexts = [] } = {}) {
  const count = Math.max(baselineTurns.length, candidateTurns.length);
  const focusKeywords = extractKeywords(focusTexts);
  const turns = [];
  for (let i = 0; i < count; i += 1) {
    const bText = baselineTurns[i]?.output ?? baselineTurns[i]?.reply ?? baselineTurns[i]?.text ?? '';
    const cText = candidateTurns[i]?.output ?? candidateTurns[i]?.reply ?? candidateTurns[i]?.text ?? '';
    const bOut = cleanText(bText);
    const cOut = cleanText(cText);
    const sim = jaccardSimilarity(bOut, cOut);
    const changePct = Math.round((1 - sim) * 100);
    const bSegs = splitMeaningfulSegments(bText);
    const cSegs = splitMeaningfulSegments(cText);
    const { added, removed } = pickSalientDiffSegments(bSegs, cSegs, focusKeywords, 2, 2);
    const prompt = cleanText(candidateTurns[i]?.prompt ?? candidateTurns[i]?.user ?? baselineTurns[i]?.prompt ?? baselineTurns[i]?.user ?? '');
    const isChanged = changePct >= 10 || added.length > 0 || removed.length > 0;
    turns.push({
      index: i + 1,
      prompt: prompt.length > 52 ? `${prompt.slice(0, 52)}…` : prompt,
      charsBefore: bOut.length,
      charsAfter: cOut.length,
      changePct,
      isChanged,
      addedHighlights: added,
      removedHighlights: removed,
    });
  }
  const ranked = [...turns].sort((a, b) => b.changePct - a.changePct);
  const topChangedTurns = ranked.filter((t) => t.changePct >= 15).slice(0, 2).map((t) => t.index);
  return {
    totalTurns: count,
    turns,
    topChangedTurns,
    changedTurnIndices: turns.filter((t) => t.isChanged).map((t) => t.index),
    unchangedTurnIndices: turns.filter((t) => !t.isChanged).map((t) => t.index),
  };
}
