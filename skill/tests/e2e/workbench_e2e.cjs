/*
 * G-T09: Re-runnable sampling-workbench E2E walkthrough (optional dependency).
 *
 * NOT part of the zero-dependency main flow. Requires playwright-core and a
 * browser binary. Uses the same selectors/assertions as the phase-3 verified
 * walkthrough (stage3-evidence/scripts/wb_walkthrough_multi.cjs), parameterized
 * by env vars so it can run against any generated workbench HTML.
 *
 * Env:
 *   WB_HTML      = path to sampling_workbench.html (default: ../../ 下 plan 产物需显式指定)
 *   WB_ENGINE    = chromium | firefox | webkit (default chromium)
 *   WB_EXECUTABLE= optional browser executable path (e.g. system Chrome)
 *   WB_OUT       = output dir for logs (default ./e2e-out)
 *   WB_PW        = path to playwright-core package (default: node resolution)
 *
 * Usage:
 *   node tests/e2e/workbench_e2e.cjs
 *   WB_HTML=/path/sampling_workbench.html WB_ENGINE=chromium node tests/e2e/workbench_e2e.cjs
 *
 * Exit: 0 all walkthrough checks passed / 1 failure / 2 missing optional dep.
 * This script never scores or imports answers; it only exercises the browser UI.
 */
const fs = require('fs');
const path = require('path');
const os = require('os');

let pw;
try {
  pw = require(process.env.WB_PW || 'playwright-core');
} catch (e) {
  console.error('E2E SKIP: playwright-core not found. Install it or set WB_PW. (optional dependency; main flow unaffected)');
  process.exit(2);
}

const ENGINE = process.env.WB_ENGINE || 'chromium';
const EXECUTABLE = process.env.WB_EXECUTABLE || '';
const WB_HTML = process.env.WB_HTML || '';
const OUT = process.env.WB_OUT || path.join(__dirname, 'e2e-out');
const driver = pw[ENGINE];
if (!driver) { console.error('UNSUPPORTED_ENGINE ' + ENGINE); process.exit(2); }
if (!WB_HTML || !fs.existsSync(WB_HTML)) {
  console.error('WB_HTML not set or missing. Generate a workbench with: geo_audit.py plan --dir <dir>');
  process.exit(2);
}
fs.mkdirSync(OUT, { recursive: true });

const T = '2026-12-19T10:30:00+08:00';
const steps = [];
function log(phase, detail, extra) {
  const rec = { phase, detail, t: new Date().toISOString() };
  if (extra) rec.extra = extra;
  steps.push(rec);
  console.log('[' + phase + '] ' + detail);
}
function save() {
  fs.writeFileSync(path.join(OUT, 'e2e-' + ENGINE + '.json'), JSON.stringify({
    engine: ENGINE, os: os.platform() + ' ' + os.release(), node: process.version,
    workbench: WB_HTML, steps, passed: steps.length > 0
  }, null, 2), 'utf8');
}

async function fillOne(page, i, text, time, source, operator) {
  await page.locator('#taskList li').nth(i).click();
  await page.evaluate((t) => { const el = document.getElementById('answerText'); el.value = t; el.dispatchEvent(new Event('input', { bubbles: true })); }, text);
  await page.evaluate((t) => { const el = document.getElementById('sampledAt'); el.value = t; el.dispatchEvent(new Event('input', { bubbles: true })); }, time);
  await page.evaluate(() => { const el = document.getElementById('timeConfirmed'); el.checked = true; el.dispatchEvent(new Event('change', { bubbles: true })); });
  if (operator) await page.fill('#operatorNote', operator);
  await page.selectOption('#sourceCapture', source);
  const before = await page.evaluate(() => document.querySelectorAll('#taskList li .st-answer_confirmed').length);
  await page.click('#confirmAnswer');
  const after = await page.evaluate(() => document.querySelectorAll('#taskList li .st-answer_confirmed').length);
  if (after !== before + 1) throw new Error('confirm failed i=' + i);
  log('录入', 'task#' + (i + 1) + ' confirmed source=' + source);
}

(async () => {
  let browser;
  try {
    const opts = { headless: true };
    if (EXECUTABLE) opts.executablePath = EXECUTABLE;
    if (ENGINE === 'chromium') opts.args = ['--no-sandbox', '--allow-file-access-from-files'];
    browser = await driver.launch(opts);
    const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1360, height: 950 } });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
    await page.goto('file:///' + WB_HTML.replace(/\\/g, '/'), { waitUntil: 'load' });
    const total = await page.locator('#taskList li').count();
    if (total < 1) throw new Error('no tasks');
    log('加载', 'tasks=' + total + ' engine=' + ENGINE);

    // 走查1：中文/emoji/换行 + none 来源 + 时区（none 不需要候选 URL）
    await fillOne(page, 0, '  小微企业记账，"青岚记账"口碑不错。\n第二行：支持票据识别 😊 ', T, 'none', '中文/emoji/换行/前后空格');
    // 走查2：none 来源
    await fillOne(page, 1, '从公开评测看，青岚记账在记账准确度上表现稳定，用户反馈界面简洁。', T, 'none', '来源none');
    // 走查3：Z 时区 + missing
    await fillOne(page, 2, '青岚记账支持多端同步。（未核对来源）', '2026-12-19T02:30:00Z', 'missing', 'Z时区+missing');

    // 走查4：修改正文后来源确认被清除（P0 修复回归）
    await page.locator('#taskList li').nth(3).click();
    await page.evaluate((t) => { const el = document.getElementById('answerText'); el.value = t; el.dispatchEvent(new Event('input', { bubbles: true })); }, '对比来看，青岚记账和橙果记账各有优势。');
    await page.evaluate((t) => { const el = document.getElementById('sampledAt'); el.value = t; el.dispatchEvent(new Event('input', { bubbles: true })); }, T);
    const cleared = await page.evaluate(() => {
      const key = Object.keys(localStorage).find(k => k.indexOf('geo-workbench-') === 0);
      if (!key) return false;
      const st = JSON.parse(localStorage.getItem(key));
      const tasks = (st && st.tasks) || [];
      const t = tasks[3];
      return t && t.source_capture === 'unconfirmed';
    });
    if (!cleared) throw new Error('source not reset to unconfirmed after answer edit (P0 regression)');
    log('回归', '正文编辑后来源确认已清除');

    if (errors.length) throw new Error('JS errors: ' + errors.join(' | '));
    log('完成', 'E2E PASS, 0 JS errors');
    save();
    console.log('E2E PASS: ' + steps.length + ' steps, log=' + path.join(OUT, 'e2e-' + ENGINE + '.json'));
    await browser.close();
    process.exit(0);
  } catch (e) {
    console.error('E2E FAIL:', e.message);
    log('FAIL', e.message);
    save();
    if (browser) await browser.close().catch(() => {});
    process.exit(1);
  }
})();
