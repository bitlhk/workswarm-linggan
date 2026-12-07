async (page) => {
  // Poll this after sanhua-rsi-start. A running result is not a pass.
  const frame = page.frameLocator('iframe[title="Flash RSI"]');
  const detail = frame.locator('[data-detail]');
  await detail.waitFor({ timeout: 30000 });
  const statusText = await detail.locator('p').filter({ hasText: /^状态：/ }).first().innerText();
  if (/状态：(排队中|运行中|正在停止)/.test(statusText)) return { status: 'running', terminal: false };
  if (!/状态：已结束 · outcome：(improvement|no_improvement)/.test(statusText)) {
    throw new Error(`实验未完成有效对照：${statusText}`);
  }
  const versions = detail.locator('[data-version]');
  if (await versions.count() !== 2 || await detail.locator('[data-version][data-selected="true"]').count() !== 1) {
    throw new Error('原版、候选和算法实际选版没有完整呈现。');
  }
  const versionTexts = await versions.allTextContents();
  if (versionTexts.some(text => !/评分有效：true/.test(text) || /分数：未知/.test(text))) {
    throw new Error('原版或候选未形成有效评分。');
  }
  const resultPanel = detail.locator('section.panel').filter({ has: frame.getByRole('heading', { name: '原版 / 候选与真实选择' }) });
  const comparison = JSON.parse(await resultPanel.locator('pre').innerText());
  const required = ['executions_complete', 'conditions_comparable', 'scope_valid', 'source_unchanged', 'output_valid', 'evidence_complete'];
  if (!required.every(name => comparison.checks?.[name] === true)) throw new Error('对照门禁不完整或未通过。');
  const events = detail.locator('section.panel').filter({ has: frame.getByRole('heading', { name: '持久事件' }) });
  if (!(await events.innerText()).includes('selection.decided')) throw new Error('缺少算法真实选版事件。');
  const heading = await detail.getByRole('heading', { name: /运行详情 · / }).innerText();
  return { status: 'passed', terminal: true, run_id: heading.replace(/^运行详情 ·\s*/, ''), outcome: statusText, versions: versionTexts };
}
