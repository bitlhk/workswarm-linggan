async (page) => {
  // Live historical-task regression. This checks material inspection only;
  // it does not call a model or claim the original environment is complete.
  const rubric = '/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/17 AI native/RSI/客户/招行/客户经理skill/评价规则/对公客户画像报告评测标准（RSI优化版）.md';
  // The CLI opens the desired isolated or real instance before running this file.
  await page.goto(page.url());
  await page.getByRole('button', { name: 'RSI 优化' }).click({ timeout: 30000 });
  const frame = page.frameLocator('iframe[title="Flash RSI"]');
  await frame.getByRole('checkbox', { name: /任务：生成三花智控的画像报告/ }).check({ timeout: 30000 });
  await frame.getByLabel(/生成改进用/).selectOption({ label: 'deepseek-v4.1-flash' });
  await frame.getByLabel(/独立评分用/).selectOption({ label: 'glm-5.3' });
  await frame.getByText('补充评价标准（可选）').click();
  await frame.locator('input[data-action="supplement-evaluation"]').setInputFiles(rubric);
  await frame.getByText(/已添加 1 份评价资料/).waitFor();
  await frame.getByRole('button', { name: '自动检查所选对话' }).click();
  await frame.getByText(/已从补充资料识别评价标准/).waitFor();
  const categories = ['执行模型与模式', '插件、技能与专家', '可用工具与权限', '连接器与授权', '子代理'];
  for (const label of categories) {
    if (await frame.getByText(label, { exact: false }).count() === 0) {
      throw new Error(`缺少任务环境状态：${label}`);
    }
  }
  if (await frame.getByText(/插件：cmb-corporate-profile.*无法冻结：插件文件尚无可信安全采集机制，未复制/).count() === 0) {
    throw new Error('三花任务的插件文件缺少可信采集机制，页面须如实显示无法冻结');
  }
  if (await frame.getByText(/系统提示：未采集/).count() === 0) {
    throw new Error('历史任务缺少系统提示，但页面未如实标记');
  }
  return { status: 'passed', categories, model_calls: 0 };
}
