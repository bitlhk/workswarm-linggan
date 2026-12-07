async (page) => {
  // Run against the isolated instance, or the exact user-provided task on
  // 8173. This intentionally starts a real experiment if validation passes.
  const current = new URL(page.url());
  const isolated = current.port === '10173' && /^\/chat\/web_[A-Za-z0-9_]+$/.test(current.pathname);
  const userTask = current.port === '8173' && current.pathname === '/chat/web_1a2352419f3_6f9d6cad6e50';
  if (current.hostname !== '127.0.0.1' || !(isolated || userTask)) {
    throw new Error('请先打开隔离实例中的三花任务或用户指定的 8173 任务。');
  }
  const session = current.pathname.split('/').pop();
  await page.getByRole('button', { name: 'RSI 优化' }).last().click({ timeout: 30000 });
  const frame = page.frameLocator('iframe[title="Flash RSI"]');
  const task = frame.getByRole('checkbox', { name: /任务：.*三花智控/ });
  await task.first().waitFor({ timeout: 30000 });
  if (await task.count() !== 1) throw new Error('三花原任务未唯一定位，不启动实验。');
  await task.check();
  const target = frame.getByLabel(/执行任务用/);
  await frame.getByText(/执行模型已沿用原任务记录：/).waitFor({ timeout: 30000 });
  const targetLabel = (await target.locator('option:checked').textContent() || '').trim();
  if (!await target.inputValue()) throw new Error('执行模型未与三花原任务一致，不启动实验。');
  await frame.getByLabel(/生成改进用/).selectOption({ label: 'deepseek-v4.1-flash' });
  await frame.getByLabel(/独立评分用/).selectOption({ label: 'glm-5.3' });
  await frame.getByText('补充评价标准（可选）').click();
  await frame.locator('input[data-action="supplement-evaluation"]').setInputFiles('/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/17 AI native/RSI/客户/招行/客户经理skill/评价规则/对公客户画像报告评测标准（RSI优化版）.md');
  await frame.getByText(/已添加 1 份评价资料/).waitFor();
  await frame.getByRole('button', { name: '自动检查所选对话' }).click();
  await frame.getByText(/当前会话报告：/).waitFor({ timeout: 30000 });
  await frame.getByText(/已从补充资料识别评价标准/).waitFor({ timeout: 30000 });
  await frame.getByRole('button', { name: '冻结已识别材料（不启动优化）' }).click();
  await frame.getByText(/已冻结所选对话/).waitFor({ timeout: 30000 });
  await frame.getByRole('button', { name: '准备预览 / 校验' }).click();
  const preview = frame.locator('.lab-preview');
  await preview.locator('h3').waitFor({ timeout: 60000 });
  const create = frame.getByRole('button', { name: '创建冻结实验' });
  if (!await create.isEnabled()) throw new Error(`实际校验未通过：${await preview.innerText()}`);
  await create.click();
  const start = frame.getByRole('button', { name: '开始运行' });
  await start.waitFor({ timeout: 30000 });
  if (!await start.isEnabled()) throw new Error('实验已创建但开始运行按钮不可用。');
  const title = await frame.getByRole('heading', { name: /运行详情 · / }).innerText();
  const run = title.replace(/^运行详情 ·\s*/, '');
  if (!run) throw new Error('运行详情没有实验标识。');
  await start.click();
  await frame.getByText(/状态：(排队中|运行中|已结束|失败|已确认停止)/).waitFor({ timeout: 30000 });
  return { session, run_id: run, status: 'started_or_terminal', target_model: targetLabel };
}
