/*
 * WorkbenchCore 纯逻辑测试（Node 内置 test runner，无 npm 依赖）
 * 运行：node --test tests/workbench_core.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const C = require('../assets/workbench_core.js');

const SNAP = {
  client_id: 'test-client', brand: '测试品牌',
  engines: ['豆包', 'DeepSeek'], rounds: 2,
  query_ids: ['Q01', 'Q02'],
  questions: [
    { query_id: 'Q01', stage: 'branded', intent_weight: '1.00', query_text: '测试品牌怎么样？' },
    { query_id: 'Q02', stage: 'comparison', intent_weight: '0.80', query_text: '测试品牌和竞品对比？' }
  ],
  sampling_method: 'manual_public_ui',
  sampling_batch_id: 'B-2026-12-19'
};

function okTask(overrides = {}) {
  return {
    task_id: 'T-Q01-E01-R1', query_id: 'Q01', engine: '豆包', round: 1,
    status: 'answer_confirmed',
    answer_text: '这是一段足够长的中文回答原文，包含品牌名称和测试内容，用于验证导出逻辑是否正确。',
    sampled_at: '2026-12-19T10:30:00+08:00', sampled_at_confirmed: true,
    source_capture: 'none', candidates: [],
    screenshot_note: '', operator_note: '', recorded_at: '2026-12-19T10:31:00Z', imported_at: null,
    ...overrides
  };
}

test('CSV 往返：中文/逗号/双引号/多行/emoji/CRLF/前后空格逐字保留', () => {
  const tricky = '开头空格 中文，带逗号,英文逗号 "双引号" 换行\n第二行\r\n第三行 emoji🧭 结尾空格 ';
  const fields = C.ANSWER_FIELDS;
  const row = Object.fromEntries(fields.map(f => [f, '']));
  row.answer_text = tricky;
  row.answer_id = 'A-001';
  const csv = C.serializeCSV(fields, [row]);
  const back = C.parseCSV(csv);
  assert.deepEqual(back.fields, fields);
  assert.equal(back.rows.length, 1);
  assert.equal(back.rows[0].answer_text, tricky);
  assert.equal(back.rows[0].answer_id, 'A-001');
});

test('CSV 往返：LF 行尾与 BOM 也能解析', () => {
  const csv = '\uFEFF' + C.ANSWER_FIELDS.join(',') + '\nA-001,Q01,豆包,1,2026-12-19T10:30:00+08:00,"换行\n文本",,none,,';
  const back = C.parseCSV(csv);
  assert.equal(back.rows.length, 1);
  assert.equal(back.rows[0].answer_text, '换行\n文本');
});

test('指纹确定性：同一 snapshot 得同一指纹，正文变化指纹变化', () => {
  const a = C.taskFingerprint(SNAP);
  assert.equal(a, C.taskFingerprint(JSON.parse(JSON.stringify(SNAP))));
  const changed = JSON.parse(JSON.stringify(SNAP));
  changed.questions[0].query_text = '换了题目正文';
  assert.notEqual(a, C.taskFingerprint(changed));
  assert.match(a, /^[0-9a-f]{16}$/);
});

test('稳定任务 ID 与录入顺序无关，任务按 query/engine/round 展开', () => {
  const s = C.newState(SNAP);
  assert.equal(s.tasks.length, 2 * 2 * 2);
  assert.equal(s.tasks[0].task_id, 'T-Q01-E01-R1');
  assert.equal(s.tasks[1].task_id, 'T-Q01-E01-R2');
  assert.equal(s.tasks[2].task_id, 'T-Q01-E02-R1');
  assert.equal(s.tasks.at(-1).task_id, 'T-Q02-E02-R2');
  assert.equal(C.validateStateShape(s).length, 0);
});

test('来源三态：captured 必须有已确认 URL；none/missing 必须清空 URL', () => {
  const withUrl = okTask({ source_capture: 'captured', candidates: [{ url: 'https://example.com', decision: 'confirmed' }] });
  assert.deepEqual(C.confirmSource(withUrl).errors, []);
  assert.equal(C.joinCitations(C.confirmSource(withUrl).urls), 'https://example.com');

  const capNoUrl = okTask({ source_capture: 'captured' });
  assert.ok(C.confirmSource(capNoUrl).errors.includes('E-CAPTURE-URL'));

  const noneWithUrl = okTask({ source_capture: 'none', candidates: [{ url: 'https://example.com', decision: 'confirmed' }] });
  assert.ok(C.confirmSource(noneWithUrl).errors.includes('E-CAPTURE-CONFLICT'));

  const missingWithUrl = okTask({ source_capture: 'missing', candidates: [{ url: 'https://example.com', decision: 'confirmed' }] });
  assert.ok(C.confirmSource(missingWithUrl).errors.includes('E-CAPTURE-CONFLICT'));

  assert.ok(C.confirmSource(okTask({ source_capture: 'unconfirmed' })).errors.includes('E-SOURCE-UNCONFIRMED'));
});

test('默认不得预选 none：未确认状态被导出拒绝', () => {
  const t = okTask({ source_capture: 'unconfirmed' });
  const s = { tasks: [t] };
  const out = C.exportRows(s);
  assert.ok(out.errors.some(e => e.includes('E-SOURCE-UNCONFIRMED')));
});

test('正文链接只是候选：extractUrlCandidates 不判定来源', () => {
  const cands = C.extractUrlCandidates('提到了 https://a.example.com 和 https://b.example.com/path?x=1，还有 https://a.example.com');
  assert.equal(cands.length, 2);
  assert.ok(cands.every(c => c.decision === 'pending'));
  assert.equal(cands[0].url, 'https://a.example.com');
});

test('修改回答正文后核心钩子清除来源确认并把候选退回待核实', () => {
  const t = okTask({ source_capture: 'captured', candidates: [
    { url: 'https://a.example.com', decision: 'confirmed' },
    { url: 'https://b.example.com', decision: 'excluded' }
  ] });
  assert.deepEqual(C.confirmSource(t).errors, []);
  t.answer_text = t.answer_text + '（补充）';
  C.resetSourceOnAnswerEdit(t);
  assert.equal(t.source_capture, 'unconfirmed');
  assert.equal(t.candidates[0].decision, 'pending', '已确认候选应退回待核实');
  assert.equal(t.candidates[1].decision, 'excluded', '已排除候选保持不变');
  assert.ok(C.confirmSource(t).errors.includes('E-SOURCE-UNCONFIRMED'));
});

test('时区：Z 与 +08:00 通过，裸时间拒绝', () => {
  assert.equal(C.hasTimezone('2026-12-19T10:30:00Z'), true);
  assert.equal(C.hasTimezone('2026-12-19T10:30:00+08:00'), true);
  assert.equal(C.hasTimezone('2026-12-19T10:30:00'), false);
  assert.equal(C.hasTimezone(''), false);
});

test('导出：无时区时间 / 未确认时间 / 空回答 / captured 无 URL / 重复单元格全部拒绝', () => {
  const cases = [
    okTask({ sampled_at: '2026-12-19T10:30:00' }),
    okTask({ sampled_at_confirmed: false }),
    okTask({ answer_text: '太短' }),
    okTask({ source_capture: 'captured', candidates: [] })
  ];
  for (const t of cases) {
    const out = C.exportRows({ tasks: [t] });
    assert.ok(out.errors.length > 0, '应拒绝：' + t.sampled_at + '/' + t.answer_text + '/' + t.source_capture);
  }
  const dup = C.exportRows({ tasks: [okTask(), okTask({ task_id: 'T-Q01-E01-R1X' })] });
  assert.ok(dup.errors.some(e => e.includes('E-DUP-CELL')));
});

test('确认预检 checkTask 对 draft 任务也严格校验（防止 exportRows 跳过导致脏数据放行）', () => {
  // 待确认任务处于 draft 状态；exportRows 会跳过它（返回空 errors），
  // 因此确认按钮必须用 checkTask 才能拦住无时区/空回答/来源未确认。
  const draft = okTask({ status: 'draft', sampled_at: '2026-12-19 10:30:00' });
  assert.equal(C.exportRows({ tasks: [draft] }).errors.length, 0, 'exportRows 确实跳过 draft');
  assert.ok(C.checkTask(draft).some(e => e.includes('E-TIME')), 'checkTask 必须拦住无时区');
  assert.ok(C.checkTask(okTask({ status: 'draft', answer_text: '太短' })).some(e => e.includes('E-EMPTY-ANSWER')));
  assert.ok(C.checkTask(okTask({ status: 'draft', source_capture: 'unconfirmed' })).some(e => e.includes('E-SOURCE-UNCONFIRMED')));
  assert.deepEqual(C.checkTask(okTask({ status: 'draft' })), [], '合格任务预检通过');
});

test('导出成功路径：生成标准十列，answer_id 稳定且与录入顺序无关', () => {
  const t1 = okTask();
  const t2 = okTask({ task_id: 'T-Q02-E01-R1', query_id: 'Q02', engine: '豆包', round: 1, source_capture: 'captured',
                      candidates: [{ url: 'https://owned.example.com/a', decision: 'confirmed' }] });
  const a = C.exportRows({ tasks: [t1, t2] });
  const b = C.exportRows({ tasks: [t2, t1] });
  assert.equal(a.errors.length, 0);
  assert.deepEqual(a.fields, C.ANSWER_FIELDS);
  assert.equal(a.rows.length, 2);
  const idByTask = Object.fromEntries(a.rows.map(r => [r.answer_id, r.query_id]));
  assert.equal(idByTask['A-Q01-E01-R1'], 'Q01');
  assert.equal(idByTask['A-Q02-E01-R1'], 'Q02');
  assert.equal(a.rows.find(r => r.query_id === 'Q02').cited_urls, 'https://owned.example.com/a');
  // 顺序无关：同一 task 的 answer_id 在两种录入顺序下相同
  assert.deepEqual(new Set(a.rows.map(r => r.answer_id)), new Set(b.rows.map(r => r.answer_id)));
});

test('保存冲突：revision 落后或指纹不符时拒绝静默覆盖', () => {
  const s = C.newState(SNAP);
  assert.equal(C.canSave(s, null).ok, true);
  assert.equal(C.canSave(s, JSON.parse(JSON.stringify(s))).ok, true);
  // s 是页面读到的版本；其它窗口把它保存为 bumped 后，页面再存 s 应被拒绝
  const bumpedByOtherWindow = C.bumpRevision(s);
  assert.equal(C.canSave(s, bumpedByOtherWindow).reason, 'revision_conflict');
  // 同 revision 但内容被改（指纹不符）也应拒绝
  const tampered = JSON.parse(JSON.stringify(s));
  tampered.tasks[0].answer_text = '被另一窗口改过';
  assert.equal(C.canSave(s, tampered).reason, 'fingerprint_conflict');
});

test('损坏状态：schema 错 / 指纹不符被识别', () => {
  const s = C.newState(SNAP);
  const bad = JSON.parse(JSON.stringify(s));
  bad.state_schema = 'unknown/v9';
  assert.ok(C.validateStateShape(bad).includes('E-STATE-SCHEMA'));
  bad.state_schema = C.STATE_SCHEMA;
  bad.task_snapshot_fingerprint = '0000000000000000';
  assert.ok(C.validateStateShape(bad).includes('E-SNAPSHOT-FINGERPRINT'));
});

test('部分完成只导出已确认回答，覆盖率由下游 validate 计算', () => {
  const s = C.newState(SNAP);
  s.tasks[0] = okTask();
  s.tasks[1] = { ...okTask(), status: 'draft' };
  const out = C.exportRows(s);
  assert.equal(out.errors.length, 0);
  assert.equal(out.rows.length, 1);
});
