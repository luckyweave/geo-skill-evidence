/*
 * GEO 采样工作台核心逻辑（唯一来源，浏览器与 Node 共用）
 * 无外部依赖；file:// 下可直接运行；不联网、不调用任何 AI 平台。
 * 正式数据契约：answers.csv 十列，顺序与字段名固定。
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.WorkbenchCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var ANSWER_FIELDS = [
    'answer_id', 'query_id', 'engine', 'round', 'sampled_at',
    'answer_text', 'cited_urls', 'source_capture', 'screenshot_note', 'operator_note'
  ];

  var SOURCE_STATES = ['unconfirmed', 'captured', 'none', 'missing'];
  var TASK_STATUSES = ['not_started', 'draft', 'answer_confirmed', 'retry_needed'];
  var CANDIDATE_DECISIONS = ['pending', 'confirmed', 'excluded'];
  var STATE_SCHEMA = 'geo-workbench-state/v1';

  /* ---------- 确定性规范化与指纹（与 Python 端 fnv1a64 一一对应） ---------- */
  function canonical(v) {
    if (v === null || typeof v !== 'object') return JSON.stringify(v);
    if (Array.isArray(v)) return '[' + v.map(canonical).join(',') + ']';
    var keys = Object.keys(v).filter(function (k) { return v[k] !== undefined; }).sort();
    return '{' + keys.map(function (k) { return JSON.stringify(k) + ':' + canonical(v[k]); }).join(',') + '}';
  }

  var FNV_OFFSET = 0xcbf29ce484222325n;
  var FNV_PRIME = 0x100000001b3n;
  var MASK64 = 0xffffffffffffffffn;

  function fnv1a64(str) {
    var h = FNV_OFFSET;
    var bytes;
    if (typeof TextEncoder !== 'undefined') bytes = new TextEncoder().encode(str);
    else {
      // 极旧环境兜底：按 UTF-16 码元近似（Node/现代浏览器均走 TextEncoder 分支）
      bytes = [];
      for (var i = 0; i < str.length; i++) bytes.push(str.charCodeAt(i) & 0xff);
    }
    for (var j = 0; j < bytes.length; j++) {
      h = ((h ^ BigInt(bytes[j])) * FNV_PRIME) & MASK64;
    }
    return h.toString(16).padStart(16, '0');
  }

  function taskFingerprint(snapshot) {
    return fnv1a64(canonical(snapshot));
  }

  /* ---------- 稳定任务 ID：与录入顺序无关，不含中文/特殊字符 ---------- */
  function stableTaskId(queryId, engineIndex, round) {
    var q = String(queryId || '').replace(/[^A-Za-z0-9_-]/g, '');
    return 'T-' + q + '-E' + String(engineIndex).padStart(2, '0') + '-R' + String(round);
  }

  // 按 query_id / engine 顺序 / round 生成全部计划任务（稳定顺序）
  function buildTasks(snapshot) {
    var tasks = [];
    var qids = snapshot.query_ids || [];
    var engines = snapshot.engines || [];
    var rounds = Number(snapshot.rounds || 0);
    for (var qi = 0; qi < qids.length; qi++) {
      for (var ei = 0; ei < engines.length; ei++) {
        for (var r = 1; r <= rounds; r++) {
          tasks.push({
            task_id: stableTaskId(qids[qi], ei + 1, r),
            query_id: qids[qi],
            engine: engines[ei],
            round: r,
            status: 'not_started',
            answer_text: '',
            sampled_at: '',
            sampled_at_confirmed: false,
            source_capture: 'unconfirmed',
            candidates: [],
            screenshot_note: '',
            operator_note: '',
            retry_reason: '',
            recorded_at: '',
            imported_at: null
          });
        }
      }
    }
    return tasks;
  }

  function newState(snapshot) {
    var snap = JSON.parse(JSON.stringify(snapshot));
    var state = {
      state_schema: STATE_SCHEMA,
      revision: 0,
      prev_fingerprint: '',
      task_snapshot_fingerprint: taskFingerprint(snap),
      snapshot: snap,
      tasks: buildTasks(snap)
    };
    state.prev_fingerprint = stateFingerprint(state);
    return state;
  }

  function stateFingerprint(state) {
    // 只指纹稳定字段，不含指纹自身
    return fnv1a64(canonical({
      state_schema: state.state_schema,
      revision: state.revision,
      task_snapshot_fingerprint: state.task_snapshot_fingerprint,
      tasks: state.tasks
    }));
  }

  /* ---------- CSV 序列化（RFC 4180：逗号/引号/换行/CRLF/中文/emoji） ---------- */
  function csvEscape(v) {
    var s = (v === null || v === undefined) ? '' : String(v);
    if (/[",\r\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function serializeCSV(fields, rows) {
    var lines = [fields.map(csvEscape).join(',')];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      lines.push(fields.map(function (f) { return csvEscape(row[f]); }).join(','));
    }
    return lines.join('\r\n') + '\r\n';
  }

  // 解析 CSV（往返测试用；支持引号内逗号/引号/换行、CRLF/LF、BOM）
  function parseCSV(text) {
    var s = String(text || '').replace(/^\uFEFF/, '');
    var rows = [], row = [], field = '', i = 0, inQuotes = false;
    while (i < s.length) {
      var c = s.charAt(i);
      if (inQuotes) {
        if (c === '"') {
          if (s.charAt(i + 1) === '"') { field += '"'; i += 2; continue; }
          inQuotes = false; i++; continue;
        }
        field += c; i++; continue;
      }
      if (c === '"') { inQuotes = true; i++; continue; }
      if (c === ',') { row.push(field); field = ''; i++; continue; }
      if (c === '\r' || c === '\n') {
        if (c === '\r' && s.charAt(i + 1) === '\n') i++;
        row.push(field); rows.push(row); row = []; field = ''; i++; continue;
      }
      field += c; i++;
    }
    if (field.length > 0 || row.length > 0) { row.push(field); rows.push(row); }
    var fields = rows.shift() || [];
    var out = [];
    for (var r = 0; r < rows.length; r++) {
      if (rows[r].length === 1 && rows[r][0] === '') continue;
      var obj = {};
      for (var k = 0; k < fields.length; k++) obj[fields[k]] = rows[r][k] !== undefined ? rows[r][k] : '';
      out.push(obj);
    }
    return { fields: fields, rows: out };
  }

  /* ---------- 来源状态：候选链接是独立项，回答级状态由操作者显式确认 ---------- */
  function confirmSource(task) {
    var confirmed = (task.candidates || []).filter(function (c) { return c.decision === 'confirmed'; });
    var urls = confirmed.map(function (c) { return String(c.url || '').trim(); }).filter(Boolean);
    var cap = task.source_capture;
    var errors = [];
    if (cap === 'unconfirmed') {
      errors.push('E-SOURCE-UNCONFIRMED');
    } else if (cap === 'captured') {
      if (!urls.length) errors.push('E-CAPTURE-URL');
    } else if (cap === 'none' || cap === 'missing') {
      if (urls.length) errors.push('E-CAPTURE-CONFLICT');
      urls = [];
    } else {
      errors.push('E-CAPTURE');
    }
    return { urls: urls, errors: errors };
  }

  // 修改回答正文后：清除回答级来源确认，并把已确认候选退回待核实。
  // 正文变化可能改变引用语境，旧的确认不再可信，必须显式重新确认。
  function resetSourceOnAnswerEdit(task) {
    if (!task || typeof task !== 'object') return task;
    task.source_capture = 'unconfirmed';
    (task.candidates || []).forEach(function (c) {
      if (c && c.decision === 'confirmed') c.decision = 'pending';
    });
    return task;
  }

  // 把候选链接的 URL 按 | 拼接（与 geo_audit.parse_citations 的分隔符一致）
  function joinCitations(urls) {
    return (urls || []).filter(Boolean).join('|');
  }

  function extractUrlCandidates(text) {
    // 仅从回答正文抽取 URL 作为“候选”，不判定是否为引用来源
    var s = String(text || '');
    var re = /https?:\/\/[^\s<>"'）)]+/g;
    var m, out = [], seen = {};
    while ((m = re.exec(s)) !== null) {
      var u = m[0].replace(/[.,;，。；]+$/, '');
      if (!seen[u]) { seen[u] = 1; out.push({ url: u, decision: 'pending' }); }
    }
    return out;
  }

  /* ---------- 时间：sampled_at 必须带时区；recorded_at / imported_at 只进状态 ---------- */
  function nowISO() {
    return new Date().toISOString(); // 以 Z 结尾，Python parse_dt 会把 Z 归一为 +00:00
  }

  function hasTimezone(s) {
    var t = String(s || '').trim();
    if (!t) return false;
    if (/[zZ]$/.test(t)) return true;
    return /[+-]\d{2}:\d{2}$/.test(t);
  }

  /* ---------- 导出：逐条校验后生成十列 CSV 行 ---------- */
  function answerIdFor(task, index) {
    // 稳定 answer_id：从 task_id 派生，与录入顺序无关
    return 'A-' + String(task.task_id || '').replace(/^T-/, '');
  }

  function rowFromTask(task, index) {
    var src = confirmSource(task);
    return {
      answer_id: answerIdFor(task, index),
      query_id: task.query_id,
      engine: task.engine,
      round: task.round,
      sampled_at: task.sampled_at,
      answer_text: task.answer_text,
      cited_urls: joinCitations(src.urls),
      source_capture: src.urls.length || task.source_capture === 'captured' ? 'captured' : task.source_capture,
      screenshot_note: task.screenshot_note || '',
      operator_note: task.operator_note || ''
    };
  }

  // 单条任务导出条件校验（与 status 无关）。
  // confirmAnswer 预检必须用它：待确认任务是 draft 状态，若走 exportRows 会因
  // status!=='answer_confirmed' 被跳过，导致空回答/无时区/来源未确认被错误放行。
  function checkTask(t, index) {
    var errors = [];
    var tag = t.task_id || ('#' + ((index || 0) + 1));
    if (String(t.answer_text || '').trim().length < 10) errors.push(tag + ': E-EMPTY-ANSWER');
    if (!hasTimezone(t.sampled_at)) errors.push(tag + ': E-TIME');
    if (!t.sampled_at_confirmed) errors.push(tag + ': E-TIME-UNCONFIRMED');
    var src = confirmSource(t);
    for (var e = 0; e < src.errors.length; e++) errors.push(tag + ': ' + src.errors[e]);
    return errors;
  }

  function exportRows(state) {
    var errors = [], rows = [], seenCell = {}, seenId = {};
    var tasks = state.tasks || [];
    for (var i = 0; i < tasks.length; i++) {
      var t = tasks[i];
      if (t.status !== 'answer_confirmed') continue;
      var errs = checkTask(t, i);
      for (var k = 0; k < errs.length; k++) errors.push(errs[k]);
      var tag = t.task_id || ('#' + (i + 1));
      var key = t.query_id + '|' + t.engine + '|' + t.round;
      if (seenCell[key]) errors.push(tag + ': E-DUP-CELL');
      seenCell[key] = 1;
      var aid = answerIdFor(t, i);
      if (seenId[aid]) errors.push(tag + ': E-DUP-ID');
      seenId[aid] = 1;
      rows.push(rowFromTask(t, i));
    }
    return { rows: rows, errors: errors, fields: ANSWER_FIELDS.slice() };
  }

  /* ---------- 保存与冲突：revision 单调、prev_fingerprint 绑定 ---------- */
  function bumpRevision(state) {
    var next = JSON.parse(JSON.stringify(state));
    next.prev_fingerprint = stateFingerprint(state);
    next.revision = Number(state.revision || 0) + 1;
    return next;
  }

  function canSave(state, diskState) {
    // diskState 为 null 表示首次保存；否则页面所读版本必须与磁盘一致
    if (!diskState) return { ok: true, reason: 'first_save' };
    var fp = stateFingerprint(diskState);
    if (String(diskState.revision) !== String(state.revision)) return { ok: false, reason: 'revision_conflict' };
    if (fp !== state.prev_fingerprint) return { ok: false, reason: 'fingerprint_conflict' };
    return { ok: true, reason: 'matched' };
  }

  function validateStateShape(state) {
    var errs = [];
    if (!state || typeof state !== 'object') return ['E-STATE-NOT-OBJECT'];
    if (state.state_schema !== STATE_SCHEMA) errs.push('E-STATE-SCHEMA');
    if (!state.snapshot) errs.push('E-STATE-SNAPSHOT');
    if (!Array.isArray(state.tasks)) errs.push('E-STATE-TASKS');
    if (state.task_snapshot_fingerprint !== taskFingerprint(state.snapshot || {})) errs.push('E-SNAPSHOT-FINGERPRINT');
    return errs;
  }

  return {
    ANSWER_FIELDS: ANSWER_FIELDS,
    SOURCE_STATES: SOURCE_STATES,
    TASK_STATUSES: TASK_STATUSES,
    CANDIDATE_DECISIONS: CANDIDATE_DECISIONS,
    STATE_SCHEMA: STATE_SCHEMA,
    canonical: canonical,
    fnv1a64: fnv1a64,
    taskFingerprint: taskFingerprint,
    stateFingerprint: stateFingerprint,
    stableTaskId: stableTaskId,
    buildTasks: buildTasks,
    newState: newState,
    csvEscape: csvEscape,
    serializeCSV: serializeCSV,
    parseCSV: parseCSV,
    confirmSource: confirmSource,
    resetSourceOnAnswerEdit: resetSourceOnAnswerEdit,
    checkTask: checkTask,
    joinCitations: joinCitations,
    extractUrlCandidates: extractUrlCandidates,
    nowISO: nowISO,
    hasTimezone: hasTimezone,
    answerIdFor: answerIdFor,
    rowFromTask: rowFromTask,
    exportRows: exportRows,
    bumpRevision: bumpRevision,
    canSave: canSave,
    validateStateShape: validateStateShape
  };
});
