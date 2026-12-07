async (page) => {
  // Opt-in live acceptance test. Freezes an evidence package but never starts a model.
  const session = 'web_1a230f3d366_c69ce62d208e';
  const standard = '/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/17 AI native/RSI/客户/招行/客户经理skill/评价规则/对公客户画像报告评测标准（RSI优化版）.md';
  await page.goto(`http://127.0.0.1:8173/chat/${session}`);
  await page.getByRole('button', { name: 'RSI 优化' }).click({ timeout: 30000 });
  const frame = page.frameLocator('iframe[title="Flash RSI"]');
  await frame.getByRole('checkbox', { name: /任务：生成三花智控的画像报告/ }).check({ timeout: 30000 });
  const target = frame.getByLabel(/执行任务用/);
  if (await target.locator('option:checked').textContent() !== 'deepseek-v4.1-flash')
    throw new Error('原任务执行模型未自动匹配');
  await frame.getByLabel(/生成改进用/).selectOption({ label: 'deepseek-v4.1-flash' });
  await frame.getByLabel(/独立评分用/).selectOption({ label: 'glm-5.3' });
  await frame.getByText('补充评价标准（可选）').click();
  await frame.locator('input[data-action="supplement-evaluation"]').setInputFiles(standard);
  await frame.getByText(/已添加 1 份评价资料/).waitFor();
  await frame.getByRole('button', { name: '自动检查所选对话' }).click();
  await frame.getByText(/当前会话报告：三花智控_未开户营销画像_20261201\.html/).waitFor();
  await frame.getByText(/插件：cmb-corporate-profile/).waitFor();
  await frame.getByText(/已从补充资料识别评价标准/).waitFor();
  await frame.getByRole('button', { name: '冻结已识别材料（不启动优化）' }).click();
  await frame.getByText(/已冻结所选对话及可捕获的当前报告.*插件文件未复制/).waitFor();
  await frame.getByRole('button', { name: '准备预览 / 校验' }).click();
  const preview = frame.locator('.lab-preview');
  await preview.locator('h3').waitFor({ timeout: 60000 });
  const result = await preview.innerText();
  if (!await frame.getByRole('button', { name: '创建冻结实验' }).isEnabled())
    throw new Error(`RED：任务、评价资料和模型已准备，但无法创建实验。页面结果：${result}`);
  return { status: 'passed', preview: result };
}
