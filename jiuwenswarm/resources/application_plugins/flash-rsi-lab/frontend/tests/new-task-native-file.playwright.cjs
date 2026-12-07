async (page) => {
 await page.goto('http://127.0.0.1:10173/chat/web_1a2346b4789_692386c6131f');
 await page.getByRole('button',{name:'RSI 优化'}).click({timeout:30000});
 const f=page.frameLocator('iframe[title="Flash RSI"]');
 await f.getByRole('checkbox',{name:/任务：生成三花智控的画像报告/}).check({timeout:30000});
 await f.getByLabel(/生成改进用/).selectOption({label:'deepseek-v4.1-flash'});
 await f.getByLabel(/独立评分用/).selectOption({label:'glm-5.3'});
 await f.getByText('补充评价标准（可选）').click();
 await f.locator('input[data-action="supplement-evaluation"]').setInputFiles('/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/17 AI native/RSI/客户/招行/客户经理skill/评价规则/对公客户画像报告评测标准（RSI优化版）.md');
 await f.getByText(/已添加 1 份评价资料/).waitFor();
 await f.getByRole('button',{name:'自动检查所选对话'}).click();
 await f.getByText(/当前会话报告：三花智控_未开户营销画像_20261202\.html/).waitFor({timeout:30000});
 await f.getByText(/已从补充资料识别评价标准/).waitFor();
 await f.getByRole('button',{name:'冻结已识别材料（不启动优化）'}).click();
 await f.getByText(/已冻结所选对话及可捕获的当前报告/).waitFor({timeout:30000});
 await f.getByRole('button',{name:'准备预览 / 校验'}).click();
 const preview=f.locator('.lab-preview'); await preview.locator('h3').waitFor({timeout:60000});
 const result=await preview.innerText();
 if(result.includes('原报告无法唯一关联')) throw new Error('报告仍然无法关联');
 return {report_captured:true, rubric_found:true, preview:result, create_enabled:await f.getByRole('button',{name:'创建冻结实验'}).isEnabled()};
}
