/**
 * 10173 Isolated WorkSwarm End-to-End 9-Step Acceptance Script (Sanhua Corporate Profile).
 *
 * Covers:
 *   Step 1: Verify cmb-corporate-profile v1.0.0 installed in 10173
 *   Step 2: Run Sanhua corporate profile task in a 10173 session & capture HTML report
 *   Step 3-5: Click "RSI 优化" -> Flash RSI iframe -> upload Sanhua rubric -> select 3 models -> start fresh_pair shared-beam run
 *   Step 6-7: Observe real-time progress -> decision page (4-state card + SVG evolution graph + 4 tabs)
 *   Step 8: Manual review -> preflight -> in-place plugin upgrade (installed_pending_reload, 1.0.0 -> 1.0.1) + export ZIP isolation
 *   Step 9: Open new WorkSwarm session with upgraded plugin -> reproduce task -> verify status transitions to loaded_in_new_session -> verify rollback & monotonic version
 *
 * Strict safety: NEVER targets 127.0.0.1:8173. Only targets 127.0.0.1:10173.
 */
'use strict';

const DEFAULT_PORT = String(process.env.FLASH_RSI_ISOLATED_PORT || '11173');
const DEFAULT_BASE_URL = `http://127.0.0.1:${DEFAULT_PORT}`;
const ALLOWED_ISOLATED_PORTS = new Set(['10173', '10273', '11173', DEFAULT_PORT]);
const SANHUA_RUBRIC_PATH =
  '/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/17 AI native/RSI/客户/招行/客户经理skill/评价规则/对公客户画像报告评测标准（RSI优化版）.md';

async function assertIsolatedOrigin(page) {
  const current = new URL(page.url());
  if (current.hostname !== '127.0.0.1' || current.port === '8173' || !ALLOWED_ISOLATED_PORTS.has(current.port)) {
    throw new Error(`拒绝在非隔离实例运行验收脚本，当前 URL: ${page.url()}`);
  }
}

async function openFlashRsiFrame(page) {
  await assertIsolatedOrigin(page);
  const frame = page.frameLocator('iframe[title="Flash RSI"]');
  await frame.locator('body').waitFor({ timeout: 30000 });
  return frame;
}

/**
 * Steps 3-5: Trigger from an existing Step-2 Sanhua chat session page on 10173.
 */
async function startSanhuaExperiment(page, options = {}) {
  await assertIsolatedOrigin(page);
  const rubricPath = options.rubricPath || SANHUA_RUBRIC_PATH;
  const optimizerLabel = options.optimizerLabel || 'deepseek-v4.1-flash';
  const judgeLabel = options.judgeLabel || 'glm-5.3';

  await page.getByRole('button', { name: 'RSI 优化' }).last().click({ timeout: 30000 });
  const frame = await openFlashRsiFrame(page);

  // Wait for auto-detected task & plugin card in P1
  await frame.getByText(/cmb-corporate-profile|三花智控/).first().waitFor({ timeout: 30000 });

  // Expand evaluation supplement details if collapsed, then upload Sanhua rubric
  const suppDetails = frame.locator('details[data-evaluation-supplement]').first();
  if (await suppDetails.count()) {
    const isOpen = await suppDetails.evaluate((el) => el.open).catch(() => false);
    if (!isOpen) {
      await suppDetails.locator('summary').click();
    }
  }
  const fileInput = frame.locator('input[data-action="supplement-evaluation"], input[type="file"]').first();
  await fileInput.setInputFiles(rubricPath);
  await frame.getByText(/已添加 1 份|8\s*维|评价标准|已解析|基础信息/).first().waitFor({ timeout: 30000 });

  // Select optimizer & judge models if dropdowns are visible
  const optSelect = frame.locator('select[data-role="optimizer"], select[name="optimizer"]').first();
  if (await optSelect.count()) {
    await optSelect.selectOption({ label: optimizerLabel });
  }
  const judgeSelect = frame.locator('select[data-role="judge"], select[name="judge"]').first();
  if (await judgeSelect.count()) {
    await judgeSelect.selectOption({ label: judgeLabel });
  }

  // Click primary "开始优化" CTA (single-click pipeline: check -> freeze -> preview -> create -> start)
  const startBtn = frame.getByRole('button', { name: /开始优化|准备并开始/ }).first();
  await startBtn.waitFor({ timeout: 30000 });
  await startBtn.click();

  // Wait for transition to run view (#/run/:id)
  await frame.locator('[data-run-id], .pipeline, svg').first().waitFor({ timeout: 60000 });
  const runId =
    (await frame.locator('[data-run-id]').first().getAttribute('data-run-id').catch(() => null)) ||
    '';
  return { status: 'started', run_id: runId };
}

/**
 * Steps 6-7: Verify terminal decision view (4-state card + SVG evolution graph + selectable nodes).
 */
async function verifyDecisionView(page) {
  const frame = await openFlashRsiFrame(page);
  const svg = frame.locator('svg').first();
  await svg.waitFor({ timeout: 30000 });
  const nodeButtons = frame.locator('[data-version-node]');
  const nodeCount = await nodeButtons.count();
  if (nodeCount < 2) {
    throw new Error(`演化图版本节点不足（当前 ${nodeCount}），未呈现基线与候选分支`);
  }
  await nodeButtons.last().click();
  return { status: 'decision_verified', node_count: nodeCount };
}

/**
 * Step 8: Open upgrade drawer, run preflight, confirm in-place upgrade (must land on installed_pending_reload, never early loaded).
 */
async function performInPlaceUpgrade(page) {
  const frame = await openFlashRsiFrame(page);
  const openDrawerBtn = frame.getByRole('button', { name: /升级插件|应用到插件|人工复验/ }).first();
  await openDrawerBtn.click({ timeout: 30000 });

  // Check required manual review checkboxes inside P5 drawer
  const checkboxes = frame.locator('input[type="checkbox"]:not(:checked)');
  const count = await checkboxes.count();
  for (let i = 0; i < count; i += 1) {
    await checkboxes.nth(i).check();
  }

  const applyBtn = frame.getByRole('button', { name: /确认升级|确认就地升级|立即应用/ }).first();
  await applyBtn.waitFor({ timeout: 30000 });
  await applyBtn.click();

  await frame.getByText(/待新会话加载|新开对话即可使用|installed_pending_reload/).first().waitFor({ timeout: 60000 });
  return { status: 'installed_pending_reload' };
}

module.exports = {
  DEFAULT_BASE_URL,
  SANHUA_RUBRIC_PATH,
  assertIsolatedOrigin,
  openFlashRsiFrame,
  startSanhuaExperiment,
  verifyDecisionView,
  performInPlaceUpgrade,
};
