#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GEO brand AI-visibility audit toolkit (standard library only, offline).

Pipeline:
    plan      -> questions.csv, plan.json, sampling_worksheet.html, sampling_workbench.html
    export-workbench -> answers.csv + import_report.json (from workbench state JSON)
    validate  -> validation_report.json
    analyze   -> metrics.json, evidence_answers.csv, question_matrix.csv, action_plan.csv, evidence_chain.json
    verify    -> verify_result.json (recomputes every answer/artifact hash and chain_digest)
    report    -> report.html, report.md (embeds chain fingerprint + rubric fingerprint)
    check     -> qa_result.json (17 gate checks)
    pack      -> delivery folder + zip via deliver_pack.py

Design rules:
    * No network calls in this script. Answers are collected by an operator in the
      public UIs of AI platforms and imported as answers.csv.
    * Every number shown in the report comes from metrics.json, which is computed
      deterministically from the raw answers plus the client profile.
    * Scoring weights/thresholds live in ../data/rubric.json (rubric_version +
      sha256 fingerprint are recorded in metrics.json and the report).
    * The composite index is an internal diagnostic index with fixed public weights.
      It is not a platform ranking and does not predict traffic or revenue.

Exit codes: 0 ok / 1 input or usage error / 2 QA gate, chain verify or self-test failed / 3 runtime or environment error.
"""
import argparse
import csv
import hashlib
import html
import json
import math
import os
import re
import shutil
import sys
import tempfile
import unicodedata
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import evidence_chain  # noqa: E402  (sibling module in scripts/)
import deliver_pack  # noqa: E402

from geo_core import *  # noqa: F401,F403
from geo_core import _JS_FNV_VECTOR  # noqa: F401 (selftest vector)
from geo_report import *  # noqa: F401,F403 (report commands)

# --------------------------------------------------------------------------
# Profile validation & plan generation
# --------------------------------------------------------------------------
def _iter_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_strings(v)


def validate_profile(profile):
    errors, warnings = [], []
    for s in _iter_strings(profile):
        if "【" in s or "】" in s:
            errors.append("E-PROFILE-PLACEHOLDER: client_profile.json 仍含模板占位符（%s），请替换为真实信息后再运行 plan" % s[:24])
            break
    brand = profile.get("brand") if isinstance(profile, dict) else None
    if not isinstance(brand, dict):
        return ["E-PROFILE-BRAND: profile.brand 缺失或不是对象"], warnings
    if not str(brand.get("name") or "").strip():
        errors.append("E-PROFILE-BRAND: brand.name 必填：品牌主名称")
    if not str(brand.get("category") or "").strip():
        errors.append("E-PROFILE-CATEGORY: brand.category 必填：品类/业务描述，用于生成问题集")
    domains = [norm_domain(d) for d in (brand.get("owned_domains") or []) if str(d).strip()]
    if not domains:
        errors.append("E-PROFILE-DOMAINS: brand.owned_domains 必填：至少 1 个品牌自有域名（用于引用归类）")
    comps = profile.get("competitors") or []
    if not isinstance(comps, list) or not comps:
        errors.append("E-PROFILE-COMPETITORS: competitors 必填：至少 1 个直接竞品（建议 3-5 个）")
    else:
        if len(comps) > 8:
            errors.append("E-PROFILE-COMPETITORS-MAX: competitors 最多 8 个，保持竞品集合稳定")
        if len(comps) < 3:
            warnings.append("competitors 少于 3 个，SoV 与对比类问题代表性有限")
        for i, c in enumerate(comps):
            if not isinstance(c, dict) or not str(c.get("name") or "").strip():
                errors.append("E-PROFILE-COMPETITOR-NAME: competitors[%d].name 必填" % i)
    engines = profile.get("engines") or []
    if not isinstance(engines, list) or not engines:
        errors.append("E-PROFILE-ENGINES: engines 必填：至少 1 个目标 AI 平台（建议 3-5 个）")
    plan = profile.get("plan") or {}
    rounds = plan.get("rounds", 3)
    qcount = plan.get("question_count", 10)
    try:
        rounds = int(rounds)
    except Exception:
        rounds = -1
    try:
        qcount = int(qcount)
    except Exception:
        qcount = -1
    if rounds < 1 or rounds > 6:
        errors.append("E-PROFILE-ROUNDS: plan.rounds 需为 1-6 的整数（建议 3）")
    if qcount < 6 or qcount > 12:
        errors.append("E-PROFILE-QCOUNT: plan.question_count 需为 6-12 的整数（建议 10）")
    if not str(brand.get("target_audience") or "").strip():
        warnings.append("brand.target_audience 缺失，问题集将使用默认受众「中小企业」")
    if str(profile.get("client_id") or "").strip() == "":
        warnings.append("client_id 缺失，将使用 demo 作为目录标识")
    return errors, warnings


def generate_questions(profile, count):
    brand = profile["brand"]
    bname = str(brand.get("name")).strip()
    category = str(brand.get("category")).strip()
    audience = str(brand.get("target_audience") or "中小企业").strip()
    comps = [str(c.get("name")).strip() for c in (profile.get("competitors") or []) if str(c.get("name") or "").strip()]
    out, ci = [], 0
    for stage, weight, tpl in QUESTION_TEMPLATES:
        if len(out) >= count:
            break
        if "{competitor}" in tpl:
            if not comps:
                continue
            comp = comps[ci % len(comps)]
            ci += 1
        else:
            comp = ""
        text = (tpl.replace("{brand}", bname).replace("{category}", category)
                .replace("{audience}", audience).replace("{competitor}", comp))
        out.append({"stage": stage, "intent_weight": weight, "query_text": text})
    if len(out) < count:
        # top up with non-competitor templates if competitors ran out
        for stage, weight, tpl in QUESTION_TEMPLATES:
            if len(out) >= count:
                break
            if "{competitor}" in tpl:
                continue
            text = (tpl.replace("{brand}", bname).replace("{category}", category)
                    .replace("{audience}", audience).replace("{competitor}", ""))
            if not any(q["query_text"] == text for q in out):
                out.append({"stage": stage, "intent_weight": weight, "query_text": text})
    return out[:count]


def cmd_plan(args):
    outdir = Path(args.dir)
    outdir.mkdir(parents=True, exist_ok=True)
    profile_path = Path(args.profile) if args.profile else outdir / "client_profile.json"
    if not profile_path.exists():
        print("ERROR [E-PROFILE-MISSING] 找不到客户档案 %s（可用 --profile 指定，或先按模板填写并保存到该目录）" % profile_path, file=sys.stderr)
        return 1
    profile = read_json(profile_path)
    errors, warnings = validate_profile(profile)
    if errors:
        print("ERROR [E-PROFILE-INVALID] 客户档案未通过校验：", file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        return 1
    if args.questions:
        custom = read_json(args.questions)
        if not isinstance(custom, list) or not custom:
            print("ERROR: --questions 需为 JSON 数组，每项包含 stage 与 query_text", file=sys.stderr)
            return 1
        questions = []
        for i, q in enumerate(custom, 1):
            stage = str(q.get("stage") or "use_case").strip()
            if stage not in STAGE_LABELS:
                stage = "use_case"
            try:
                weight = float(q.get("intent_weight", 1.0))
            except Exception:
                weight = 1.0
            questions.append({"stage": stage, "intent_weight": round(weight, 2), "query_text": str(q.get("query_text", "")).strip()})
        if any(not q["query_text"] for q in questions):
            print("ERROR: --questions 中存在空的 query_text", file=sys.stderr)
            return 1
    else:
        questions = generate_questions(profile, int(profile["plan"].get("question_count", 10)))
    plan_cfg = profile.get("plan") or {}
    rounds = int(plan_cfg.get("rounds", 3))
    engines = [str(e).strip() for e in profile.get("engines") or [] if str(e).strip()]
    qrows = []
    for i, q in enumerate(questions, 1):
        qrows.append({
            "query_id": "Q%02d" % i,
            "stage": q["stage"],
            "intent_weight": "%.2f" % float(q["intent_weight"]),
            "query_text": q["query_text"],
        })
    write_csv(outdir / "questions.csv", ["query_id", "stage", "intent_weight", "query_text"], qrows)
    plan = {
        "schema": "geo-audit-plan/v1",
        "client_id": str(profile.get("client_id") or "demo"),
        "brand": profile["brand"].get("name"),
        "engines": engines,
        "rounds": rounds,
        "question_count": len(qrows),
        "query_ids": [r["query_id"] for r in qrows],
        "planned_runs": len(qrows) * len(engines) * rounds,
        "sampling_method": "manual_public_ui",
        "sampling_batch_id": str(plan_cfg.get("sampling_batch_id") or ("B-" + datetime.now(TZ_CN).strftime("%Y%m%d"))),
        "sampling_note": "由操作者在各 AI 平台公开界面逐题提问，将原始回答、引擎、时间、引用 URL 记录到 answers.csv；本技能不自动抓取平台，也不调用平台 API。",
    }
    write_json(outdir / "plan.json", plan)
    write_text(outdir / "sampling_worksheet.html", build_sampling_worksheet(profile, plan, qrows))
    write_text(outdir / "sampling_workbench.html", build_sampling_workbench(profile, plan, qrows))
    print("PLAN OK: %d questions x %d engines x %d rounds = %d runs" % (len(qrows), len(engines), rounds, plan["planned_runs"]))
    print("Wrote:", outdir / "questions.csv", "|", outdir / "plan.json", "|", outdir / "sampling_worksheet.html", "|", outdir / "sampling_workbench.html")
    for w in warnings:
        print("WARN: " + w)
    return 0


def build_sampling_worksheet(profile, plan, qrows):
    eng = plan["engines"]
    rounds = plan["rounds"]
    rows_html = []
    for q in qrows:
        cells = []
        for e in eng:
            boxes = []
            for r in range(1, rounds + 1):
                boxes.append('<span class="pill">%s · R%d</span>' % (html.escape(e), r))
            cells.append('<td><div class="q">%s</div><div class="pills">%s</div></td>' % (html.escape(q["query_text"]), "".join(boxes)))
        rows_html.append("<tr><td><b>%s</b><br><span class='muted'>%s</span></td>%s</tr>" % (
            html.escape(q["query_id"]), html.escape(STAGE_LABELS.get(q["stage"], q["stage"])), "".join(cells)))
    head = "".join("<th>%s</th>" % html.escape(e) for e in eng)
    demo_banner = '<div class="warn">演示合成数据：仅用于展示格式与流程，不代表任何真实品牌或真实 AI 回答。</div>' if profile.get("is_demo") else ""
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>GEO 采样工作表 - %(brand)s</title>
<style>
body{font-family:"PingFang SC","Microsoft YaHei",system-ui,sans-serif;margin:24px;color:#0f172a;background:#f8fafc}
h1{font-size:22px;margin:0 0 6px}h2{font-size:16px;margin:22px 0 8px}.meta{color:#475569;font-size:13px;line-height:1.8}
.warn{background:#fef3c7;border:1px solid #f59e0b;padding:10px 12px;border-radius:8px;margin:10px 0;font-size:13px}
table{border-collapse:collapse;width:100%%;background:#fff;font-size:12.5px}th,td{border:1px solid #e2e8f0;padding:8px;vertical-align:top;text-align:left}
th{background:#f1f5f9}.q{font-weight:600;margin-bottom:6px}.pills{display:flex;flex-wrap:wrap;gap:4px}.pill{background:#eff6ff;color:#1d4ed8;border-radius:99px;padding:2px 7px;font-size:11px;white-space:nowrap}
.muted{color:#64748b;font-size:11px}code{background:#f1f5f9;padding:1px 4px;border-radius:4px}@media print{body{margin:8mm}}
</style></head><body>
<h1>GEO 采样工作表 · %(brand)s</h1>
<div class="meta">计划样本量：%(qcount)d 问 × %(ecount)d 平台 × %(rounds)d 轮 = <b>%(runs)d</b> 条；采样方式：在 AI 平台公开界面逐题提问并复制原始回答。</div>
%(demo_banner)s
<h2>操作步骤</h2>
<ol class="meta">
<li>对每个平台新建独立会话（或每次清空上下文），按题号逐条提问，避免前序问题污染。</li>
<li>把回答原文整段复制到 answers.csv 的 answer_text 列；不要摘要、不要改写。页面有引用来源的，把 URL 用竖线 | 分隔填入 cited_urls；平台未展示来源填 source_capture=none；忘记记录填 missing。</li>
<li>相同问题、相同平台、不同轮次用 round=1/2/3 记录；每条记录生成唯一 answer_id（如 A0001）。</li>
<li>采样完成后运行 validate，补齐缺失样本；覆盖率达到 90%% 以上再进入分析。</li>
</ol>
<h2>问题 × 平台矩阵</h2>
<table><thead><tr><th style="width:34%%">问题</th>%(head)s</tr></thead><tbody>%(rows)s</tbody></table>
<h2>记录字段（answers.csv）</h2>
<div class="meta"><code>answer_id, query_id, engine, round, sampled_at, answer_text, cited_urls, source_capture, screenshot_note, operator_note</code></div>
</body></html>
""" % {
        "brand": html.escape(str(profile["brand"].get("name"))),
        "qcount": len(qrows), "ecount": len(eng), "rounds": rounds, "runs": plan["planned_runs"],
        "demo_banner": demo_banner, "head": head, "rows": "".join(rows_html),
    }


def build_workbench_snapshot(profile, plan, qrows):
    """工作台内嵌的任务快照：由 plan 生成并校验，避免浏览器 file:// 读取相邻文件。"""
    return {
        "client_id": str(plan.get("client_id") or "demo"),
        "brand": str(plan.get("brand") or ""),
        "engines": [str(e) for e in plan.get("engines") or []],
        "rounds": int(plan.get("rounds") or 0),
        "query_ids": [str(q) for q in plan.get("query_ids") or []],
        "questions": [
            {"query_id": str(q["query_id"]), "stage": str(q["stage"]),
             "intent_weight": str(q["intent_weight"]), "query_text": str(q["query_text"])}
            for q in qrows
        ],
        "sampling_method": str(plan.get("sampling_method") or "manual_public_ui"),
        "sampling_batch_id": str(plan.get("sampling_batch_id") or ("B-" + datetime.now(TZ_CN).strftime("%Y%m%d"))),
        "is_demo": bool(profile.get("is_demo")),
    }


def build_sampling_workbench(profile, plan, qrows):
    """生成单文件离线工作台 HTML：内嵌 core.js 与任务快照；不联网、不调用 AI 平台。"""
    tpl_path = SKILL_DIR / "templates" / "sampling_workbench.template.html"
    core_path = SKILL_DIR / "assets" / "workbench_core.js"
    if not tpl_path.exists() or not core_path.exists():
        raise FileNotFoundError("工作台模板或核心脚本缺失：%s / %s" % (tpl_path, core_path))
    tpl = tpl_path.read_text(encoding="utf-8")
    core_js = core_path.read_text(encoding="utf-8")
    snap = build_workbench_snapshot(profile, plan, qrows)
    # 安全：快照里的 </script> 会提前闭合脚本标签，必须转义
    snap_json = json.dumps(snap, ensure_ascii=False).replace("</", "<\\/")
    out = tpl.replace("{{CORE_JS}}", core_js)
    out = out.replace("{{TASK_SNAPSHOT}}", snap_json)
    out = out.replace("{{BRAND}}", html.escape(str(plan.get("brand") or "")))
    out = out.replace("{{CLIENT_ID}}", html.escape(snap["client_id"]))
    out = out.replace("{{BATCH}}", html.escape(snap["sampling_batch_id"]))
    out = out.replace("{{PLANNED}}", str(plan.get("planned_runs") or 0))
    # 指纹用纯 hashlib 占位，界面由 WorkbenchCore.taskFingerprint 计算并显示
    out = out.replace("{{SNAP_FP}}", "见状态文件")
    return out


def build_workbench_state(outdir, confirm_count=0, mutate=None):
    """构造工作台状态（供 fixtures/selftest 用；与 JS newState/buildTasks 对齐）。"""
    outdir = Path(outdir)
    plan = read_json(outdir / "plan.json")
    qfields, qrows = read_csv(outdir / "questions.csv")
    profile_path = outdir / "client_profile.json"
    profile = read_json(profile_path) if profile_path.exists() else {}
    snap = build_workbench_snapshot(profile, plan, qrows)
    tasks = []
    for qid in snap["query_ids"]:
        for ei, eng in enumerate(snap["engines"], 1):
            for r in range(1, int(snap["rounds"]) + 1):
                tasks.append({
                    "task_id": "T-%s-E%02d-R%d" % (re.sub(r"[^A-Za-z0-9_-]", "", qid), ei, r),
                    "query_id": qid, "engine": eng, "round": r,
                    "status": "not_started", "answer_text": "", "sampled_at": "",
                    "sampled_at_confirmed": False, "source_capture": "unconfirmed",
                    "candidates": [], "screenshot_note": "", "operator_note": "",
                    "retry_reason": "", "recorded_at": "", "imported_at": None,
                })
    state = {"state_schema": "geo-workbench-state/v1", "revision": 0, "prev_fingerprint": "",
             "task_snapshot_fingerprint": fnv1a64(js_canonical(snap)), "snapshot": snap, "tasks": tasks}
    for i, t in enumerate(tasks[:max(0, int(confirm_count))]):
        t["answer_text"] = "这是一段足够长的中文回答原文用于验证导出逻辑，包含品牌名称与测试内容以及足够的信息量。"
        t["sampled_at"] = "2026-12-19T10:30:00+08:00"
        t["sampled_at_confirmed"] = True
        t["source_capture"] = "captured" if i % 3 == 0 else "none"
        if i % 3 == 0:
            t["candidates"] = [{"url": "https://example.com/a", "decision": "confirmed"}]
        t["status"] = "answer_confirmed"
        t["recorded_at"] = "2026-12-19T10:31:00Z"
    if mutate == "none_with_url" and tasks:
        tasks[0]["source_capture"] = "none"  # 保留已确认 URL -> 应被 Python 端拒绝
    elif mutate == "bad_time" and tasks:
        tasks[0]["sampled_at"] = "2026-12-19T10:30:00"  # 无时区
    elif mutate == "wrong_binding":
        snap["client_id"] = "another-client"
    elif mutate == "bad_schema":
        state["state_schema"] = "unknown/v9"
    elif mutate == "tamper_fp":
        state["task_snapshot_fingerprint"] = "0000000000000000"
    elif mutate == "zero":
        for t in tasks:
            t["status"] = "not_started"
    return state


def fnv1a64(text):
    """与 assets/workbench_core.js 的 fnv1a64 一一对应（UTF-8 字节，FNV-1a 64-bit）。"""
    h = 0xCBF29CE484222325
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return format(h, "016x")


def js_canonical(obj):
    """与 workbench_core.js 的 canonical() 对齐：键排序、无空白、null 保留。"""
    if obj is None or isinstance(obj, bool) or isinstance(obj, (int, float, str)):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    if isinstance(obj, list):
        return "[" + ",".join(js_canonical(x) for x in obj) + "]"
    if isinstance(obj, dict):
        keys = sorted(str(k) for k in obj if obj[k] is not None)
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + js_canonical(obj[k]) for k in keys) + "}"
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
ANSWER_COLUMNS = ["answer_id", "query_id", "engine", "round", "sampled_at", "answer_text", "cited_urls", "source_capture"]
VALID_CAPTURE = ("captured", "none", "missing")


def parse_dt(s):
    s = (s or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except Exception:
        return None
    # 采样时间必须带时区偏移，否则跨记录排序会混入 naive/aware 时间导致分析失败
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def run_validation(profile, outdir):
    outdir = Path(outdir)
    errors, warnings = [], []
    info = {"planned_runs": 0, "valid_runs": 0, "coverage": 0.0}
    plan_path, q_path, a_path = outdir / "plan.json", outdir / "questions.csv", outdir / "answers.csv"
    for p, label in ((plan_path, "plan.json"), (q_path, "questions.csv"), (a_path, "answers.csv")):
        if not p.exists():
            errors.append({"code": "E-MISSING-FILE", "message": "缺少 %s；请先运行 plan 并填写 answers.csv" % label})
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": info}
    plan = read_json(plan_path)
    q_fields, qrows = read_csv(q_path)
    a_fields, arows = read_csv(a_path)
    for col in ("query_id", "stage", "intent_weight", "query_text"):
        if col not in q_fields:
            errors.append({"code": "E-QUESTIONS-HEADER", "message": "questions.csv 缺少列 %s" % col})
    for col in ANSWER_COLUMNS:
        if col not in a_fields:
            errors.append({"code": "E-ANSWERS-HEADER", "message": "answers.csv 缺少列 %s（应包含 %s）" % (col, ",".join(ANSWER_COLUMNS))})
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "stats": info}
    qids = [r["query_id"].strip() for r in qrows]
    plan_qids = list(plan.get("query_ids") or qids)
    engines = [str(e).strip() for e in plan.get("engines") or []]
    rounds = int(plan.get("rounds") or 0)
    if plan_qids != qids:
        errors.append({"code": "E-PLAN-MISMATCH", "message": "questions.csv 的 query_id 与 plan.json 不一致；请重新运行 plan 或不要手改 plan"})
    planned_cells = [(q, e, r) for q in plan_qids for e in engines for r in range(1, rounds + 1)]
    info["planned_runs"] = len(planned_cells)
    seen_id, seen_cell = {}, {}
    valid_rows = []
    for idx, row in enumerate(arows, start=2):
        rid = (row.get("answer_id") or "").strip()
        qid = (row.get("query_id") or "").strip()
        eng = (row.get("engine") or "").strip()
        rnd_raw = (row.get("round") or "").strip()
        cap = (row.get("source_capture") or "").strip().lower()
        text = row.get("answer_text") or ""
        cite = row.get("cited_urls") or ""
        if not rid:
            errors.append({"code": "E-ROW", "message": "第 %d 行：answer_id 为空" % idx}); continue
        if rid in seen_id:
            errors.append({"code": "E-DUP-ID", "message": "第 %d 行：answer_id 重复（%s）" % (idx, rid)}); continue
        seen_id[rid] = idx
        if qid not in plan_qids:
            errors.append({"code": "E-UNKNOWN-Q", "message": "第 %d 行：query_id %s 不在 questions.csv 中" % (idx, qid)}); continue
        if eng not in engines:
            errors.append({"code": "E-UNKNOWN-ENGINE", "message": "第 %d 行：engine %s 不在 plan.engines 中（%s）" % (idx, eng, ",".join(engines))}); continue
        if not re.match(r"^[1-9][0-9]*$", rnd_raw) or not (1 <= int(rnd_raw) <= rounds):
            errors.append({"code": "E-ROUND", "message": "第 %d 行：round 需为 1-%d 的整数，当前为 %s" % (idx, rounds, rnd_raw)}); continue
        rnd = int(rnd_raw)
        if not parse_dt(row.get("sampled_at")):
            errors.append({"code": "E-TIME", "message": "第 %d 行：sampled_at 不是 ISO 时间（例：2026-12-10T10:30:00+08:00）" % idx}); continue
        if len(text.strip()) < 10:
            errors.append({"code": "E-EMPTY-ANSWER", "message": "第 %d 行：answer_text 为空或过短（<10 字符），请粘贴回答原文" % idx}); continue
        if len(text.strip()) < 30:
            warnings.append({"code": "W-SHORT-ANSWER", "message": "第 %d 行：answer_text 少于 30 字符，可能未完整复制" % idx})
        if cap not in VALID_CAPTURE:
            errors.append({"code": "E-CAPTURE", "message": "第 %d 行：source_capture 需为 captured / none / missing" % idx}); continue
        if cap == "captured" and not cite.strip():
            errors.append({"code": "E-CAPTURE-URL", "message": "第 %d 行：source_capture=captured 时 cited_urls 不能为空；若无来源请改填 none" % idx}); continue
        if cap == "captured" and cite.strip():
            _cites, _bad = parse_citations(cite, [], [])
            if _bad or not _cites:
                errors.append({"code": "E-CAPTURE-URL", "message": "第 %d 行：source_capture=captured 但 cited_urls 无可解析 URL（如未记录来源请改填 none/missing）" % idx}); continue
        if cap in ("none", "missing") and cite.strip():
            errors.append({"code": "E-CAPTURE-CONFLICT", "message": "第 %d 行：source_capture=%s 时 cited_urls 必须为空；有已确认引用请改填 captured" % (idx, cap)}); continue
        key = (qid, eng, rnd)
        if key in seen_cell:
            errors.append({"code": "E-DUP-CELL", "message": "第 %d 行：与第 %d 行重复（同一 query_id/engine/round）" % (idx, seen_cell[key])}); continue
        seen_cell[key] = idx
        valid_rows.append((rid, qid, eng, rnd, cap))
    missing = [c for c in planned_cells if c not in seen_cell]
    valid = len(valid_rows)
    info["valid_runs"] = valid
    info["missing_runs"] = len(missing)
    info["coverage"] = round(valid / len(planned_cells), 4) if planned_cells else 0.0
    per_q = {}
    per_e = {}
    for qid, eng, rnd in planned_cells:
        per_q[qid] = per_q.get(qid, 0) + (1 if (qid, eng, rnd) in seen_cell else 0)
        per_e[eng] = per_e.get(eng, 0) + (1 if (qid, eng, rnd) in seen_cell else 0)
    info["per_question_runs"] = per_q
    info["per_engine_runs"] = per_e
    if valid and info["coverage"] < GATE["hard_min"]:
        errors.append({"code": "E-COVERAGE", "message": "有效样本覆盖率 %.1f%% < %.0f%% 硬门槛：补齐采样后再分析（计划 %d 条，当前 %d 条）" % (
            info["coverage"] * 100, GATE["hard_min"] * 100, len(planned_cells), valid)})
    if valid and info["coverage"] < GATE["warn_min"]:
        warnings.append({"code": "W-COVERAGE", "message": "有效样本覆盖率 %.1f%% < %.0f%%，报告将标注为未满样本" % (
            info["coverage"] * 100, GATE["warn_min"] * 100)})
    zero_q = [q for q, n in per_q.items() if n == 0]
    if valid and zero_q:
        errors.append({"code": "E-Q-NO-DATA", "message": "以下问题没有任何样本：%s" % ",".join(zero_q)})
    zero_e = [e for e, n in per_e.items() if n == 0]
    if valid and zero_e:
        errors.append({"code": "E-ENGINE-NO-DATA", "message": "以下平台没有任何样本（如不测该平台，请从 profile.engines 删除后重新 plan）：%s" % ",".join(zero_e)})
    for e, n in per_e.items():
        if n > 0 and n < 0.5 * len(plan_qids) * rounds:
            warnings.append({"code": "W-ENGINE-LOW", "message": "平台 %s 样本显著少于计划（%d 条），分平台结论将标注低样本" % (e, n)})
    return {"ok": not errors, "errors": errors, "warnings": warnings, "stats": info,
            "checked_at": "deterministic", "plan": {"engines": engines, "rounds": rounds, "query_ids": plan_qids}}


def cmd_export_workbench(args):
    """把工作台状态 JSON 转成标准十列 answers.csv；校验失败保留原 CSV 不变。"""
    state_path = Path(args.state)
    outdir = Path(args.dir)
    out_csv = Path(args.out) if args.out else outdir / "answers.csv"
    report_path = Path(args.report) if args.report else outdir / "import_report.json"
    if not state_path.exists():
        print("ERROR [E-WB-STATE-MISSING] 找不到工作台状态文件 %s" % state_path, file=sys.stderr)
        return 1
    try:
        state = read_json(state_path)
    except Exception as e:
        print("ERROR [E-WB-STATE-CORRUPT] 状态文件 JSON 损坏：%s（原 answers.csv 未改动）" % e, file=sys.stderr)
        return 1

    report = {
        "schema": "geo-workbench-import/v1", "ok": False,
        "state_schema": None, "revision": None, "task_snapshot_fingerprint": None,
        "imported": [], "skipped": [], "anomalies": [], "review": [],
        "errors": [], "counts": {"imported": 0, "skipped": 0, "anomaly": 0, "review": 0},
    }

    def fail(code, msg):
        report["errors"].append({"code": code, "message": msg})

    # 1) schema 校验
    if not isinstance(state, dict):
        fail("E-WB-SCHEMA", "状态文件根节点不是对象")
        write_json(report_path, report); return 1
    report["state_schema"] = state.get("state_schema")
    report["revision"] = state.get("revision")
    report["task_snapshot_fingerprint"] = state.get("task_snapshot_fingerprint")
    if state.get("state_schema") != "geo-workbench-state/v1":
        fail("E-WB-SCHEMA", "state_schema 需为 geo-workbench-state/v1（当前 %s）" % state.get("state_schema"))
    snapshot = state.get("snapshot")
    tasks = state.get("tasks")
    if not isinstance(snapshot, dict):
        fail("E-WB-SNAPSHOT", "缺少 snapshot 任务快照")
    if not isinstance(tasks, list):
        fail("E-WB-TASKS", "缺少 tasks 数组")
    if report["errors"]:
        write_json(report_path, report)
        print("EXPORT-WORKBENCH FAILED: 状态结构校验未通过（原 answers.csv 未改动）")
        for e in report["errors"]: print("  ERROR [%s] %s" % (e["code"], e["message"]))
        return 1

    # 2) 任务快照指纹自洽 + 与 plan/questions 比对
    if fnv1a64(js_canonical(snapshot)) != state.get("task_snapshot_fingerprint"):
        fail("E-WB-SNAPSHOT-FP", "状态文件内题集指纹与 snapshot 内容不一致（状态被篡改或版本不匹配）")
    plan_path, q_path = outdir / "plan.json", outdir / "questions.csv"
    if plan_path.exists() and q_path.exists():
        plan = read_json(plan_path)
        qfields, qrows = read_csv(q_path)
        expected = build_workbench_snapshot(read_json(Path(args.profile)) if args.profile and Path(args.profile).exists() else {},
                                            plan, qrows)
        # 逐字段比对绑定项（批次允许状态文件保留原值，但客户/题集/平台/轮次必须一致）
        for key in ("client_id", "brand", "engines", "rounds", "query_ids", "questions", "sampling_method"):
            if snapshot.get(key) != expected.get(key):
                fail("E-WB-BINDING", "任务快照 %s 与当前目录 plan.json/questions.csv 不一致，禁止跨客户/跨批次合并" % key)
                break
        if expected.get("sampling_batch_id") and snapshot.get("sampling_batch_id") != expected.get("sampling_batch_id"):
            fail("E-WB-BATCH", "采样批次 ID 不匹配（状态 %s / 目录 %s）" % (snapshot.get("sampling_batch_id"), expected.get("sampling_batch_id")))
    else:
        report["review"].append({"code": "W-WB-NO-PLAN", "message": "客户目录缺少 plan.json/questions.csv，跳过绑定比对；请确认状态文件来自同一任务"})

    # 3) 逐条校验并生成十列
    qids = [str(q) for q in snapshot.get("query_ids") or []]
    engines = [str(e) for e in snapshot.get("engines") or []]
    rounds = int(snapshot.get("rounds") or 0)
    seen_id, seen_cell = {}, {}
    rows = []
    for idx, t in enumerate(tasks, start=1):
        if not isinstance(t, dict):
            fail("E-WB-TASK", "第 %d 条任务不是对象" % idx); continue
        tid = str(t.get("task_id") or ("#" + str(idx)))
        status = t.get("status")
        if status not in ("not_started", "draft", "answer_confirmed", "retry_needed"):
            fail("E-WB-STATUS", "%s：非法 status %s" % (tid, status)); continue
        if status == "retry_needed":
            report["anomalies"].append({"task_id": tid, "reason": t.get("retry_reason") or "未填写"})
            report["counts"]["anomaly"] += 1
            continue
        if status != "answer_confirmed":
            report["skipped"].append({"task_id": tid, "status": status})
            report["counts"]["skipped"] += 1
            continue
        # 稳定任务 ID 校验：与 query_id/engine/round 的派生结果一致
        eng_idx = None
        try:
            eng_idx = engines.index(str(t.get("engine"))) + 1
        except ValueError:
            pass
        if eng_idx is None:
            fail("E-WB-ENGINE", "%s：engine 不在任务快照平台列表中" % tid); continue
        expected_tid = "T-%s-E%02d-R%d" % (re.sub(r"[^A-Za-z0-9_-]", "", str(t.get("query_id"))), eng_idx, int(t.get("round") or 0))
        if tid != expected_tid:
            fail("E-WB-TASK-ID", "%s：任务 ID 与 query_id/engine/round 派生结果 %s 不一致" % (tid, expected_tid)); continue
        text = str(t.get("answer_text") or "")
        if len(text.strip()) < 10:
            fail("E-WB-EMPTY", "%s：回答原文为空或过短（<10）" % tid); continue
        if len(text.strip()) < 30:
            report["review"].append({"task_id": tid, "code": "W-SHORT-ANSWER", "message": "回答少于 30 字符，可能未完整复制"})
            report["counts"]["review"] += 1
        sampled = str(t.get("sampled_at") or "").strip()
        if not parse_dt(sampled):
            fail("E-WB-TIME", "%s：sampled_at 必须是带时区的 ISO 时间（如 2026-12-19T10:30:00+08:00）" % tid); continue
        if not t.get("sampled_at_confirmed"):
            fail("E-WB-TIME-CONFIRM", "%s：sampled_at 未由操作者确认为实际采样时间" % tid); continue
        cap = str(t.get("source_capture") or "").strip().lower()
        if cap not in VALID_CAPTURE:
            fail("E-WB-CAPTURE", "%s：source_capture 需为 captured/none/missing（当前 %s）" % (tid, cap)); continue
        # 候选链接：只取 confirmed 的 URL，Python 端再次校验状态与 URL 一致性
        cands = t.get("candidates") or []
        urls = []
        for c in cands:
            if isinstance(c, dict) and c.get("decision") == "confirmed":
                u = str(c.get("url") or "").strip()
                if u: urls.append(u)
        if cap == "captured":
            if not urls:
                fail("E-WB-CAPTURE-URL", "%s：source_capture=captured 但无已确认的可解析 URL" % tid); continue
            parsed, bad = parse_citations("|".join(urls), [], [])
            if bad or not parsed:
                fail("E-WB-CAPTURE-URL", "%s：captured 的 URL 不可解析（无效 %d 条）" % (tid, bad)); continue
        elif cap in ("none", "missing") and urls:
            fail("E-WB-CAPTURE-CONFLICT", "%s：source_capture=%s 但存在已确认 URL，必须清空或改 captured" % (tid, cap)); continue
        key = (str(t.get("query_id")), str(t.get("engine")), int(t.get("round") or 0))
        if key in seen_cell:
            fail("E-WB-DUP-CELL", "%s：与 %s 重复（同一 query_id/engine/round）" % (tid, seen_cell[key])); continue
        seen_cell[key] = tid
        aid = "A-" + tid[2:] if tid.startswith("T-") else "A-" + tid
        if aid in seen_id:
            fail("E-WB-DUP-ID", "%s：answer_id %s 重复" % (tid, aid)); continue
        seen_id[aid] = tid
        rows.append({
            "answer_id": aid,
            "query_id": str(t.get("query_id")),
            "engine": str(t.get("engine")),
            "round": str(t.get("round")),
            "sampled_at": sampled,
            "answer_text": text,
            "cited_urls": "|".join(urls) if cap == "captured" else "",
            "source_capture": cap,
            "screenshot_note": str(t.get("screenshot_note") or ""),
            "operator_note": str(t.get("operator_note") or ""),
        })
        report["imported"].append({"task_id": tid, "answer_id": aid, "source_capture": cap})
        report["counts"]["imported"] += 1

    if not rows:
        fail("E-WB-ZERO", "零条有效回答，不导出（不覆盖原 answers.csv）")
    if report["errors"]:
        attach_fixes(report)
        write_json(report_path, report)
        print("EXPORT-WORKBENCH FAILED: %d errors（原 answers.csv 未改动）" % len(report["errors"]))
        for e in report["errors"][:20]:
            print("  ERROR [%s] %s" % (e["code"], e["message"]))
            print("        fix: %s" % e.get("fix", fix_for(e["code"])))
        return 1

    # 4) 原子替换：先写同目录临时文件，全部成功后 os.replace
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".answers-", suffix=".csv", dir=str(out_csv.parent))
    os.close(fd)
    try:
        write_csv(Path(tmp_name), ANSWER_COLUMNS + ["screenshot_note", "operator_note"], rows)
        # 十列契约：ANSWER_COLUMNS 是前 8 列，补后 2 列
        os.replace(tmp_name, out_csv)
    except Exception as e:
        try: os.unlink(tmp_name)
        except OSError: pass
        fail("E-WB-WRITE", "写入 answers.csv 失败：%s（原文件未改动）" % e)
        write_json(report_path, report)
        return 1
    report["ok"] = True
    report["answers_csv"] = str(out_csv)
    write_json(report_path, report)
    print("EXPORT-WORKBENCH OK: %d imported / %d skipped / %d anomalies / %d review -> %s" % (
        report["counts"]["imported"], report["counts"]["skipped"], report["counts"]["anomaly"],
        report["counts"]["review"], out_csv))
    return 0


def cmd_report_issue(args):
    """G-T11: emit a sanitized feedback template (no credentials, no raw client data)."""
    from datetime import datetime, timezone
    code = getattr(args, "code", "") or ""
    desc = getattr(args, "describe", "") or ""
    out = Path(args.out) if getattr(args, "out", None) else Path("issue-report.md")
    tmpl = """# 问题反馈（GEO skill）

- 技能版本：{version}
- 评分口径：{rubric}（{rv}）
- 错误码：{code}
- 发生命令/场景：{desc}
- 复现步骤：
  1. 
  2. 
- 期望行为：
- 实际行为：

## 隐私边界（提交前自查）
- 已删除：账号、API Key、后台路径、客户真名、未公开财务数据、截图中的个人信息。
- 证据链/哈希可附，但不要附 raw answers.csv 中的敏感字段。

生成时间：{ts}（UTC）
""".format(version=VERSION, rubric=RUBRIC_VERSION, rv=RUBRIC_SHORT,
           code=code or "（未填）", desc=desc or "（未填）",
           ts=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    out.write_text(tmpl, encoding="utf-8")
    print("ISSUE TEMPLATE:", out, "（提交前按隐私边界自查；不含任何凭据）")
    return 0


def cmd_preview(args):
    """G-T08: print a normalized pre-flight summary after plan, before sampling/validate.

    Non-interactive by design: emits a human-readable summary plus a machine-readable
    preview.json. The caller (operator or model) confirms before proceeding; use the
    separate `--yes` flag only as a documented "user already confirmed" marker stored
    in preview.json. Does not block stdin, so QA/demo/fixtures stay unattended.
    """
    outdir = Path(args.dir)
    plan_path = outdir / "plan.json"
    if not plan_path.exists():
        print("ERROR [E-PREVIEW-INPUT] 找不到 plan.json；请先运行 plan", file=sys.stderr)
        return 1
    plan = read_json(plan_path)
    profile_path = Path(args.profile) if args.profile else outdir / "client_profile.json"
    profile = read_json(profile_path) if profile_path.exists() else {}
    comps = [c.get("name") for c in (profile.get("competitors") or []) if isinstance(c, dict) and c.get("name")]
    # answered cells from answers.csv if present
    answered = 0
    missing = 0
    answers_path = outdir / "answers.csv"
    seen = set()
    planned = set()
    for qid in plan.get("query_ids") or []:
        for eng in plan.get("engines") or []:
            for rnd in range(1, int(plan.get("rounds") or 0) + 1):
                planned.add((qid, eng, rnd))
    if answers_path.exists():
        fields, rows = read_csv(answers_path)
        for row in rows:
            key = (row.get("query_id"), row.get("engine"), row.get("round"))
            if key in planned and key not in seen and str(row.get("answer_text") or "").strip():
                seen.add(key)
        answered = len(seen)
    missing = len(planned) - answered
    summary = {
        "client_id": plan.get("client_id"),
        "brand": plan.get("brand"),
        "competitors": comps,
        "engines": plan.get("engines"),
        "question_count": plan.get("question_count"),
        "rounds": plan.get("rounds"),
        "planned_runs": plan.get("planned_runs"),
        "answered_runs": answered,
        "missing_runs": missing,
        "sampling_method": plan.get("sampling_method"),
        "user_confirmed": bool(getattr(args, "yes", False)),
        "note": "确认后方可进入采样/校验；脚本不自动抓取，plan 后输出到本文件供核对。",
    }
    attach_fixes(summary)
    write_json(outdir / "preview.json", summary)
    print("PREVIEW %s · %s" % (summary["client_id"], summary["brand"]))
    print("  竞品: %s" % (", ".join(comps) if comps else "（未填）"))
    print("  平台: %s" % ", ".join(plan.get("engines") or []))
    print("  问题数: %s × 轮次: %s = 计划 %s 条" % (summary["question_count"], summary["rounds"], summary["planned_runs"]))
    print("  已填: %d / 缺失: %d" % (answered, missing))
    print("  采样方式: %s" % summary["sampling_method"])
    print("  user_confirmed: %s（--yes 仅作标记，不代替人工核对）" % summary["user_confirmed"])
    print("  明细见 preview.json；确认无误后再运行 validate / analyze。")
    return 0


def cmd_validate(args):
    outdir = Path(args.dir)
    profile_path = Path(args.profile) if args.profile else outdir / "client_profile.json"
    if not profile_path.exists():
        print("ERROR [E-PROFILE-MISSING] 找不到客户档案 %s" % profile_path, file=sys.stderr)
        return 1
    profile = read_json(profile_path)
    p_errs, p_warns = validate_profile(profile)
    report = run_validation(profile, outdir)
    if p_errs:
        report["errors"] = [{"code": "E-PROFILE", "message": e} for e in p_errs] + report["errors"]
        report["ok"] = False
    for w in p_warns:
        report["warnings"].append({"code": "W-PROFILE", "message": w})
    attach_fixes(report)
    write_json(outdir / "validation_report.json", report)
    st = report["stats"]
    print("VALIDATE %s: %d errors, %d warnings | valid %d / planned %d (coverage %.1f%%)" % (
        "OK" if report["ok"] else "FAILED", len(report["errors"]), len(report["warnings"]),
        st.get("valid_runs", 0), st.get("planned_runs", 0), st.get("coverage", 0) * 100))
    for e in report["errors"][:20]:
        print("  ERROR [%s] %s" % (e["code"], e["message"]))
        print("        fix: %s" % e.get("fix", fix_for(e["code"])))
    for w in report["warnings"][:10]:
        print("  WARN  [%s] %s" % (w["code"], w["message"]))
    return 0 if report["ok"] else 1


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------
VALID_TONES = ("positive", "neutral", "mixed", "negative")
TONE_LABELS = {"positive": "正面", "neutral": "中性", "mixed": "褒贬混合", "negative": "负面"}
CATEGORY_LABELS = {"own": "品牌自有", "competitor": "竞品自有", "ugc": "社区/UGC", "review": "评测/目录",
                   "media": "行业媒体", "reference": "百科/参考资料", "other": "其他"}


def load_tone_labels(path, ev_ids):
    labels, warnings = {}, []
    if not path or not Path(path).exists():
        return labels, warnings
    fields, rows = read_csv(path)
    for col in ("answer_id", "tone"):
        if col not in fields:
            warnings.append("口碑标注文件缺少列 %s，已忽略" % col)
            return {}, warnings
    for i, r in enumerate(rows, start=2):
        aid = (r.get("answer_id") or "").strip()
        tone = (r.get("tone") or "").strip().lower()
        if aid not in ev_ids:
            warnings.append("tone_labels 第 %d 行：answer_id %s 不存在" % (i, aid)); continue
        if tone not in VALID_TONES:
            warnings.append("tone_labels 第 %d 行：tone 非法（%s）" % (i, tone)); continue
        labels[aid] = {"tone": tone, "rationale": (r.get("rationale") or "").strip()}
    return labels, warnings


def analyze_case(profile, outdir, site_audit=None, tone_path=None):
    outdir = Path(outdir)
    plan = read_json(outdir / "plan.json")
    _, qrows = read_csv(outdir / "questions.csv")
    _, arows = read_csv(outdir / "answers.csv")
    validation = read_json(outdir / "validation_report.json") if (outdir / "validation_report.json").exists() else None
    if validation is None or not validation.get("ok"):
        raise RuntimeError("validation_report.json 缺失或未通过：请先运行 validate 并修复全部错误")
    qmap = {r["query_id"].strip(): r for r in qrows}
    brand = profile["brand"]
    brand_name = str(brand.get("name")).strip()
    owned_domains = [norm_domain(d) for d in (brand.get("owned_domains") or []) if str(d).strip()]
    competitors = []
    comp_domains = []
    for c in profile.get("competitors") or []:
        cname = str(c.get("name") or "").strip()
        if not cname:
            continue
        cdom = [norm_domain(d) for d in (c.get("domains") or []) if str(d).strip()]
        comp_domains.extend(cdom)
        competitors.append({"key": "C%d" % (len(competitors) + 1), "name": cname,
                            "matcher": build_matcher([cname] + list(c.get("aliases") or [])), "domains": cdom})
    brand_matcher = build_matcher([brand_name] + list(brand.get("aliases") or []))
    engines_plan = [str(e).strip() for e in plan.get("engines") or []]
    warnings = []
    invalid_citation_items = 0

    ev = []
    for row in arows:
        aid = row["answer_id"].strip()
        qid = row["query_id"].strip()
        eng = row["engine"].strip()
        rnd = int(row["round"])
        qnorm = norm_text(row["answer_text"])
        b_count, b_pos = find_mentions(qnorm, brand_matcher)
        mentions = []
        if b_count:
            mentions.append((b_pos, "brand"))
        comp_pos = {}
        comp_counts = {}
        for c in competitors:
            cnt, pos = find_mentions(qnorm, c["matcher"])
            comp_counts[c["name"]] = cnt
            if cnt:
                comp_pos[c["name"]] = pos
                mentions.append((pos, c["name"]))
        mentions.sort(key=lambda x: (x[0], x[1]))
        order = [m[1] for m in mentions]
        b_mention = b_count > 0
        b_position = None
        if b_mention:
            b_position = order.index("brand") + 1
        comps_named = [name for name in order if name != "brand"]
        cap = (row.get("source_capture") or "").strip().lower()
        # 只有 captured 状态的引用 URL 才参与引用指标；none/missing 的 URL 一律忽略
        raw_cite = row.get("cited_urls") or "" if cap == "captured" else ""
        cites, bad = parse_citations(raw_cite, owned_domains, comp_domains)
        invalid_citation_items += bad
        owned_cited = any(c["category"] == "own" for c in cites)
        ev.append({
            "answer_id": aid, "query_id": qid, "stage": qmap[qid]["stage"],
            "intent_weight": float(qmap[qid]["intent_weight"]), "engine": eng, "round": rnd,
            "sampled_at": row["sampled_at"].strip(), "source_capture": cap, "answer_chars": len(row["answer_text"].strip()),
            "brand_mentioned": b_mention, "brand_mention_count": b_count, "brand_position": b_position,
            "brand_first": bool(b_mention and b_position == 1),
            "mention_context": context_snippet(row["answer_text"], b_pos) if b_mention else "",
            "competitors_mentioned": comps_named, "competitor_present": bool(comps_named),
            "owned_cited": owned_cited, "citations": cites,
            "citation_invalid_items": bad,
        })
    n = len(ev)
    if n == 0:
        raise RuntimeError("answers.csv 没有有效记录")

    tone_labels, tone_warnings = load_tone_labels(tone_path, {e["answer_id"] for e in ev})
    warnings.extend(tone_warnings)
    if invalid_citation_items:
        warnings.append("cited_urls 中有 %d 条无法解析为 URL，已在引用统计中忽略" % invalid_citation_items)

    # --- overall mention / position ---
    k_brand = sum(1 for e in ev if e["brand_mentioned"])
    k_first = sum(1 for e in ev if e["brand_first"])
    mention = rate_obj(k_brand, n)
    first = rate_obj(k_first, n)
    positions = [e["brand_position"] for e in ev if e["brand_mentioned"]]
    avg_pos = round(sum(positions) / len(positions), 2) if positions else None
    n_entities = 1 + len(competitors)

    # --- citations ---
    cap_runs = [e for e in ev if e["source_capture"] in ("captured", "none")]
    cap_cov = len(cap_runs) / n if n else 0.0
    owned_runs = sum(1 for e in cap_runs if e["owned_cited"])
    owned_rate = rate_obj(owned_runs, len(cap_runs)) if cap_runs else {"numerator": 0, "denominator": 0, "value": None, "ci95": [None, None]}
    all_cites = [c for e in cap_runs for c in e["citations"]]
    total_urls = len(all_cites)
    owned_urls = sum(1 for c in all_cites if c["category"] == "own")
    owned_share = round(owned_urls / total_urls, 4) if total_urls else None
    cat_counts = {}
    dom_counts = {}
    for c in all_cites:
        cat_counts[c["category"]] = cat_counts.get(c["category"], 0) + 1
        d = dom_counts.setdefault(c["domain"], {"domain": c["domain"], "count": 0, "category": c["category"]})
        d["count"] += 1
    by_category = [{"category": k, "label": CATEGORY_LABELS.get(k, k), "urls": v,
                    "share": round(v / total_urls, 4) if total_urls else None}
                   for k, v in sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    top_domains = sorted(dom_counts.values(), key=lambda d: (-d["count"], d["domain"]))[:12]
    for d in top_domains:
        d["share"] = round(d["count"] / total_urls, 4) if total_urls else None
        d["label"] = CATEGORY_LABELS.get(d["category"], d["category"])

    # --- share of voice ---
    entity_counts = {"brand": k_brand}
    for c in competitors:
        entity_counts[c["name"]] = sum(1 for e in ev if c["name"] in e["competitors_mentioned"])
    total_entity = sum(entity_counts.values())
    sov_brand = round(k_brand / total_entity, 4) if total_entity else None

    # --- per engine ---
    engines_with_data = [e for e in engines_plan if any(x["engine"] == e for x in ev)]
    per_engine = []
    for eng in engines_with_data:
        sub = [x for x in ev if x["engine"] == eng]
        n_e = len(sub)
        k_e = sum(1 for x in sub if x["brand_mentioned"])
        kf_e = sum(1 for x in sub if x["brand_first"])
        sub_cap = [x for x in sub if x["source_capture"] in ("captured", "none")]
        owned_e = sum(1 for x in sub_cap if x["owned_cited"])
        pos_e = [x["brand_position"] for x in sub if x["brand_mentioned"]]
        ent_e = k_e + sum(1 for x in sub for c in competitors if c["name"] in x["competitors_mentioned"])
        per_engine.append({
            "engine": eng, "runs": n_e, "mention_rate": rate_obj(k_e, n_e),
            "first_mention_rate": rate_obj(kf_e, n_e),
            "owned_citation_rate": rate_obj(owned_e, len(sub_cap)) if sub_cap else None,
            "avg_position": round(sum(pos_e) / len(pos_e), 2) if pos_e else None,
            "sov": round(k_e / ent_e, 4) if ent_e else None,
            "low_sample": n_e < CONF["low_engine_sample"],
        })

    # --- competitors ---
    comp_rows = []
    for c in competitors:
        comp_rows.append({
            "name": c["name"], "mention_runs": entity_counts.get(c["name"], 0),
            "mention_rate": rate_obj(entity_counts.get(c["name"], 0), n),
            "sov": round(entity_counts.get(c["name"], 0) / total_entity, 4) if total_entity else None,
        })

    # --- question matrix ---
    total_weight = sum(float(q["intent_weight"]) for q in qrows if q["query_id"].strip() in qmap)
    qm = []
    for q in qrows:
        qid = q["query_id"].strip()
        sub = [x for x in ev if x["query_id"] == qid]
        n_q = len(sub)
        k_q = sum(1 for x in sub if x["brand_mentioned"])
        comp_q = sum(1 for x in sub if x["competitor_present"])
        eng_hit = sorted({x["engine"] for x in sub if x["brand_mentioned"]})
        dcount = {}
        for x in sub:
            for c in x["citations"]:
                if c["category"] not in ("own", "competitor"):
                    dcount[c["domain"]] = dcount.get(c["domain"], 0) + 1
        top_d = [{"domain": d, "count": c} for d, c in sorted(dcount.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        qm.append({
            "query_id": qid, "stage": q["stage"], "stage_label": STAGE_LABELS.get(q["stage"], q["stage"]),
            "intent_weight": float(q["intent_weight"]), "query_text": q["query_text"],
            "runs": n_q, "brand_mention_runs": k_q, "mention_rate": rate_obj(k_q, n_q),
            "engines_mentioned": eng_hit, "competitor_mention_runs": comp_q,
            "lost": k_q == 0, "weak": 0 < k_q < max(1, n_q * 0.34), "top_third_party_domains": top_d,
        })
    covered_weight = sum(r["intent_weight"] for r in qm if r["brand_mention_runs"] > 0)
    weighted_cov = covered_weight / total_weight if total_weight else None

    # --- stage aggregation ---
    stages = []
    for st in sorted({r["stage"] for r in qm}, key=lambda s: list(STAGE_LABELS).index(s) if s in STAGE_LABELS else 99):
        sub = [r for r in qm if r["stage"] == st]
        runs = sum(r["runs"] for r in sub)
        hits = sum(r["brand_mention_runs"] for r in sub)
        stages.append({"stage": st, "label": STAGE_LABELS.get(st, st), "questions": len(sub), "runs": runs,
                       "mention_runs": hits, "mention_rate": rate_obj(hits, runs),
                       "covered_questions": sum(1 for r in sub if r["brand_mention_runs"] > 0)})

    # --- stability ---
    cells = {}
    for x in ev:
        cells.setdefault((x["query_id"], x["engine"]), []).append(x["brand_mentioned"])
    multi = {k: v for k, v in cells.items() if len(v) >= 2}
    unstable = sum(1 for v in multi.values() if 0 < sum(v) < len(v))
    consistency = round(1 - unstable / len(multi), 4) if multi else None

    # --- confidence ---
    coverage = validation["stats"].get("coverage", n / max(1, int(plan.get("planned_runs") or n)))
    if n < CONF["min_sample"] or coverage < CONF["min_coverage"]:
        confidence = "insufficient"
    elif n < CONF["medium_sample"] or coverage < CONF["medium_coverage"]:
        confidence = "low"
    elif n < CONF["medium_high_sample"]:
        confidence = "medium"
    else:
        confidence = "medium_high"
    p_hat = mention["value"] if mention["value"] is not None else 0.0
    mdd_pp = round(NOISE["z"] * math.sqrt(2 * max(p_hat * (1 - p_hat), NOISE["min_variance"]) / n) * 100, 1) if n else None
    engines_mentioned = [e["engine"] for e in per_engine if e["mention_rate"]["numerator"] > 0]

    # --- scores ---
    dims = []
    # D1
    s1 = mention["value"] * 100 if mention["value"] is not None else None
    dims.append({"id": "D1", "name": "品牌提及率", "weight": DIM_WEIGHT["D1"], "available": s1 is not None,
                 "score": round(s1, 1) if s1 is not None else None,
                 "evidence": "提及 %d/%d 条回答（%s）" % (k_brand, n, pct_str(mention["value"]))})
    # D2
    pos_score = None
    if avg_pos is not None:
        pos_score = 100.0 if n_entities <= 1 else max(0.0, min(100.0, (n_entities - avg_pos) / (n_entities - 1) * 100))
    elif k_brand == 0:
        pos_score = 0.0
    s2 = None if pos_score is None else 100 * (0.5 * (first["value"] or 0.0) + 0.5 * pos_score / 100.0)
    dims.append({"id": "D2", "name": "首提与位次", "weight": DIM_WEIGHT["D2"], "available": s2 is not None,
                 "score": round(s2, 1) if s2 is not None else None,
                 "evidence": "首提率 %s；被提及时平均位次 %s / 追踪 %d 个品牌" % (
                     pct_str(first["value"]), ("%.2f" % avg_pos) if avg_pos is not None else "—", n_entities)})
    # D3
    d3_avail = cap_cov >= 0.6 and total_urls > 0 and owned_rate["value"] is not None
    s3 = None
    if d3_avail:
        s3 = 100 * (0.6 * owned_rate["value"] + 0.4 * (owned_share or 0.0))
    dims.append({"id": "D3", "name": "自有信源引用", "weight": DIM_WEIGHT["D3"], "available": d3_avail,
                 "score": round(s3, 1) if s3 is not None else None,
                 "evidence": "引用数据覆盖 %s；含自有域名的回答 %s；自有 URL 占全部引用 %s（共 %d 条 URL）" % (
                     pct_str(cap_cov), pct_str(owned_rate["value"]), pct_str(owned_share), total_urls)})
    # D4
    s4 = sov_brand * 100 if sov_brand is not None else None
    dims.append({"id": "D4", "name": "竞品声量份额 SoV", "weight": DIM_WEIGHT["D4"], "available": s4 is not None,
                 "score": round(s4, 1) if s4 is not None else None,
                 "evidence": "品牌被提及 %d 次 / 追踪品牌合计 %d 次" % (k_brand, total_entity)})
    # D5
    s5 = weighted_cov * 100 if weighted_cov is not None else None
    dims.append({"id": "D5", "name": "高意图问题覆盖", "weight": DIM_WEIGHT["D5"], "available": s5 is not None,
                 "score": round(s5, 1) if s5 is not None else None,
                 "evidence": "有提及的问题 %d/%d；按意图权重加权覆盖率 %s" % (
                     sum(1 for r in qm if r["brand_mention_runs"] > 0), len(qm), pct_str(weighted_cov))})
    # D6
    s6 = (len(engines_mentioned) / len(engines_with_data) * 100) if engines_with_data else None
    dims.append({"id": "D6", "name": "跨引擎覆盖", "weight": DIM_WEIGHT["D6"], "available": s6 is not None,
                 "score": round(s6, 1) if s6 is not None else None,
                 "evidence": "有提及的平台 %d/%d（%s）" % (len(engines_mentioned), len(engines_with_data), "、".join(engines_mentioned) or "无")})
    # D7
    d7_avail = consistency is not None
    s7 = consistency * 100 if consistency is not None else None
    dims.append({"id": "D7", "name": "轮次稳定性", "weight": DIM_WEIGHT["D7"], "available": d7_avail,
                 "score": round(s7, 1) if s7 is not None else None,
                 "evidence": "多轮单元格 %d 个，其中提及状态不一致 %d 个；一致率 %s" % (len(multi), unstable, pct_str(consistency))})
    avail_dims = [d for d in dims if d["available"]]
    w_sum = sum(d["weight"] for d in avail_dims)
    if confidence != "insufficient" and w_sum > 0:
        index = round(sum(d["weight"] * d["score"] for d in avail_dims) / w_sum, 1)
    else:
        index = None
    grade = grade_for_index(index)
    score_obj = {
        "index": index, "grade": grade, "confidence": confidence, "confidence_label": CONFIDENCE_LABELS[confidence],
        "weight_renormalized": w_sum != 100 and w_sum > 0, "weights_available_sum": w_sum,
        "dimensions": dims,
        "note": "可见度指数是本技能内部的诊断指数（0-100），权重固定公开，用于同一客户跨期对比；不是任何 AI 平台的排名，也不预测流量或营收。样本不足或维度不可用时不出指数或按可用权重归一化。",
    }

    # --- tone ---
    tone_counts = {k: 0 for k in VALID_TONES}
    tone_labeled = 0
    for x in ev:
        if x["brand_mentioned"] and x["answer_id"] in tone_labels:
            tone_counts[tone_labels[x["answer_id"]]["tone"]] += 1
            tone_labeled += 1
            x["tone"] = tone_labels[x["answer_id"]]["tone"]
            x["tone_rationale"] = tone_labels[x["answer_id"]]["rationale"]
        else:
            x["tone"] = ""
            x["tone_rationale"] = ""
    tone_obj = {"available": tone_labeled > 0, "labeled_runs": tone_labeled, "counts": tone_counts}
    if tone_labeled:
        tone_obj["shares"] = {k: round(v / tone_labeled, 4) for k, v in tone_counts.items()}
    if not tone_labeled:
        warnings.append("未提供 tone_labels.csv：口碑基调未评估（不计入指数）")

    # --- site audit summary ---
    site_summary = {"available": False}
    if site_audit:
        try:
            if not isinstance(site_audit, dict) or "score" not in site_audit or "checks" not in site_audit:
                raise ValueError("结构不完整")
            checks = site_audit.get("checks") or []
            site_summary = {
                "available": True, "url": site_audit.get("url", ""), "score": site_audit.get("score"),
                "grade": site_audit.get("grade"), "pages_crawled": site_audit.get("pages_crawled"),
                "checks": [{"id": c.get("id"), "passed": bool(c.get("passed")), "earned": c.get("earned"), "points": c.get("points"), "detail": c.get("detail", "")} for c in checks],
                "failed_checks": [{"id": c.get("id"), "detail": c.get("detail", ""), "points": c.get("points")} for c in checks if not c.get("passed")],
                "blocked_bots": site_audit.get("blocked_bots") or [],
                "crawl_checks": [{"id": c.get("id"), "passed": bool(c.get("passed")), "detail": c.get("detail", "")}
                                 for c in (site_audit.get("crawl_checks") or [])],
                "crawl_score": site_audit.get("crawl_score"),
                "crawl_grade": site_audit.get("crawl_grade"),
                "crawl_passed": site_audit.get("crawl_passed"),
                "check_total": site_audit.get("check_total"),
            }
        except Exception as e:
            warnings.append("site_audit.json 无法解析（%s），已忽略站点就绪度部分" % e)

    # --- window ---
    dts = sorted(parse_dt(x["sampled_at"]) for x in ev)
    window = {"start": dts[0].strftime("%Y-%m-%d %H:%M"), "end": dts[-1].strftime("%Y-%m-%d %H:%M")}

    metrics = {
        "schema": "geo-audit-metrics/v1", "tool_version": VERSION,
        "meta": {
            "skill_version": VERSION, "rubric_version": RUBRIC_VERSION, "rubric_sha256": RUBRIC_SHA256,
            "rubric_snapshot_date": RUBRIC_SNAPSHOT, "noise_band_z": NOISE["z"],
            "confidence_thresholds": dict(CONF), "coverage_gate": dict(GATE),
            "answers_sha256": hashlib.sha256((outdir / "answers.csv").read_bytes()).hexdigest(),
        },
        "client_id": plan.get("client_id") or "demo", "brand": brand_name, "is_demo": bool(profile.get("is_demo")),
        "window": window,
        "sample": {
            "valid_runs": n, "planned_runs": int(plan.get("planned_runs") or n), "coverage": round(coverage, 4),
            "missing_runs": int(validation["stats"].get("missing_runs") or 0),
            "query_count": len(qm), "engine_count": len(engines_with_data), "rounds": int(plan.get("rounds") or 0),
            "engines": engines_with_data, "confidence": confidence, "confidence_label": CONFIDENCE_LABELS[confidence],
            "min_detectable_diff_pp_mention": mdd_pp,
        },
        "overall": {
            "mention_rate": mention, "first_mention_rate": first, "avg_position_when_mentioned": avg_pos,
            "tracked_entities": n_entities,
            "owned_citation_rate": owned_rate, "owned_citation_share": owned_share, "citation_data_coverage": round(cap_cov, 4),
            "total_cited_urls": total_urls, "owned_cited_urls": owned_urls,
            "share_of_voice": sov_brand,
            "question_coverage": {"covered_questions": sum(1 for r in qm if r["brand_mention_runs"] > 0),
                                  "total_questions": len(qm), "weighted_rate": round(weighted_cov, 4) if weighted_cov is not None else None},
            "lost_questions": sum(1 for r in qm if r["lost"]),
            "lost_questions_with_competitor": sum(1 for r in qm if r["lost"] and r["competitor_mention_runs"] > 0),
            "engine_breadth": {"engines_mentioned": len(engines_mentioned), "engines_with_data": len(engines_with_data),
                               "rate": round(len(engines_mentioned) / len(engines_with_data), 4) if engines_with_data else None},
            "stability": {"multi_round_cells": len(multi), "unstable_cells": unstable, "consistency_rate": consistency},
        },
        "scores": score_obj,
        "per_engine": per_engine,
        "per_stage": stages,
        "competitors": comp_rows,
        "citations": {"by_category": by_category, "top_domains": top_domains, "total_urls": total_urls},
        "questions": qm,
        "tone": tone_obj,
        "site_readiness": site_summary,
        "entity_counts": entity_counts,
        "warnings": warnings,
    }
    actions = build_actions(profile, metrics)
    return metrics, ev, actions


def build_actions(profile, m):
    """Deterministic action candidates from gaps; LLM later explains and tailors them."""
    ov = m["overall"]
    qm = m["questions"]
    site = m.get("site_readiness") or {}
    cands = []

    def add(code, title, evidence, targets, owner, effort, impact, detail, signal, days, ref):
        cands.append({"action_code": code, "title": title, "evidence": evidence,
                      "target_questions": ";".join(targets[:8]), "owner": owner, "effort": effort,
                      "impact_weight": float(impact), "detail": detail, "expected_signal": signal,
                      "verify_after_days": days, "ref": ref})

    lost = [q for q in qm if q["lost"]]
    lost_comp = [q for q in lost if q["competitor_mention_runs"] > 0]
    if lost:
        grp = lost_comp or lost
        add("CONTENT_GAP", "补齐失分问题的可引用答案页",
            "%d/%d 个问题在所有样本中零提及，其中 %d 个有竞品被提及（%s）" % (
                len(lost), len(qm), len(lost_comp), "、".join(q["query_id"] for q in grp[:6])),
            [q["query_id"] for q in grp], "内容/市场", "M", 3.0 * sum(q["intent_weight"] for q in grp),
            "针对每个高意图失分问题制作或升级独立答案页：首段直接回答、给出适用对象与边界、对比表、真实数据与来源；不要堆砌关键词或伪造榜单。",
            "同问题集复测时至少 1 个目标问题出现品牌提及（需超过噪声带）", 30, "optimization-playbook.md §2.1")
    dom_counter = {}
    for q in lost_comp or lost:
        for d in q["top_third_party_domains"]:
            dom_counter[d["domain"]] = dom_counter.get(d["domain"], 0) + d["count"]
    if dom_counter:
        top = sorted(dom_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        add("SOURCE_PRESENCE", "进入 AI 正在引用的第三方信源",
            "失分问题引用较多的第三方域名：%s" % "、".join("%s(%d)" % (d, c) for d, c in top),
            [q["query_id"] for q in (lost_comp or lost)], "公关/内容", "M",
            1.8 * sum(q["intent_weight"] for q in (lost_comp or lost)) + 0.8,
            "在 AI 实际引用的社区、评测目录、行业媒体中建立真实可核验的品牌信息（真实评测、案例、条目、专业回答）；禁止刷单、买榜、伪原创与批量铺稿。",
            "目标问题引用的域名中出现品牌自有页面或真实第三方条目", 45, "optimization-playbook.md §2.2")
    d3 = next(d for d in m["scores"]["dimensions"] if d["id"] == "D3")
    if d3["available"] and (ov["owned_citation_rate"]["value"] or 0) < 0.35 and (ov["mention_rate"]["value"] or 0) >= 0.2:
        add("OWNED_CITABILITY", "提升自有页面的可引用性",
            "含自有域名的回答仅 %s（引用数据覆盖 %s），自有 URL 占全部引用 %s" % (
                pct_str(ov["owned_citation_rate"]["value"]), pct_str(ov["citation_data_coverage"]), pct_str(ov["owned_citation_share"])),
            [q["query_id"] for q in qm if q["brand_mention_runs"] > 0][:8], "内容/SEO", "S",
            0.8 * sum(q["intent_weight"] for q in qm if q["brand_mention_runs"] > 0) + 0.5,
            "在被提及的高意图页面补充定义段、步骤、对比表、真实数据与更新时间；确保正文在 HTML 中可直接读取（不依赖 JS 渲染）。",
            "复测时自有域名引用率相对基线上升，且超过样本噪声带", 30, "optimization-playbook.md §2.3")
    if (ov["mention_rate"]["value"] or 0) >= 0.35 and (ov["first_mention_rate"]["value"] or 0) < 0.3:
        add("POSITIONING", "强化首提与定位句",
            "提及率 %s 但首提率仅 %s" % (pct_str(ov["mention_rate"]["value"]), pct_str(ov["first_mention_rate"]["value"])),
            [q["query_id"] for q in qm if q["brand_mention_runs"] > 0][:8], "品牌/内容", "S",
            0.35 * sum(q["intent_weight"] for q in qm if q["brand_mention_runs"] > 0),
            "统一品牌一句话定位（为谁解决什么问题、与谁不同），并放在官网首屏、关于页、第三方简介的首段；确保各渠道表述一致。",
            "复测时首提率提升", 30, "optimization-playbook.md §2.4")
    branded_q = [q for q in qm if q["stage"] == "branded"]
    weak_branded = [q for q in branded_q if q["runs"] > 0 and q["brand_mention_runs"] < q["runs"]]
    if weak_branded:
        add("ENTITY_CLARITY", "修正品牌实体与事实一致性",
            "品牌名问题中部分样本未出现或未被正确识别（%s）" % "、".join(q["query_id"] for q in weak_branded),
            [q["query_id"] for q in weak_branded], "品牌/公关", "S",
            sum(q["intent_weight"] for q in weak_branded) + 0.5,
            "核对官网关于页、百科/知识库词条、第三方简介的名称、成立时间、产品与定价是否一致；对明显过时或错误描述，通过官方页面与可引用信源更正。",
            "品牌名问题复测中提及率提升且描述与官方口径一致", 30, "optimization-playbook.md §2.5")
    by_eng = {e["engine"]: e for e in m["per_engine"]}
    zero_eng = [e for e in m["per_engine"] if e["mention_rate"]["numerator"] == 0]
    if zero_eng and (ov["mention_rate"]["value"] or 0) >= 0.15:
        add("ENGINE_GAP", "补齐零提及平台的可见度短板",
            "以下平台全部样本零提及：%s（整体提及率 %s）" % ("、".join(e["engine"] for e in zero_eng), pct_str(ov["mention_rate"]["value"])),
            [q["query_id"] for q in lost[:8]], "内容/增长", "M",
            1.2 * len(zero_eng) + 0.5,
            "对比该平台与有提及平台在相同问题上引用的信源差异，优先补齐该平台更依赖的内容形态与信源类型；不承诺收录。",
            "该平台复测提及率 > 0 且样本量足够", 45, "optimization-playbook.md §2.6")
    if site.get("available"):
        failed = {c["id"]: c for c in site.get("failed_checks", [])}
        access_ids = [cid for cid in ("ai_crawler_access", "indexability") if cid in failed]
        if access_ids:
            add("ACCESS_FIX", "修复站点可抓取/可索引阻断",
                "站点就绪度 %s 分；未通过：" % site.get("score") + "；".join("%s（%s）" % (i, failed[i]["detail"]) for i in access_ids),
                [], "技术/运维", "S", 3.0,
                "先解除 robots.txt 对检索类 AI 爬虫的屏蔽、移除关键页面的 noindex；再检查 CDN/WAF 是否误拦截。修复前，内容优化难以被检索。",
                "site_audit 对应检查通过，且复测样本中问题引用信源出现变化", 14, "optimization-playbook.md §2.7")
        struct_ids = [cid for cid in ("answer_structure", "faq_comparison_signals") if cid in failed]
        if struct_ids:
            add("ONSITE_STRUCTURE", "重构核心页面的答案结构",
                "站点就绪度未通过：" + "；".join("%s（%s）" % (i, failed[i]["detail"]) for i in struct_ids),
                [], "内容/前端", "S", 1.6,
                "核心页面采用「问题-直接答案-依据-适用边界」结构，补充 FAQ、对比表与步骤块；标题层级清晰，正文不少于 300 字。",
                "site_audit 结构检查通过；复测对应问题提及/引用改善", 30, "optimization-playbook.md §2.8")
        hygiene_ids = [cid for cid in ("title", "meta_description", "h1_single", "canonical", "jsonld_entity", "sitemap", "freshness_signals") if cid in failed]
        if hygiene_ids:
            add("ONSITE_HYGIENE", "补齐基础站点信息与实体标记",
                "站点就绪度未通过：" + "、".join(hygiene_ids),
                [], "前端/运维", "S", 1.0,
                "补齐唯一 title/description/H1、canonical、sitemap 与更新时间；JSON-LD 用于实体清晰度（不是 AI 引用的保证杠杆）；llms.txt 仅作信息性补齐。",
                "site_audit 对应项通过", 14, "optimization-playbook.md §2.9")
    if ov["stability"]["consistency_rate"] is not None and ov["stability"]["consistency_rate"] < 0.6:
        add("MEASUREMENT_STABILITY", "提高采样稳定性并谨慎解读波动",
            "多轮单元格一致率仅 %s（%d/%d 个单元格出现同一问题时有时无）" % (
                pct_str(ov["stability"]["consistency_rate"]), ov["stability"]["unstable_cells"], ov["stability"]["multi_round_cells"]),
            [], "交付顾问", "S", 0.6,
            "模型回答本身有波动：复测需保持同一问题集、平台、轮次与相近时段；结论以变化是否超过噪声带为准，不对单次回答下结论。",
            "下一周期同题集复测的一致率提升，或多轮样本量增加", 30, "methodology.md §5")
    if not cands:
        add("MONITOR_DEFEND", "维持并监测现有可见度优势",
            "本期未发现结构性问题；提及率 %s，首提率 %s" % (pct_str(ov["mention_rate"]["value"]), pct_str(ov["first_mention_rate"]["value"])),
            [], "内容/市场", "S", 0.5,
            "保持高意图页面的更新与真实信源积累，按监测周期复测同一问题集，防止竞品在新增问题上占位。",
            "下一周期指数不低于基线且不出现新的零提及问题", 30, "optimization-playbook.md §3")

    effort_factor = {"S": 1.0, "M": 0.65, "L": 0.4}
    for c in cands:
        c["priority_score"] = round(c["impact_weight"] * effort_factor.get(c["effort"], 0.6), 3)
    cands.sort(key=lambda c: (-c["priority_score"], c["action_code"]))
    cands = cands[:8]
    for i, c in enumerate(cands, 1):
        if i <= 2:
            c["priority"] = "P0"
        elif i <= 5:
            c["priority"] = "P1"
        else:
            c["priority"] = "P2"
        c["rank"] = i
    return cands


def cmd_analyze(args):
    outdir = Path(args.dir)
    profile_path = Path(args.profile) if args.profile else outdir / "client_profile.json"
    if not profile_path.exists():
        print("ERROR [E-PROFILE-MISSING] 找不到客户档案 %s" % profile_path, file=sys.stderr)
        return 1
    profile = read_json(profile_path)
    # 每次 analyze 都重新校验输入，避免 answers.csv 改动后沿用旧的 validation_report 导致覆盖率等过期
    rc = cmd_validate(argparse.Namespace(dir=str(outdir), profile=str(profile_path)))
    if rc != 0:
        return rc
    site_path = Path(args.site_audit) if getattr(args, "site_audit", None) else outdir / "site_audit.json"
    tone_path = Path(args.tone_labels) if getattr(args, "tone_labels", None) else outdir / "tone_labels.csv"
    site = read_json(site_path) if site_path.exists() else None
    try:
        metrics, ev, actions = analyze_case(profile, outdir, site_audit=site, tone_path=tone_path if tone_path.exists() else None)
    except Exception as e:
        print("ERROR: 分析失败：%s" % e, file=sys.stderr)
        return 1
    write_json(outdir / "metrics.json", metrics)
    ev_fields = ["answer_id", "query_id", "stage", "intent_weight", "engine", "round", "sampled_at", "source_capture",
                 "answer_chars", "brand_mentioned", "brand_mention_count", "brand_position", "brand_first",
                 "mention_context", "competitors_mentioned", "owned_cited", "cited_categories", "cited_domains",
                 "tone", "tone_rationale"]
    ev_rows = []
    for x in ev:
        ev_rows.append({
            "answer_id": x["answer_id"], "query_id": x["query_id"], "stage": x["stage"],
            "intent_weight": x["intent_weight"], "engine": x["engine"], "round": x["round"],
            "sampled_at": x["sampled_at"], "source_capture": x["source_capture"], "answer_chars": x["answer_chars"],
            "brand_mentioned": "yes" if x["brand_mentioned"] else "no", "brand_mention_count": x["brand_mention_count"],
            "brand_position": x["brand_position"] if x["brand_position"] is not None else "",
            "brand_first": "yes" if x["brand_first"] else "no", "mention_context": x["mention_context"],
            "competitors_mentioned": "|".join(x["competitors_mentioned"]), "owned_cited": "yes" if x["owned_cited"] else "no",
            "cited_categories": "|".join(c["category"] for c in x["citations"]),
            "cited_domains": "|".join(c["domain"] for c in x["citations"]),
            "tone": x["tone"], "tone_rationale": x["tone_rationale"],
        })
    write_csv(outdir / "evidence_answers.csv", ev_fields, ev_rows)
    qm_fields = ["query_id", "stage", "intent_weight", "query_text", "runs", "brand_mention_runs", "mention_rate",
                 "engines_mentioned", "competitor_mention_runs", "lost", "weak", "top_third_party_domains"]
    qm_rows = []
    for q in metrics["questions"]:
        qm_rows.append({
            "query_id": q["query_id"], "stage": q["stage"], "intent_weight": q["intent_weight"], "query_text": q["query_text"],
            "runs": q["runs"], "brand_mention_runs": q["brand_mention_runs"],
            "mention_rate": "%.4f" % (q["mention_rate"]["value"] or 0.0),
            "engines_mentioned": "|".join(q["engines_mentioned"]), "competitor_mention_runs": q["competitor_mention_runs"],
            "lost": "yes" if q["lost"] else "no", "weak": "yes" if q["weak"] else "no",
            "top_third_party_domains": "|".join("%s(%d)" % (d["domain"], d["count"]) for d in q["top_third_party_domains"]),
        })
    write_csv(outdir / "question_matrix.csv", qm_fields, qm_rows)
    a_fields = ["rank", "priority", "action_code", "title", "evidence", "target_questions", "owner", "effort",
                "priority_score", "detail", "expected_signal", "verify_after_days", "ref"]
    write_csv(outdir / "action_plan.csv", a_fields, actions)
    _, arows = read_csv(outdir / "answers.csv")
    chain = evidence_chain.build_chain(outdir, profile, arows, {
        "skill_version": VERSION, "rubric_version": RUBRIC_VERSION, "rubric_sha256": RUBRIC_SHA256,
        "rubric_snapshot_date": RUBRIC_SNAPSHOT,
    })
    evidence_chain.write_chain(outdir, chain)
    for stale in ("verify_result.json",):
        if (outdir / stale).exists():
            os.remove(outdir / stale)
    sc = metrics["scores"]
    print("ANALYZE OK: runs=%d index=%s grade=%s confidence=%s mention=%s actions=%d rubric=%s chain=%s" % (
        metrics["sample"]["valid_runs"], sc["index"], sc["grade"], sc["confidence"], pct_str(metrics["overall"]["mention_rate"]["value"]),
        len(actions), RUBRIC_VERSION, chain["chain_digest"][:12]))
    print("Wrote: metrics.json | evidence_answers.csv | question_matrix.csv | action_plan.csv | evidence_chain.json")
    for w in metrics.get("warnings", []):
        print("WARN: " + w)
    return 0


def cmd_verify(args):
    outdir = Path(args.dir)
    try:
        result = evidence_chain.verify(outdir)
    except evidence_chain.ChainError as e:
        print("ERROR [%s] %s" % (e.code, e.message), file=sys.stderr)
        return 1
    result["skill_version"] = VERSION
    evidence_chain.write_verify(outdir, result)
    c = result["counts"]
    if result["ok"]:
        print("VERIFY OK: entries=%d artifacts=%d chain=%s…" % (c["entries"], len(result["artifact_results"]), (result["digest"]["computed"] or "")[:12]))
    else:
        print("VERIFY FAIL [%s]: %s" % (result["reason_code"], result["summary_zh"]))
        for er in result["entry_results"]:
            if er["status"] != "ok":
                print("  - %s: %s（%s）" % (er["answer_id"], er["status"], er["message_zh"]))
        for ar in result["artifact_results"]:
            if ar["status"] != "ok":
                print("  - artifact %s: %s（%s）" % (ar["ref"], ar["status"], ar["message_zh"]))
    print("Wrote:", outdir / "verify_result.json")
    return 0 if result["ok"] else 2


def cmd_pack(args):
    try:
        res = deliver_pack.run_pack(args.dir, args.output, getattr(args, "zip_name", None))
    except deliver_pack.PackError as e:
        print("ERROR [%s] %s" % (e.code, e.message), file=sys.stderr)
        return 1 if e.code == "E-PACK-INPUT" else 3
    print("PACK OK: %s | zip %s | %d files" % (res["output_dir"], res["zip"], len(res["files"])))
    return 0


# --------------------------------------------------------------------------
# Deliverable QA gate (17 checks)
# --------------------------------------------------------------------------
ACTION_CODE_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")


def _grounding_tokens(m):
    """Numeric tokens (percent-style, 1 decimal) derivable from metrics.json."""
    vals = set()

    def walk(o):
        if isinstance(o, bool):
            return
        if isinstance(o, (int, float)):
            vals.add(float(o))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(m)
    toks = {"95.0"}
    for v in vals:
        if 0.0 <= v <= 1.0:
            toks.add("%.1f" % (v * 100))
        if 0.0 <= v <= 100.0:
            toks.add("%.1f" % v)
        toks.add("%.1f" % abs(v))
    return toks


def _advisor_number_issues(text, m):
    allowed = _grounding_tokens(m)
    issues = []
    for mt in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:%|％|个百分点|pp\b)", text or ""):
        if ("%.1f" % float(mt.group(1))) not in allowed:
            issues.append(mt.group(0).strip())
    for mt in re.finditer(r"指数[^\d\n]{0,6}(\d+(?:\.\d+)?)", text or ""):
        if ("%.1f" % float(mt.group(1))) not in allowed:
            issues.append("指数 " + mt.group(1))
    return issues


def check_deliverables(outdir):
    outdir = Path(outdir)
    checks = []

    def add(cid, ok, detail):
        checks.append({"id": cid, "passed": bool(ok), "detail": detail})

    required = ["client_profile.json", "metrics.json", "validation_report.json", "action_plan.csv",
                "evidence_answers.csv", "question_matrix.csv", "report.html", "report.md",
                "report.print.html", "evidence_chain.json", "verify_result.json"]
    missing = [f for f in required if not (outdir / f).exists()]
    add("FILES_PRESENT", not missing, "缺少文件：%s" % (", ".join(missing) or "无"))
    if missing:
        return {"ok": False, "checks": checks}

    md = read_text(outdir / "report.md")
    html_txt = read_text(outdir / "report.html")
    m = read_json(outdir / "metrics.json")
    actions_fields, actions = read_csv(outdir / "action_plan.csv")
    _, ev = read_csv(outdir / "evidence_answers.csv")

    add("REPORT_SIZE", len(md) >= 1800 and len(html_txt) >= 4000, "report.md=%d 字符，report.html=%d 字符" % (len(md), len(html_txt)))
    print_txt = read_text(outdir / "report.print.html")
    _print_ok = "@page" in print_txt and "size:A4" in print_txt and "break-inside" in print_txt
    add("PRINT_LAYOUT", _print_ok,
        "A4 打印版含 @page/size:A4/break-inside=%s" % _print_ok)
    add("PRINT_SECTIONS", all(t in print_txt for t in ("平台端差异", "逐问题竞品对位")),
        "打印版含新增章节=%s" % all(t in print_txt for t in ("平台端差异", "逐问题竞品对位")))
    add("RADAR_CHART", '<svg class="radar"' in html_txt and "七维可见度画像" in html_txt and '<svg class="radar"' in print_txt,
        "HTML 与打印版含七维雷达图")
    missing_terms = [t for t in REQUIRED_REPORT_PHRASES if t not in md or t not in html_txt]
    add("REQUIRED_DISCLAIMER_TERMS", not missing_terms, "缺少必备表述：%s" % (", ".join(missing_terms) or "无"))

    hits = []
    for txt_name, txt in (("report.md", md), ("report.html", html_txt)):
        for p in BANNED_REPORT_PHRASES:
            if p in txt:
                hits.append("%s:%s" % (txt_name, p))
    add("NO_ABSOLUTE_PROMISES", not hits, "命中禁用绝对化/承诺用语：%s" % (", ".join(hits) or "无"))

    add("EVIDENCE_ROWS", len(ev) == m["sample"]["valid_runs"],
        "evidence_answers.csv 行数 %d，有效样本 %d" % (len(ev), m["sample"]["valid_runs"]))
    valid_pr = all(a.get("priority") in ("P0", "P1", "P2") for a in actions)
    add("ACTION_PLAN", len(actions) >= 1 and valid_pr, "行动数 %d，优先级合法=%s" % (len(actions), valid_pr))
    for a in actions:
        if a.get("action_code") and a["action_code"] not in md:
            add("ACTION_IN_REPORT", False, "动作 %s 未出现在报告" % a["action_code"]); break
    else:
        add("ACTION_IN_REPORT", True, "全部 %d 个动作均出现在报告中" % len(actions))

    problems = []
    mr = m["overall"]["mention_rate"]
    if mr["denominator"] and abs(mr["value"] - mr["numerator"] / mr["denominator"]) > 1e-3:
        problems.append("提及率算术不一致")
    if m["sample"]["planned_runs"] and abs(m["sample"]["coverage"] - m["sample"]["valid_runs"] / m["sample"]["planned_runs"]) > 1e-3:
        problems.append("覆盖率算术不一致")
    sc = m["scores"]
    if sc["index"] is not None:
        avail = [d for d in sc["dimensions"] if d["available"]]
        wsum = sum(d["weight"] for d in avail)
        if wsum:
            recomputed = round(sum(d["weight"] * d["score"] for d in avail) / wsum, 1)
            if abs(recomputed - sc["index"]) > 0.11:
                problems.append("指数重算不一致（%s vs %s）" % (recomputed, sc["index"]))
        if not (0 <= sc["index"] <= 100):
            problems.append("指数越界")
        if ("%.1f" % sc["index"]) not in md or ("%.1f" % sc["index"]) not in html_txt:
            problems.append("报告未包含指数数值")
    add("METRICS_CONSISTENT", not problems, "；".join(problems) or "指标算术与报告一致性校验通过")

    if m.get("is_demo"):
        add("DEMO_LABELED", ("演示合成数据" in md) and ("演示合成数据" in html_txt), "演示数据已在报告中显著标注")
    else:
        add("NOT_MISLABELED_AS_REAL", ("演示合成数据（非真实采样）" not in md), "非演示数据未误标为演示")

    # --- input freshness: answers.csv 在 analyze 之后是否被改动 ---
    fp = []
    meta_chk = m.get("meta") or {}
    recorded_sha = meta_chk.get("answers_sha256")
    if recorded_sha:
        current_sha = hashlib.sha256((outdir / "answers.csv").read_bytes()).hexdigest()
        if current_sha != recorded_sha:
            fp.append("answers.csv 已在本期 analyze 之后改动，现有 metrics/报告/证据链均为旧结果，请重新运行 run")
    add("INPUT_FRESH", not fp, "；".join(fp) or "answers.csv 与本期 analyze 封存的输入一致")

    # --- evidence chain verified ---
    cp = []
    chain = read_json(outdir / "evidence_chain.json")
    vr = read_json(outdir / "verify_result.json")
    dg = vr.get("digest") or {}
    if vr.get("ok") is not True:
        cp.append("verify_result.ok=false（%s）" % (vr.get("reason_code") or "未说明原因"))
    if dg.get("ok") is not True:
        cp.append("verify_result.digest.ok=false")
    if dg.get("expected") != chain.get("chain_digest"):
        cp.append("verify_result 摘要与当前证据链不一致（复核后证据链被改动，请重新 verify）")
    if chain.get("chain_digest") != evidence_chain.compute_chain_digest(chain):
        cp.append("证据链摘要复算不一致")
    n_entries = len(chain.get("entries") or [])
    if n_entries != m["sample"]["valid_runs"]:
        cp.append("证据链条目数 %d ≠ 有效样本 %d" % (n_entries, m["sample"]["valid_runs"]))
    short = str(chain.get("chain_digest") or "")[:12]
    if short and (short not in md or short not in html_txt):
        cp.append("报告未载明证据链指纹 %s…" % short)
    add("EVIDENCE_CHAIN_VERIFIED", not cp,
        "；".join(cp) or "证据链 %s… 复核通过：%d 条回答记录、%d 个附件与报告一致" % (short, n_entries, len(chain.get("artifacts") or [])))

    # --- scoring rubric freshness ---
    rp = []
    meta = m.get("meta") or {}
    if meta.get("rubric_version") != RUBRIC_VERSION:
        rp.append("metrics.meta.rubric_version=%s ≠ 当前 %s（请重新 analyze）" % (meta.get("rubric_version"), RUBRIC_VERSION))
    if meta.get("rubric_sha256") != RUBRIC_SHA256:
        rp.append("metrics.meta.rubric_sha256 与当前 data/rubric.json 不一致（评分口径已变化，请重新 analyze 与 report）")
    if RUBRIC_VERSION not in md or RUBRIC_VERSION not in html_txt:
        rp.append("报告未载明评分口径版本 %s" % RUBRIC_VERSION)
    add("RUBRIC_FRESH", not rp, "；".join(rp) or "评分口径 %s（指纹 %s）与 metrics、报告一致" % (RUBRIC_VERSION, RUBRIC_SHORT))

    # --- advisor notes: grounding + binding (LLM may explain, never re-judge) ---
    adv_path = outdir / "advisor_notes.md"
    adv = read_text(adv_path).strip() if adv_path.exists() else ""
    if adv:
        hits = [p for p in BANNED_REPORT_PHRASES if p in adv]
        nums = _advisor_number_issues(adv, m)
        gp = []
        if hits:
            gp.append("命中禁用承诺/绝对化用语：%s" % "、".join(hits))
        if nums:
            gp.append("数字未在 metrics.json 中找到出处：%s" % "、".join(nums[:6]))
        add("ADVISOR_GROUNDED", not gp, "；".join(gp) or "顾问解读未含承诺用语，引用的百分比/指数均可在 metrics.json 中复算")

        codes = set(ACTION_CODE_RE.findall(adv))
        plan_codes = {a["action_code"] for a in actions if a.get("action_code")}
        valid = sorted(codes & plan_codes)
        unknown = sorted(codes - plan_codes)
        bp = []
        if not valid:
            bp.append("未引用任何本期行动编号（action_plan.csv 的 action_code）")
        if unknown:
            bp.append("引用了不在本期行动清单的编号：%s" % "、".join(unknown))
        add("ADVISOR_BINDING", not bp, "；".join(bp) or "顾问解读绑定了 %d 个本期行动编号：%s" % (len(valid), "、".join(valid)))
    else:
        add("ADVISOR_GROUNDED", True, "未提供 advisor_notes.md（可选）；提供后须通过承诺用语与数字出处校验")
        add("ADVISOR_BINDING", True, "未提供 advisor_notes.md（可选）；提供后须绑定本期行动编号")
    return {"ok": all(c["passed"] for c in checks), "checks": checks, "tool_version": VERSION, "rubric_version": RUBRIC_VERSION}


def cmd_check(args):
    outdir = Path(args.dir)
    result = check_deliverables(outdir)
    write_json(outdir / "qa_result.json", result)
    print("QA %s: %d/%d checks passed" % ("PASS" if result["ok"] else "FAIL", sum(1 for c in result["checks"] if c["passed"]), len(result["checks"])))
    for c in result["checks"]:
        print("  [%s] %s - %s" % ("PASS" if c["passed"] else "FAIL", c["id"], c["detail"]))
    return 0 if result["ok"] else 2


# --------------------------------------------------------------------------
# Deterministic synthetic demo dataset
# --------------------------------------------------------------------------
def _ds(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12], 16)


DEMO_BRAND = "青岚记账"
DEMO_CATEGORY = "小微企业记账报税软件"
DEMO_AUDIENCE = "10人以下小微企业"
DEMO_ENGINES = ["豆包", "DeepSeek", "通义千问", "腾讯元宝", "Kimi"]
DEMO_COMPS = [
    {"name": "橙果记账", "aliases": ["橙果"], "domains": ["chengguo.example"]},
    {"name": "云账通", "aliases": ["云账"], "domains": ["yunzhang.example"]},
    {"name": "小账本", "aliases": ["小账本Pro"], "domains": ["xiaozhangben.example"]},
]


def demo_profile():
    return {
        "client_id": "qinglan-demo",
        "is_demo": True,
        "brand": {
            "name": DEMO_BRAND, "aliases": ["青岚", "QingLan"],
            "owned_domains": ["qinglan.example", "www.qinglan.example"],
            "category": DEMO_CATEGORY, "target_audience": DEMO_AUDIENCE,
            "description": "面向小微企业的云端记账与报税辅助工具（演示用虚构品牌）",
            "language": "zh-CN",
        },
        "competitors": DEMO_COMPS,
        "engines": DEMO_ENGINES,
        "plan": {"question_count": 10, "rounds": 3},
        "sampling": {"method": "manual_public_ui", "region": "中国大陆"},
    }


def _demo_answer(qid, qtext, stage, eng, rnd, comp_names, comp_urls):
    seed = _ds("ans", qid, eng, rnd)
    base = {"豆包": 0.58, "DeepSeek": 0.42, "通义千问": 0.46, "腾讯元宝": 0.36, "Kimi": 0.30}.get(eng, 0.4)
    adj = {"branded": 0.38, "comparison": 0.06, "alternatives": -0.06, "category_recommendation": 0.0,
           "use_case": -0.04, "pricing": 0.04, "trust": -0.06, "implementation": -0.08,
           "after_sales": -0.08, "scenario": -0.04}.get(stage, 0.0)
    forced_lost = qid in ("Q04", "Q08")
    brand_m = False if forced_lost else (((seed % 1000) / 1000.0) < min(0.92, max(0.12, base + adj)))
    comps = []
    for i, c in enumerate(comp_names):
        s2 = _ds("comp", qid, eng, rnd, i)
        on = ((s2 % 1000) / 1000.0) < (0.74 if not brand_m else 0.52)
        if not brand_m and i == 0 and (seed % 10) < 9:
            on = True
        if on:
            comps.append(c)
    if not brand_m and not comps:
        comps.append(comp_names[0])
    first_p = 100 if stage == "branded" else 42
    brand_first = brand_m and ((seed // 7) % 100) < first_p
    names = []
    if brand_first:
        names.append(DEMO_BRAND)
    names.extend(comps)
    if brand_m and not brand_first:
        pos = (seed // 11) % (len(names) + 1)
        names.insert(pos, DEMO_BRAND)
    parts = ["[演示合成回答] 针对这一问题，以下是基于公开资料的一般性梳理。"]
    parts.append("常被提及的选项包括：%s。" % "、".join(names))
    if brand_m:
        parts.append("%s主要提供%s，适合%s；选型时通常会与同类产品放在一起比较。" % (DEMO_BRAND, DEMO_CATEGORY, DEMO_AUDIENCE))
    for c in comps:
        parts.append("%s在公开讨论中各有侧重，建议结合报价、实施与售后条款核实。" % c)
    if brand_m:
        parts.append("建议%s先用真实业务数据试用，并核对收费方式与数据导出能力。" % DEMO_AUDIENCE)
    else:
        parts.append("综合来看，可先比较上述服务商的适用规模、定价与实施周期，再决定是否试用。")
    answer_text = "".join(parts)

    # citations
    tp = ["https://www.zhihu.com/question/100001", "https://www.zhihu.com/question/100002",
          "https://36kr.com/p/100003", "https://www.xiaohongshu.com/explore/100004",
          "https://sspai.com/post/100005", "https://www.g2.com/products/qinglan/reviews",
          "https://www.sohu.com/a/100006", "https://www.baijiahao.baidu.com/s?id=100007"]
    own_urls = ["https://www.qinglan.example/pricing", "https://www.qinglan.example/compare",
                "https://www.qinglan.example/guide/small-business"]
    if seed % 17 == 0:
        cap, cites = "none", []
    else:
        cap = "captured"
        n_c = 1 + (seed % 3)
        cites = []
        if brand_m and ((seed // 3) % 10) < 6:
            cites.append(own_urls[(seed // 5) % len(own_urls)])
        if comps and ((seed // 13) % 10) < 5:
            cites.append(comp_urls.get(comps[0], "https://www.zhihu.com/question/100010"))
        guard = 0
        while len(cites) < n_c and guard < 8:
            u = tp[(seed // (guard + 2) + len(cites) * 3 + guard) % len(tp)]
            if u not in cites:
                cites.append(u)
            guard += 1
        if not cites:
            cites.append(tp[seed % len(tp)])
    return brand_m, answer_text, cites, cap


def write_demo_inputs(outdir):
    import contextlib
    import io
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    profile = demo_profile()
    write_json(outdir / "client_profile.json", profile)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = cmd_plan(argparse.Namespace(dir=str(outdir), profile=None, questions=None))
    if rc != 0:
        raise RuntimeError("demo plan failed")
    _, qrows = read_csv(outdir / "questions.csv")
    comp_names = [c["name"] for c in DEMO_COMPS]
    comp_urls = {"橙果记账": "https://www.chengguo.example/pricing",
                 "云账通": "https://www.yunzhang.example/compare",
                 "小账本": "https://www.xiaozhangben.example/features"}
    base_dt = datetime(2026, 12, 10, 9, 30, tzinfo=TZ_CN)
    arows, trows = [], []
    aid = 0
    for qi, q in enumerate(qrows):
        for ei, eng in enumerate(DEMO_ENGINES):
            for rnd in range(1, 4):
                aid += 1
                brand_m, text, cites, cap = _demo_answer(q["query_id"], q["query_text"], q["stage"], eng, rnd, comp_names, comp_urls)
                dt = base_dt + timedelta(minutes=qi * 9 + ei * 37 + (rnd - 1) * 13)
                arows.append({
                    "answer_id": "A%04d" % aid, "query_id": q["query_id"], "engine": eng, "round": rnd,
                    "sampled_at": dt.isoformat(timespec="minutes"), "answer_text": text,
                    "cited_urls": "|".join(cites), "source_capture": cap,
                    "screenshot_note": "演示数据无截图", "operator_note": "脚本合成演示样本",
                })
                if brand_m:
                    tr = _ds("tone", q["query_id"], eng, rnd) % 100
                    if tr < 8:
                        tone, why = "negative", "回答将品牌置于对比劣势或提示风险，需人工复核上下文。"
                    elif tr < 22:
                        tone, why = "mixed", "回答同时给出优点与适用限制。"
                    elif tr < 58:
                        tone, why = "positive", "回答对品牌定位与适用场景持正面描述。"
                    else:
                        tone, why = "neutral", "回答以客观罗列选项为主，无明显倾向。"
                    trows.append({"answer_id": "A%04d" % aid, "tone": tone, "rationale": why})
    fields = ["answer_id", "query_id", "engine", "round", "sampled_at", "answer_text", "cited_urls",
              "source_capture", "screenshot_note", "operator_note"]
    write_csv(outdir / "answers.csv", fields, arows)
    write_csv(outdir / "tone_labels.csv", ["answer_id", "tone", "rationale"], trows)


def build_demo_advisor_notes(m, actions=None):
    sc, ov = m["scores"], m["overall"]
    lost = [q for q in m["questions"] if q["lost"]]
    top_dom = m["citations"]["top_domains"][:2]
    p0s = [a for a in (actions or []) if a.get("priority") == "P0"]
    if p0s:
        p0_line = "、".join("%s（%s）" % (a["title"], a["action_code"]) for a in p0s[:2])
        action_line = "- 先处理 P0 的 %s：围绕失分问题补齐可引用答案页，并在 AI 实际引用的第三方信源中建立真实信息。" % p0_line
    else:
        action_line = "- 本期无 P0 项；按行动清单从 P1 开始推进，并约定同一问题集复测。"
    lines = [
        "## 总体判断",
        "",
        "本期为演示合成数据的格式样例。按内部诊断指数，%s 当前为 %.1f 分（%s 级，%s），主要短板集中在高意图问题的覆盖与自有信源引用。" % (
            m["brand"], sc["index"], sc["grade"], sc["confidence_label"]) if sc["index"] is not None else "本期样本不足，仅作描述性说明。",
        "",
        "## 关键发现",
        "",
        "- 提及率为 %s（95%% CI %s–%s，n=%d），首提率 %s，说明品牌在部分回答中出现，但并非稳定的首选提及对象。" % (
            pct_str(ov["mention_rate"]["value"]), pct_str(ov["mention_rate"]["ci95"][0]), pct_str(ov["mention_rate"]["ci95"][1]),
            ov["mention_rate"]["denominator"], pct_str(ov["first_mention_rate"]["value"])),
        "- 共有 %d 个问题零提及，其中 %d 个问题已有竞品被提及：%s。" % (
            ov["lost_questions"], ov["lost_questions_with_competitor"], "、".join(q["query_id"] for q in lost) or "无"),
        "- 引用来源方面，自有域名引用率为 %s；出现较多的第三方域名为 %s。" % (
            pct_str(ov["owned_citation_rate"]["value"]),
            "、".join("%s（%d 次）" % (d["domain"], d["count"]) for d in top_dom) or "未捕获"),
        "",
        "## 优先动作",
        "",
        action_line,
        "- 复测须使用同一问题集、同一平台与相同轮次；变化需超过报告给出的噪声带才可视为有效，不承诺排名、收录或推荐结果。",
        "",
        "> 说明：以上数字全部来自 metrics.json，行动编号来自 action_plan.csv；示例话术仅用于演示顾问解读的写法，真实交付时应结合客户业务与原始回答证据改写。",
    ]
    return "\n".join(lines) + "\n"


def cmd_demo(args):
    outdir = Path(args.dir)
    if outdir.exists() and any(outdir.iterdir()):
        print("ERROR: --dir 需为不存在的目录或空目录，避免覆盖已有文件：%s" % outdir, file=sys.stderr)
        return 1
    write_demo_inputs(outdir)
    if cmd_validate(argparse.Namespace(dir=str(outdir), profile=None)) != 0:
        return 1
    if cmd_analyze(argparse.Namespace(dir=str(outdir), profile=None, site_audit=None, tone_labels=None)) != 0:
        return 1
    m = read_json(outdir / "metrics.json")
    _, acts = read_csv(outdir / "action_plan.csv")
    write_text(outdir / "advisor_notes.md", build_demo_advisor_notes(m, acts))
    if cmd_verify(argparse.Namespace(dir=str(outdir))) != 0:
        return 2
    if cmd_report(argparse.Namespace(dir=str(outdir), profile=None, advisor_notes=None)) != 0:
        return 1
    return cmd_check(argparse.Namespace(dir=str(outdir)))


def cmd_run(args):
    outdir = Path(args.dir)
    if cmd_validate(argparse.Namespace(dir=str(outdir), profile=args.profile)) != 0:
        return 1
    if cmd_analyze(argparse.Namespace(dir=str(outdir), profile=args.profile,
                                      site_audit=getattr(args, "site_audit", None),
                                      tone_labels=getattr(args, "tone_labels", None))) != 0:
        return 1
    if cmd_verify(argparse.Namespace(dir=str(outdir))) != 0:
        return 2
    if cmd_report(argparse.Namespace(dir=str(outdir), profile=args.profile,
                                     advisor_notes=getattr(args, "advisor_notes", None))) != 0:
        return 1
    return cmd_check(argparse.Namespace(dir=str(outdir)))


# --------------------------------------------------------------------------
# Self-test
# --------------------------------------------------------------------------
def cmd_selftest(args=None):
    import contextlib
    import io
    errors = []

    def expect(cond, msg):
        if not cond:
            errors.append(msg)

    # 1. matching boundaries
    c1, _ = find_mentions(norm_text("pineapple"), build_matcher(["Apple"]))
    c2, _ = find_mentions(norm_text("换用 apple 记账，青岚也不错"), build_matcher(["Apple", "青岚", "青岚记账"]))
    expect(c1 == 0, "ASCII alias should not match inside pineapple")
    expect(c2 == 2, "expected 2 alias mentions (apple + 青岚), got %d" % c2)
    # 2. wilson sanity
    lo, hi = wilson_ci(50, 100)
    expect(0.40 < lo < 0.50 < hi < 0.60, "wilson CI out of expected range: %s %s" % (lo, hi))
    # 3. domain classification
    expect(classify_domain("www.qinglan.example", ["qinglan.example"], []) == "own", "owned domain not classified as own")
    expect(classify_domain("zhihu.com", [], []) == "ugc", "zhihu should be ugc")
    # 4. rubric invariants
    expect(sum(DIM_WEIGHT.values()) == 100 and len(DIM_WEIGHT) == 7, "rubric weights must sum to 100 across 7 dimensions")
    expect(len(RUBRIC_SHA256) == 64 and len(RUBRIC_VERSION) > 0, "rubric fingerprint/version missing")
    expect(grade_for_index(85) == "A" and grade_for_index(84.9) == "B" and grade_for_index(39.9) == "E", "grade bands inconsistent with rubric")
    # 5. evidence chain unit: seal, verify, tamper answer, tamper artifact
    with tempfile.TemporaryDirectory() as td:
        ed = Path(td) / "chain"
        (ed / "artifacts").mkdir(parents=True)
        rows = [
            {"answer_id": "A0001", "query_id": "Q01", "engine": "豆包", "round": "1", "sampled_at": "2026-12-10T09:30+08:00",
             "answer_text": "第一段回答\r\n包含换行。", "cited_urls": "https://www.zhihu.com/question/1", "source_capture": "captured",
             "screenshot_note": "shot1.txt", "operator_note": ""},
            {"answer_id": "A0002", "query_id": "Q01", "engine": "豆包", "round": "2", "sampled_at": "2026-12-10T09:40+08:00",
             "answer_text": "第二段回答，未提及品牌。", "cited_urls": "", "source_capture": "none",
             "screenshot_note": "", "operator_note": "n"},
        ]
        write_csv(ed / "answers.csv", ["answer_id", "query_id", "engine", "round", "sampled_at", "answer_text",
                                       "cited_urls", "source_capture", "screenshot_note", "operator_note"], rows)
        write_text(ed / "artifacts" / "shot1.txt", "screenshot placeholder")
        chain = evidence_chain.build_chain(ed, {"client_id": "ut", "brand": {"name": "测试品牌"}}, rows, {
            "skill_version": VERSION, "rubric_version": RUBRIC_VERSION, "rubric_sha256": RUBRIC_SHA256})
        evidence_chain.write_chain(ed, chain)
        expect(len(chain["chain_digest"]) == 64, "chain digest not sha256 hex")
        expect(chain["entries"][0]["artifact_ref"] == "artifacts/shot1.txt", "artifact should bind by screenshot_note filename")
        expect(chain["entries"][1]["artifact_ref"] is None, "unbound entry should have no artifact_ref")
        expect(evidence_chain.compute_chain_digest(chain) == chain["chain_digest"], "chain digest not stable")
        vr = evidence_chain.verify(ed)
        expect(vr["ok"] is True and vr["counts"]["ok"] == 2, "clean chain should verify ok: %s" % vr.get("summary_zh"))
        # answer text tamper (including line-ending normalization: CRLF == LF must NOT fail)
        rows_lf = [dict(r) for r in rows]
        rows_lf[0]["answer_text"] = rows_lf[0]["answer_text"].replace("\r\n", "\n")
        write_csv(ed / "answers.csv", list(rows[0].keys()), rows_lf)
        expect(evidence_chain.verify(ed)["ok"] is True, "line-ending normalization should not break the seal")
        rows_lf[0]["answer_text"] = rows_lf[0]["answer_text"].replace("包含换行", "包含改动")
        write_csv(ed / "answers.csv", list(rows[0].keys()), rows_lf)
        vr_t = evidence_chain.verify(ed)
        expect(vr_t["ok"] is False and vr_t["reason_code"] == "E-CHAIN-MISMATCH" and vr_t["counts"]["hash_mismatch"] == 1,
               "answer tamper must fail verify with hash_mismatch=1: %s" % vr_t.get("counts"))
        write_csv(ed / "answers.csv", list(rows[0].keys()), rows)
        write_text(ed / "artifacts" / "shot1.txt", "tampered screenshot")
        vr_a = evidence_chain.verify(ed)
        expect(vr_a["ok"] is False and vr_a["counts"]["artifact_mismatch"] >= 1, "artifact tamper must fail verify")
        # digest tamper
        write_text(ed / "artifacts" / "shot1.txt", "screenshot placeholder")
        bad_chain = read_json(ed / "evidence_chain.json")
        bad_chain["chain_digest"] = "0" * 64
        write_json(ed / "evidence_chain.json", bad_chain)
        vr_d = evidence_chain.verify(ed)
        expect(vr_d["ok"] is False and vr_d["reason_code"] == "E-CHAIN-DIGEST", "digest tamper must fail with E-CHAIN-DIGEST")
        # structure tamper
        bad_chain["chain_digest"] = "not-a-digest"
        write_json(ed / "evidence_chain.json", bad_chain)
        vr_s = evidence_chain.verify(ed)
        expect(vr_s["ok"] is False and vr_s["reason_code"] == "E-CHAIN-STRUCTURE", "structure tamper must fail with E-CHAIN-STRUCTURE")
    # 6. end-to-end demo in temp dir
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "demo"
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cmd_demo(argparse.Namespace(dir=str(d)))
        expect(rc == 0, "demo pipeline returned %s" % rc)
        for f in ("plan.json", "questions.csv", "validation_report.json", "metrics.json", "evidence_answers.csv",
                  "question_matrix.csv", "action_plan.csv", "evidence_chain.json", "verify_result.json",
                  "advisor_notes.md", "report.html", "report.md", "qa_result.json"):
            expect((d / f).exists(), "missing demo output %s" % f)
        if (d / "metrics.json").exists():
            m = read_json(d / "metrics.json")
            expect(m["sample"]["valid_runs"] == 150, "demo valid runs != 150")
            expect(m["sample"]["coverage"] == 1.0, "demo coverage != 1.0")
            expect(m["scores"]["index"] is not None and 0 <= m["scores"]["index"] <= 100, "demo index out of range")
            expect(m["overall"]["lost_questions"] >= 1, "demo should contain at least one lost question")
            expect(m["is_demo"] is True, "demo profile flag lost")
            expect(m["meta"]["rubric_version"] == RUBRIC_VERSION and m["meta"]["rubric_sha256"] == RUBRIC_SHA256, "metrics meta rubric mismatch")
            vr = read_json(d / "verify_result.json")
            expect(vr["ok"] is True and vr["counts"]["entries"] == 150, "demo verify not ok")
            expect(_advisor_number_issues(read_text(d / "advisor_notes.md"), m) == [], "demo advisor notes should be grounded in metrics")
            html1 = (d / "report.html").read_bytes()
            md1 = (d / "report.md").read_bytes()
            json1 = (d / "metrics.json").read_bytes()
            chain1 = (d / "evidence_chain.json").read_bytes()
            with contextlib.redirect_stdout(io.StringIO()):
                rc2 = cmd_report(argparse.Namespace(dir=str(d), profile=None, advisor_notes=None))
            expect(rc2 == 0 and (d / "report.html").read_bytes() == html1, "report.html is not byte-idempotent")
            expect((d / "report.md").read_bytes() == md1, "report.md is not byte-idempotent")
            expect((d / "evidence_chain.json").read_bytes() == chain1, "evidence_chain.json is not byte-idempotent")
            expect((d / "metrics.json").read_bytes() == json1, "metrics.json not byte-idempotent")
            qa = read_json(d / "qa_result.json")
            expect(qa.get("ok") is True and len(qa.get("checks") or []) >= 16, "demo qa_result not ok/>=16 checks")
            expect(RUBRIC_SHORT in read_text(d / "report.md") and RUBRIC_SHORT in read_text(d / "report.html"), "rubric fingerprint missing in report")
            expect(read_json(d / "evidence_chain.json")["chain_digest"][:12] in read_text(d / "report.md"), "chain fingerprint missing in report.md")
            expect(len(_advisor_number_issues("本期提及率提升到 88.8%，保证排名。", m)) > 0, "advisor numeric grounder must flag fabricated numbers")
            expect("保证排名" in BANNED_REPORT_PHRASES, "banned phrase list must include 保证排名")
        # 7. negative: duplicate answer row rejected
        d2 = Path(td) / "demo_bad"
        if d.exists():
            shutil.copytree(d, d2)
            lines = (d2 / "answers.csv").read_text(encoding="utf-8").splitlines()
            (d2 / "answers.csv").write_text("\n".join(lines + [lines[1]]) + "\n", encoding="utf-8")
            report = run_validation(read_json(d2 / "client_profile.json"), d2)
            expect(report["ok"] is False, "duplicate row should fail validation")
            expect(any(e["code"] in ("E-DUP-ID", "E-DUP-CELL") for e in report["errors"]), "duplicate row missing expected error code")
        # 8. negative: banned promise phrase caught by QA gate
        d3 = Path(td) / "demo_banned"
        if d.exists():
            shutil.copytree(d, d3)
            txt = (d3 / "report.md").read_text(encoding="utf-8").replace("不承诺", "保证排名", 1)
            (d3 / "report.md").write_text(txt, encoding="utf-8")
            expect(check_deliverables(d3)["ok"] is False, "banned promise phrase should fail QA gate")
        # 9. delivery pack determinism
        if d.exists():
            res1 = deliver_pack.run_pack(d, Path(td) / "交付1")
            res2 = deliver_pack.run_pack(d, Path(td) / "交付2")
            z1 = Path(res1["zip"]).read_bytes()
            z2 = Path(res2["zip"]).read_bytes()
            expect(z1 == z2 and len(z1) > 1000, "delivery pack zip is not deterministic")
            expect((Path(td) / "交付1" / "manifest-sha256.txt").read_bytes() == (Path(td) / "交付2" / "manifest-sha256.txt").read_bytes(),
                   "manifest-sha256.txt is not deterministic")
            # 10. v1.2.0 report extensions (print html + two new sections)
            if d.exists():
                rep_html = (d / "report.html").read_text(encoding="utf-8")
                rep_print = (d / "report.print.html").read_text(encoding="utf-8")
                rep_md = (d / "report.md").read_text(encoding="utf-8")
                expect("@page" in rep_print and "size:A4" in rep_print, "print html missing A4 @page rule")
                expect("@page" not in rep_html, "screen html should not contain print-only @page rule")
                expect("平台端差异" in rep_html and "逐问题竞品对位" in rep_html, "html report missing v1.2.0 sections")
                expect("平台端差异" in rep_md and "逐问题竞品对位" in rep_md, "md report missing v1.2.0 sections")
            # 11. v1.4.0 depth: content rules / baseline / compare
            sample = "绿野露营灯适合户外露营场景。相比竞品，我们的续航为 12 小时，数据来源：公开测试报告。\n\n- 轻量设计\n- 防水等级 IPX7"
            cr = content_rules(sample, read_json(d / "client_profile.json"))
            expect(cr["rule_count"] == 52 and cr == content_rules(sample, read_json(d / "client_profile.json")),
                   "content_rules not deterministic or rule_count != 52")
            expect(isinstance(cr["summary"]["score"], (int, float)), "content score not numeric")
            expect(cmd_baseline(argparse.Namespace(dir=str(d), out=None)) == 0 and (d / "baseline.json").exists(),
                   "baseline command failed")
            expect(cmd_compare(argparse.Namespace(dir=str(d), out=None)) == 0 and (d / "competitor_matrix.csv").exists(),
                   "compare command failed")
    # v1.5.0: 跨平台路径与文件名安全（macOS/Linux 大小写敏感、POSIX 路径、UTF-8 zip）
    expect(SKILL_DIR.is_dir() and (SKILL_DIR / "data" / "rubric.json").is_file(),
           "resolve().parent resource lookup broken")
    expect((SKILL_DIR / "tests" / "fixtures.json").is_file(),
           "fixtures path must stay flat (tests/fixtures.json) for depth limit")
    expect(FIXTURES_PATH == SKILL_DIR / "tests" / "fixtures.json",
           "FIXTURES_PATH must derive from resolved skill dir")
    for const in (deliver_pack.F_REPORT, deliver_pack.F_REPORT_PRINT, deliver_pack.F_METRICS,
                  deliver_pack.F_CHAIN, deliver_pack.F_VERIFY, deliver_pack.F_QA,
                  deliver_pack.OUT_ONEPAGER, deliver_pack.OUT_REPORT, deliver_pack.OUT_REPORT_PRINT,
                  deliver_pack.OUT_ACTIONS, deliver_pack.OUT_CHAIN, deliver_pack.OUT_CONFIRM,
                  deliver_pack.OUT_MANIFEST):
        expect("\\" not in const and "/" not in const, "filename constant contains path separator: %s" % const)
        expect(const == const.strip(), "filename constant has stray whitespace: %s" % const)
    # 大小写敏感：包 zip 内文件名必须是 UTF-8 flag，解压到 macOS/Linux 不乱码
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "cs"
        d.mkdir(parents=True)
        for f in (deliver_pack.F_REPORT, deliver_pack.F_REPORT_MD, deliver_pack.F_REPORT_PRINT,
                  deliver_pack.F_METRICS, deliver_pack.F_ACTIONS, deliver_pack.F_CHAIN,
                  deliver_pack.F_VERIFY, deliver_pack.F_QA):
            (d / f).write_text("{}", encoding="utf-8")
        # pack 只需存在性即可验证 zip flag，不跑完整门禁
        zp = Path(td) / "交付.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
            info = zipfile.ZipInfo(filename=deliver_pack.OUT_REPORT_PRINT, date_time=(2020, 1, 1, 0, 0, 0))
            info.flag_bits |= 0x800
            zf.writestr(info, "x".encode("utf-8"))
        with zipfile.ZipFile(zp) as zf:
            expect(zf.read(deliver_pack.OUT_REPORT_PRINT) == b"x", "zip UTF-8 filename readback failed")
    # 11. v1.6.0 workbench: 模板/核心脚本存在、指纹跨语言一致、生成 HTML 无占位符残留
    tpl_path = SKILL_DIR / "templates" / "sampling_workbench.template.html"
    core_path = SKILL_DIR / "assets" / "workbench_core.js"
    expect(tpl_path.is_file() and core_path.is_file(), "v1.6.0 workbench template/core missing")
    if tpl_path.is_file() and core_path.is_file():
        core_js = core_path.read_text(encoding="utf-8")
        expect("function fnv1a64" in core_js and "geo-workbench-state/v1" in core_js, "workbench core missing fnv/state schema")
        expect("0xcbf29ce484222325n" in core_js, "workbench core fnv offset must be BigInt literal")
        # 跨语言指纹：JS 与 Python 对同一 canonical 必须一致（用已知向量）
        vec = '{"brand":"测试品牌","engines":["豆包","DeepSeek"],"query_ids":["Q01"]}'
        expect(fnv1a64(vec) == _JS_FNV_VECTOR, "cross-language fnv1a64 mismatch (JS vs Python)")
        # 生成 HTML 后不得有占位符残留
        probe = tempfile.mkdtemp(prefix="wb-selftest-")
        try:
            pp = Path(probe)
            prof = demo_profile()
            write_json(pp / "client_profile.json", prof)
            rc = cmd_plan(argparse.Namespace(dir=str(pp), profile=None, questions=None))
            expect(rc == 0, "cmd_plan for workbench selftest failed")
            wh = (pp / "sampling_workbench.html").read_text(encoding="utf-8")
            expect(not any(x in wh for x in ("{{CORE_JS}}", "{{TASK_SNAPSHOT}}", "{{BRAND}}", "{{CLIENT_ID}}", "{{BATCH}}", "{{PLANNED}}", "{{SNAP_FP}}")),
                   "workbench HTML has unreplaced placeholders")
            expect("window.WorkbenchCore" in wh and 'id="taskSnapshot"' in wh, "workbench HTML missing core/snapshot")
        finally:
            shutil.rmtree(probe, ignore_errors=True)
    # G-T03: every high-frequency E-* error must carry a non-empty fix hint
    _fix_codes = ["E-TIME", "E-COVERAGE", "E-DUP-ID", "E-DUP-CELL", "E-UNKNOWN-Q",
                  "E-UNKNOWN-ENGINE", "E-ROUND", "E-EMPTY-ANSWER", "E-CAPTURE",
                  "E-PROFILE-PLACEHOLDER", "E-CHAIN-MISMATCH", "E-PACK-INPUT"]
    for _fc in _fix_codes:
        expect(bool(fix_for(_fc)), "fix hint empty for %s" % _fc)
    expect("+08:00" in fix_for("E-TIME"), "E-TIME fix missing timezone example")
    expect(all(ERROR_FIXES[k] for k in ERROR_FIXES), "ERROR_FIXES has empty value")
    _probe_report = {"errors": [{"code": "E-TIME", "message": "x"}], "warnings": [{"code": "W-COVERAGE", "message": "y"}]}
    attach_fixes(_probe_report)
    expect(bool(_probe_report["errors"][0].get("fix")), "attach_fixes did not add error fix")
    expect(bool(_probe_report["warnings"][0].get("fix")), "attach_fixes did not add warning fix")
    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print("geo_audit selftest: PASS (matching, CI, domain classes, rubric, evidence chain seal/verify/tamper, 150-run demo pipeline, idempotence, negative validation, QA gate, pack determinism, v1.2.0 report extensions, v1.3.0 radar/QA gates, v1.4.0 content/baseline/compare, v1.5.0 cross-platform paths, v1.6.0 workbench template/fnv cross-language, v1.8.0 error fix hints)")
    return 0


# --------------------------------------------------------------------------
# Fixtures regression (tests/fixtures.json)
# --------------------------------------------------------------------------
FIXTURES_PATH = SKILL_DIR / "tests" / "fixtures.json"


def _deep_merge(base, patch):
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _json_path(obj, path):
    cur = obj
    for part in str(path).split("."):
        m = re.match(r"^([^\[]*)(?:\[(\d+)\])?$", part)
        if not m:
            raise KeyError(path)
        key, idx = m.group(1), m.group(2)
        if key:
            if not isinstance(cur, dict) or key not in cur:
                raise KeyError(path)
            cur = cur[key]
        if idx is not None:
            cur = cur[int(idx)]
    return cur


def _call_pipeline(name, d):
    ns = argparse.Namespace(dir=str(d), profile=None, site_audit=None, tone_labels=None, advisor_notes=None, questions=None)
    fn = {"plan": cmd_plan, "validate": cmd_validate, "analyze": cmd_analyze, "verify": cmd_verify,
          "report": cmd_report, "check": cmd_check, "run": cmd_run,
          "export-workbench": cmd_export_workbench}[name]
    if name == "export-workbench":
        ns = argparse.Namespace(**dict(vars(ns),
            state=str(d / "workbench_state.json"), out=str(d / "answers.csv"),
            report=str(d / "import_report.json"), profile=None))
    return fn(ns)


def _fixture_op(op, d, step_no):
    """Execute one op. Returns (rc_or_None, output_text, error_or_None)."""
    import contextlib
    import io
    kind = op.get("op")
    try:
        if kind == "demo_inputs":
            write_demo_inputs(d)
            return None, "", None
        if kind == "workbench_state":
            st = build_workbench_state(d, int(op.get("confirm", 8)), op.get("mutate"))
            write_json(d / "workbench_state.json", st)
            return None, "", None
        if kind == "profile_patch":
            p = d / "client_profile.json"
            prof = read_json(p)
            _deep_merge(prof, op.get("patch") or {})
            write_json(p, prof)
            return None, "", None
        if kind == "truncate_answers":
            fields, rows = read_csv(d / "answers.csv")
            keep = int(op.get("keep", 0))
            write_csv(d / "answers.csv", fields, rows[:keep])
            return None, "", None
        if kind == "subsample_answers":
            fields, rows = read_csv(d / "answers.csv")
            mod, lt = int(op.get("keep_mod", 5)), int(op.get("keep_lt", 3))
            kept = [r for i, r in enumerate(rows) if (i % mod) < lt]
            write_csv(d / "answers.csv", fields, kept)
            return None, "", None
        if kind == "duplicate_answer_row":
            fields, rows = read_csv(d / "answers.csv")
            idx = int(op.get("index", 1)) - 1
            rows.append(dict(rows[idx]))
            write_csv(d / "answers.csv", fields, rows)
            return None, "", None
        if kind == "answers_replace":
            p = d / "answers.csv"
            txt = p.read_text(encoding="utf-8")
            old, new = op["old"], op["new"]
            txt = txt.replace(old, new, int(op["count"])) if "count" in op else txt.replace(old, new)
            p.write_text(txt, encoding="utf-8", newline="")
            return None, "", None
        if kind == "write":
            p = d / op["path"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(op["content"], encoding="utf-8", newline="\n")
            return None, "", None
        if kind == "delete":
            p = d / op["path"]
            if p.exists():
                p.unlink()
            return None, "", None
        if kind == "text_replace":
            p = d / op["file"]
            txt = p.read_text(encoding="utf-8")
            p.write_text(txt.replace(op["old"], op["new"]), encoding="utf-8", newline="")
            return None, "", None
        if kind == "json_patch":
            p = d / op["file"]
            obj = read_json(p)
            cur = obj
            keys = op["path"]
            for k in keys[:-1]:
                cur = cur[k]
            cur[keys[-1]] = op["value"]
            write_json(p, obj)
            return None, "", None
        if kind == "advisor_demo":
            m = read_json(d / "metrics.json")
            _, acts = read_csv(d / "action_plan.csv")
            write_text(d / "advisor_notes.md", build_demo_advisor_notes(m, acts))
            return None, "", None
        if kind == "cmd":
            name = op["cmd"]
            rc = _call_pipeline(name, d)
            return rc, "", None
        if kind == "copy":
            import shutil
            shutil.copyfile(d / op["src"], d / op["dst"])
            return None, "", None
        if kind == "content":
            ns = argparse.Namespace(
                dir=None if op.get("no_input") else str(d),
                text=str(d / op["text"]) if op.get("text") else None,
                csv=str(d / op["csv"]) if op.get("csv") else None,
                profile=None, limit=int(op.get("limit", 20)),
                out=str(d / op["out"]) if op.get("out") else None)
            rc = cmd_content(ns)
            return rc, "", None
        if kind == "baseline":
            ns = argparse.Namespace(dir=str(d), out=str(d / op["out"]) if op.get("out") else None)
            rc = cmd_baseline(ns)
            return rc, "", None
        if kind == "compare":
            ns = argparse.Namespace(dir=str(d), out=str(d / op["out"]) if op.get("out") else None)
            rc = cmd_compare(ns)
            return rc, "", None
        if kind == "trend":
            ns = argparse.Namespace(before=str(d / op["before"]), after=str(d / op["after"]), dir=str(d / op["dir"]))
            rc = cmd_trend(ns)
            return rc, "", None
        if kind == "pack":
            twice = bool(op.get("twice"))
            res = deliver_pack.run_pack(d, d / "交付")
            if twice:
                z1 = Path(res["zip"]).read_bytes()
                m1 = (d / "交付" / "manifest-sha256.txt").read_bytes()
                res = deliver_pack.run_pack(d, d / "交付")
                z2 = Path(res["zip"]).read_bytes()
                if z1 != z2 or m1 != (d / "交付" / "manifest-sha256.txt").read_bytes():
                    return 1, "交付包二次导出不一致（zip/manifest 非确定性）", None
            return 0, "", None
        return None, "", "未知 op：%s" % kind
    except deliver_pack.PackError as e:
        return (1 if e.code == "E-PACK-INPUT" else 3), "ERROR [%s] %s" % (e.code, e.message), None
    except Exception as e:  # pragma: no cover
        return None, "", "op 异常：%s: %s" % (type(e).__name__, e)


def _fixture_assert(a, d):
    f = a.get("file")
    p = d / f
    op = a.get("op")
    if op == "exists":
        return (p.exists() == a.get("value", True)), "exists=%s" % p.exists()
    if not p.exists():
        return False, "文件不存在：%s" % f
    if op == "check_passed":
        qa = read_json(p)
        for c in qa.get("checks") or []:
            if c.get("id") == a.get("value"):
                return (c.get("passed") is True) == (a.get("expect", True)), "%s.passed=%s" % (c.get("id"), c.get("passed"))
        return False, "找不到检查项 %s" % a.get("value")
    if f.endswith(".json") and a.get("path"):
        try:
            val = _json_path(read_json(p), a["path"])
        except Exception as e:
            return False, "取不到 %s（%s）" % (a.get("path"), e)
        if op == "eq":
            return val == a.get("value"), "%s=%r" % (a.get("path"), val)
        if op == "ne":
            return val != a.get("value"), "%s=%r" % (a.get("path"), val)
        if op == "truthy":
            return bool(val) is True, "%s=%r" % (a.get("path"), val)
        if op == "falsy":
            return not bool(val), "%s=%r" % (a.get("path"), val)
        if op == "contains":
            return str(a.get("value")) in (val if isinstance(val, str) else str(val)), "%s=%r" % (a.get("path"), val)
        if op == "not_contains":
            return str(a.get("value")) not in (val if isinstance(val, str) else str(val)), "%s=%r" % (a.get("path"), val)
        if op == "gte":
            return isinstance(val, (int, float)) and val >= a.get("value"), "%s=%r" % (a.get("path"), val)
        return False, "未知断言 op %s" % op
    if op == "same_as":
        other = d / str(a.get("value"))
        if not other.exists():
            return False, "对比文件不存在 %s" % other
        return p.read_bytes() == other.read_bytes(), "%s 与 %s 字节不一致" % (f, other)
    txt = p.read_text(encoding="utf-8")
    if op == "contains":
        return str(a.get("value")) in txt, "未在 %s 中找到 %r" % (f, a.get("value"))
    if op == "not_contains":
        return str(a.get("value")) not in txt, "在 %s 中意外出现 %r" % (f, a.get("value"))
    if op == "eq":
        return txt == a.get("value"), "%s 文本不等于期望" % f
    return False, "未知断言 op %s" % op


def run_fixtures(args=None):
    import contextlib
    import io
    if not FIXTURES_PATH.exists():
        print("ERROR [E-FIXTURES-MISSING] 找不到 %s" % FIXTURES_PATH, file=sys.stderr)
        return 2
    spec = read_json(FIXTURES_PATH)
    cases = spec.get("cases") or []
    failed, passed = [], 0
    for case in cases:
        cid = case.get("id") or "?"
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / cid
            d.mkdir(parents=True)
            detail, ok = "", True
            for i, op in enumerate(case.get("ops") or [], 1):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    rc, note, err = _fixture_op(op, d, i)
                out = buf.getvalue() + (note or "")
                if err:
                    ok, detail = False, "op#%d %s: %s" % (i, op.get("op"), err)
                    break
                if rc is not None:
                    want = int(op.get("expect_exit", 0))
                    if rc != want:
                        ok, detail = False, "op#%d %s 退出码 %d ≠ 期望 %d；输出：%s" % (i, op.get("cmd") or op.get("op"), rc, want, out.strip().replace("\n", " | ")[:400])
                        break
                    if op.get("idempotent"):
                        files = op.get("files") or ["report.html", "report.md"]
                        before = {f: (d / f).read_bytes() for f in files if (d / f).exists()}
                        buf2 = io.StringIO()
                        with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(buf2):
                            rc2 = _repeat_last_cmd(op, d)
                        after = {f: (d / f).read_bytes() for f in files if (d / f).exists()}
                        if rc2 != want:
                            ok, detail = False, "op#%d 第二次 %s 退出码 %d ≠ %d" % (i, op.get("cmd"), rc2, want)
                            break
                        if before != after:
                            diff = [f for f in before if before.get(f) != after.get(f)]
                            ok, detail = False, "op#%d %s 非幂等：%s 重跑后字节变化" % (i, op.get("cmd"), ",".join(diff))
                            break
                    if op.get("expect_error") and op["expect_error"] not in out:
                        ok, detail = False, "op#%d %s 输出未包含 %r；实际：%s" % (i, op.get("cmd") or op.get("op"), op["expect_error"], out.strip().replace("\n", " | ")[:400])
                        break
            if ok:
                for a in case.get("asserts") or []:
                    aok, adetail = _fixture_assert(a, d)
                    if not aok:
                        ok, detail = False, "断言失败：%s" % adetail
                        break
            if ok:
                passed += 1
                print("  [PASS] %s - %s" % (cid, case.get("desc", "")))
            else:
                failed.append(cid)
                print("  [FAIL] %s - %s\n          %s" % (cid, case.get("desc", ""), detail))
    print("FIXTURES %s: %d/%d passed（good %d 过；bad 逐条命中期望错误码）" % (
        "PASS" if not failed else "FAIL", passed, len(cases), sum(1 for c in cases if c.get("kind") == "good")))
    if failed:
        print("失败用例：" + ", ".join(failed))
        return 2
    return 0


def _repeat_last_cmd(op, d):
    """Re-run the command described by an idempotent op (report only, by design)."""
    return _call_pipeline(op["cmd"], d)




def cmd_qa(args):
    """一键全量回归：内部串行执行 selftest / fixtures / demo / check，汇总结果。

    不 spawn 子进程、不联网、不写客户数据；demo 产物落临时目录，退出后清理。
    """
    import tempfile
    import contextlib
    import io
    results = []

    def run_step(name, fn):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                rc = fn()
            tail = [l for l in buf.getvalue().splitlines() if l.strip()][-1:] or [""]
            results.append({"step": name, "rc": rc, "ok": rc == 0, "detail": tail[0][:200]})
            print("  [%s] %s - %s" % ("PASS" if rc == 0 else "FAIL", name, tail[0][:140]))
        except Exception as e:
            results.append({"step": name, "rc": 3, "ok": False, "detail": "%s: %s" % (type(e).__name__, e)})
            print("  [FAIL] %s - %s: %s" % (name, type(e).__name__, e))

    print("QA SUITE v%s" % VERSION)
    run_step("selftest", lambda: cmd_selftest())
    run_step("fixtures", lambda: run_fixtures())
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "qa-demo"
        run_step("demo", lambda: cmd_demo(argparse.Namespace(dir=str(d))))
        if (d / "qa_result.json").exists():
            r = read_json(d / "qa_result.json")
            ok = bool(r.get("ok")) and len(r.get("checks") or []) >= 16
            results.append({"step": "demo_qa_gate", "rc": 0 if ok else 2, "ok": ok,
                            "detail": "%d/%d checks" % (sum(1 for c in r.get("checks") or [] if c.get("passed")), len(r.get("checks") or []))})
            print("  [%s] demo_qa_gate - %s" % ("PASS" if ok else "FAIL", results[-1]["detail"]))
    bad = [x for x in results if not x["ok"]]
    print("QA SUITE %s: %d/%d steps passed" % ("PASS" if not bad else "FAIL", len(results) - len(bad), len(results)))
    return 0 if not bad else 2


def _has_path(obj, path):
    try:
        _json_path(obj, path)
        return True
    except Exception:
        return False


def trend_signature(m):
    """从 metrics.json 抽取可比性签名：同问题集、同平台、同轮次、同口径才可对比。"""
    questions = m.get("questions") or []
    qids = [str(q.get("query_id")) for q in questions if isinstance(q, dict) and q.get("query_id")]
    # 题集正文指纹：仅比较 query_id 不足以发现"同编号换题目/改权重"的跨批次误比较
    qset_payload = "|".join(
        "%s\x1f%s\x1f%s\x1f%s" % (
            q.get("query_id", ""), q.get("query_text", ""), q.get("stage", ""), q.get("intent_weight", ""))
        for q in questions if isinstance(q, dict)
    )
    qset_sha = hashlib.sha256(qset_payload.encode("utf-8")).hexdigest()
    smp = m.get("sample") or {}
    meta = m.get("meta") or {}
    return {
        "query_ids": sorted(qids),
        "question_set_sha256": qset_sha,
        "engines": sorted(str(e) for e in (smp.get("engines") or [])),
        "rounds": smp.get("rounds"),
        "rubric_version": meta.get("rubric_version"),
        "rubric_sha256": meta.get("rubric_sha256"),
    }


def mdd_pp_from_rates(r0, r1, z):
    """两期比率差的最小可检出变化（百分点）。

    用两期各自的样本量与比例估计合并标准误，而非套用单一提及率噪声带：
    MDD = z * 100 * sqrt(p0(1-p0)/n0 + p1(1-p1)/n1)。
    样本量或比例缺失时返回 None（该指标不做变化判定）。
    """
    def parts(obj):
        if not isinstance(obj, dict):
            return None
        p, n = obj.get("value"), obj.get("denominator")
        if not isinstance(p, (int, float)) or not isinstance(n, (int, float)) or n <= 0 or p < 0 or p > 1:
            return None
        return float(p), float(n)
    a, b = parts(r0), parts(r1)
    if a is None or b is None:
        return None
    var = a[0] * (1 - a[0]) / a[1] + b[0] * (1 - b[0]) / b[1]
    return round(z * 100 * math.sqrt(max(var, 0.0)), 2)


def cmd_trend(args):
    """多期趋势对比：读两期 metrics.json，输出可复算的指标变化。

    只读输入目录，写出 trend.json / trend.md 到 --dir 指定目录。
    同问题集 / 平台 / 轮次 / 口径为硬前置；变化按各指标自身噪声带判定，
    无样本量的指标只陈述数值变化，不自动贴「改善 / 恶化」标签。
    """
    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    a = read_json(Path(args.before))
    b = read_json(Path(args.after))
    if a.get("client_id") != b.get("client_id"):
        print("ERROR [E-TREND-CLIENT] 两期 client_id 不一致：%s vs %s" % (a.get("client_id"), b.get("client_id")), file=sys.stderr)
        return 1
    def brand_name(x):
        br = x.get("brand")
        return br.get("name") if isinstance(br, dict) else (br if isinstance(br, str) else None)

    if brand_name(a) != brand_name(b):
        print("ERROR [E-TREND-BRAND] 两期品牌不一致：%s vs %s" % (brand_name(a), brand_name(b)), file=sys.stderr)
        return 1

    sig_a, sig_b = trend_signature(a), trend_signature(b)
    for key, code in (("query_ids", "E-TREND-QUERIES"), ("question_set_sha256", "E-TREND-QUESTION-SET"),
                      ("engines", "E-TREND-ENGINES"),
                      ("rounds", "E-TREND-ROUNDS"), ("rubric_version", "E-TREND-RUBRIC"),
                      ("rubric_sha256", "E-TREND-RUBRIC")):
        if sig_a[key] != sig_b[key]:
            print("ERROR [%s] 两期%s不一致：%s vs %s" % (code, key, sig_a[key], sig_b[key]), file=sys.stderr)
            return 1

    z = float(NOISE.get("z") or 1.96)

    def rate(x):
        try:
            return float(x)
        except Exception:
            return None

    def delta(v0, v1):
        if v0 is None or v1 is None:
            return None
        return round((v1 - v0) * 100, 2)

    def verdict(pp, band):
        if pp is None or band is None:
            return "no_data"
        if abs(pp) <= band:
            return "within_noise"
        return "up" if pp > 0 else "down"

    # 有样本量的比率指标：各自算噪声带；无样本量的指标：只陈述数值变化。
    core = [
        ("品牌提及率", "overall.mention_rate", "rate"),
        ("首提率", "overall.first_mention_rate", "rate"),
        ("自有信源引用率", "overall.owned_citation_rate", "rate"),
        ("竞品声量份额 SoV", "overall.share_of_voice", "scalar"),
        ("高意图问题覆盖", "overall.question_coverage.weighted_rate", "scalar"),
        ("跨引擎覆盖", "overall.engine_breadth.rate", "scalar"),
        ("可见度指数", "scores.index", "scalar"),
    ]
    changes = []
    for name, path, kind in core:
        obj0 = _json_path(a, path) if _has_path(a, path) else None
        obj1 = _json_path(b, path) if _has_path(b, path) else None
        if kind == "rate":
            v0 = (obj0 or {}).get("value") if isinstance(obj0, dict) else obj0
            v1 = (obj1 or {}).get("value") if isinstance(obj1, dict) else obj1
            v0, v1 = rate(v0), rate(v1)
            pp = delta(v0, v1)
            band = mdd_pp_from_rates(obj0, obj1, z)
            changes.append({"metric": name, "kind": "rate", "before": v0, "after": v1,
                            "delta_pp": pp, "delta_raw": None, "noise_band_pp": band,
                            "verdict": verdict(pp, band)})
        else:
            v0, v1 = rate(obj0), rate(obj1)
            pp = delta(v0, v1) if v0 is not None and v1 is not None else None
            raw = round(v1 - v0, 2) if v0 is not None and v1 is not None else None
            changes.append({"metric": name, "kind": "scalar", "before": v0, "after": v1,
                            "delta_pp": pp, "delta_raw": raw, "noise_band_pp": None,
                            "verdict": "scalar_change" if raw is not None else "no_data"})

    dims = []
    d0 = {d["id"]: d for d in ((a.get("scores") or {}).get("dimensions") or [])}
    d1 = {d["id"]: d for d in ((b.get("scores") or {}).get("dimensions") or [])}
    for did in sorted(set(d0) | set(d1)):
        s0, s1 = (d0.get(did) or {}).get("score"), (d1.get(did) or {}).get("score")
        dv = round(s1 - s0, 2) if isinstance(s0, (int, float)) and isinstance(s1, (int, float)) else None
        dims.append({"id": did, "name": (d1.get(did) or d0.get(did) or {}).get("name", did),
                     "before": s0, "after": s1, "delta": dv,
                     "verdict": "scalar_change" if dv is not None else "no_data"})

    q0 = {q["query_id"]: q for q in (a.get("questions") or [])}
    q1 = {q["query_id"]: q for q in (b.get("questions") or [])}
    flipped = []
    for qid in sorted(set(q0) & set(q1)):
        r0 = q0[qid].get("mention_rate")
        r1 = q1[qid].get("mention_rate")
        pp = delta(rate((r0 or {}).get("value") if isinstance(r0, dict) else r0),
                   rate((r1 or {}).get("value") if isinstance(r1, dict) else r1))
        band = mdd_pp_from_rates(r0, r1, z)
        v = verdict(pp, band)
        if v in ("up", "down"):
            flipped.append({"query_id": qid, "before": r0, "after": r1,
                            "delta_pp": pp, "noise_band_pp": band, "verdict": v})

    result = {
        "schema": "geo-trend/2", "tool_version": VERSION,
        "client_id": a.get("client_id"), "brand": brand_name(b),
        "windows": {"before": (a.get("window") or {}), "after": (b.get("window") or {})},
        "signature": sig_b,
        "core_changes": changes, "dimension_changes": dims, "question_flips": flipped,
        "interpretation": (
            "仅同问题集、同平台、同轮次、同评分口径的两期可对比（已硬校验）。"
            "有样本量的比率指标按各自两期样本量计算噪声带（MDD = z×√(p₀(1−p₀)/n₀ + p₁(1−p₁)/n₁)×100），"
            "变化超过自身噪声带才标注方向；无样本量的比率（SoV 等）与指数、维度分只陈述数值变化，不做显著性判定。"
            "本工具为便利抽样，区间与噪声带是独立近似，不可外推到全部用户或时段；"
            "单期对比不构成「连续两次同向」的有效性结论，需三期数据人工确认。"
        ),
    }
    write_json(out / "trend.json", result)

    L = ["# 多期趋势对比（%s）" % result["brand"], "",
         "对比窗口：%s → %s" % (result["windows"]["before"].get("start", "?"), result["windows"]["after"].get("end", "?")),
         "可比性：问题集 %d 题、平台 %d 个、轮次 %s、口径 %s（已硬校验一致）。" % (
             len(sig_b["query_ids"]), len(sig_b["engines"]), sig_b["rounds"], sig_b["rubric_version"]), "",
         "## 核心指标", "", "| 指标 | 上期 | 本期 | 变化 | 自身噪声带 | 判定 |", "|---|---:|---:|---:|---:|---|"]
    label = {"up": "上升（超噪声带）", "down": "下降（超噪声带）", "within_noise": "噪声内",
             "no_data": "无数据", "scalar_change": "数值变化（不判显著）"}
    for c in changes:
        is_rate = c["kind"] == "rate"
        def fmt(v):
            if v is None:
                return "—"
            return ("%.1f%%" % (v * 100)) if is_rate and isinstance(v, (int, float)) else str(v)
        v0, v1 = fmt(c["before"]), fmt(c["after"])
        dv = ("%+.1f pp" % c["delta_pp"]) if is_rate and c["delta_pp"] is not None else (
            ("%+.1f" % c["delta_raw"]) if c["delta_raw"] is not None else "—")
        band_txt = ("%.1f pp" % c["noise_band_pp"]) if c["noise_band_pp"] is not None else "—"
        L.append("| %s | %s | %s | %s | %s | %s |" % (
            c["metric"], v0, v1, dv, band_txt, label.get(c["verdict"], c["verdict"])))
    L += ["", "## 七维变化", "", "| 维度 | 上期 | 本期 | 变化 | 判定 |", "|---|---:|---:|---:|---|"]
    for d in dims:
        L.append("| %s %s | %s | %s | %s | %s |" % (
            d["id"], d["name"], d["before"] if d["before"] is not None else "—",
            d["after"] if d["after"] is not None else "—",
            ("%+.1f" % d["delta"]) if d["delta"] is not None else "—",
            label.get(d["verdict"], d["verdict"])))
    L += ["", "## 超过自身噪声带的问题", ""]
    if flipped:
        L.append("| query_id | 上期 | 本期 | 变化 | 自身噪声带 | 判定 |")
        L.append("|---|---:|---:|---:|---:|---|")
        for q in flipped:
            b0 = (q["before"] or {}).get("value") if isinstance(q["before"], dict) else q["before"]
            b1 = (q["after"] or {}).get("value") if isinstance(q["after"], dict) else q["after"]
            L.append("| %s | %.1f%% | %.1f%% | %+.1f pp | %.1f pp | %s |" % (
                q["query_id"], (b0 or 0) * 100, (b1 or 0) * 100, q["delta_pp"],
                q["noise_band_pp"] or 0, label.get(q["verdict"], q["verdict"])))
    else:
        L.append("无问题出现超过自身噪声带的变化。")
    L += ["", "## 边界", "", result["interpretation"], "",
          "趋势对比只描述同一问题集下的可复算指标变化，不承诺排名、收录或推荐结果。"]
    write_text(out / "trend.md", "\n".join(L) + "\n")
    print("TREND OK: %s | %s | comparable=yes | up=%d down=%d noisy=%d | %s" % (
        out / "trend.json", out / "trend.md",
        sum(1 for c in changes if c["verdict"] == "up"),
        sum(1 for c in changes if c["verdict"] == "down"),
        sum(1 for c in changes if c["verdict"] == "within_noise"),
        "；".join("%s=%s" % (c["metric"], label.get(c["verdict"])) for c in changes[:3])))
    return 0


def snip(s, n=80):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s[:n] + ("…" if len(s) > n else "")


def content_rules(text, profile=None):
    """离线内容 AI 可读性诊断：52 条确定性规则，输出 pass/fail/na 与证据。

    不联网、不调用模型、不承诺任何平台引用或推荐。na 表示缺少必要参考信息。
    """
    profile = profile or {}
    br = profile.get("brand")
    brand = str(br.get("name") or "") if isinstance(br, dict) else str(br or "")
    cat = str(br.get("category") or "") if isinstance(br, dict) else ""
    domains = [str(x) for x in (profile.get("owned_domains") or []) if x]
    comps = [str(c.get("name")) for c in (profile.get("competitors") or []) if isinstance(c, dict) and c.get("name")]
    t = text or ""
    norm = norm_text(t)
    sentences = [s.strip() for s in re.split(r"[。！？!?\n]+", t) if s.strip()]
    paras = [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    chars = len(t)
    rules = []

    def add(rid, cat_name, sev, desc, status, evidence):
        rules.append({"id": rid, "category": cat_name, "severity": sev,
                      "desc": desc, "status": status, "evidence": evidence})

    def st(cond, na=False):
        return "na" if na else ("pass" if bool(cond) else "fail")

    def has(pattern, flags=0):
        return bool(re.search(pattern, t, flags))

    # A 实体与定位 10
    add("E01", "实体", "P0", "正文出现品牌名", st(brand and brand in norm, not brand),
        "品牌名=%s，出现 %d 次" % (brand or "未提供", norm.count(brand) if brand else 0))
    add("E02", "实体", "P1", "正文出现品类词", st(cat and cat in norm, not cat),
        "品类=%s" % (cat or "未提供"))
    add("E03", "实体", "P1", "正文出现自有域名", st(any(d.lower() in norm for d in domains), not domains),
        "自有域名=%s" % (", ".join(domains) or "未提供"))
    add("E04", "实体", "P1", "正文点名至少一个竞品", st(any(c.lower() in norm for c in comps), not comps),
        "竞品=%s" % (", ".join(comps) or "未提供"))
    add("E05", "实体", "P1", "含差异化表述", st(has(r"(相比|不同于|差异|区别|优势|特点|独特)")),
        "关键词：相比/不同于/差异/区别/优势/特点/独特")
    add("E06", "实体", "P2", "品牌名提及不堆砌", st(brand and 1 <= norm.count(brand) <= max(6, chars // 200), not brand),
        "提及 %d 次，上限 %d" % ((norm.count(brand) if brand else 0), max(6, chars // 200)))
    pro_start = sum(1 for s in sentences if s.startswith(("它", "他们", "这个", "那个", "前者", "后者")))
    add("E07", "实体", "P1", "句首模糊指代比例 ≤10%", st(pro_start <= max(1, len(sentences) // 10)),
        "模糊指代句首 %d/%d" % (pro_start, len(sentences)))
    first = sentences[0] if sentences else ""
    add("E08", "实体", "P2", "首句含实体或品类", st((brand and brand in first) or (cat and cat in first), not (brand or cat)),
        snip(first, 60))
    add("E09", "实体", "P2", "品牌名至少出现 2 次", st(brand and norm.count(brand) >= 2, not brand),
        "出现 %d 次" % (norm.count(brand) if brand else 0))
    add("E10", "实体", "P0", "无占位符或模板残留", st(not has(r"(TODO|待补充|XXX|示例文本|\{\{)", re.I)),
        "占位符检测")

    # B 结构 12
    add("S01", "结构", "P1", "有标题或问句行", st(any(l.startswith("#") for l in lines) or any(l.endswith(("？", "?", "：", ":")) and len(l) <= 40 for l in lines)),
        "标题/问句行 %d" % sum(1 for l in lines if l.startswith("#") or (l.endswith(("？", "?", "：", ":")) and len(l) <= 40)))
    add("S02", "结构", "P1", "段落数 ≥3", st(len(paras) >= 3), "段落 %d" % len(paras))
    avg_para = sum(len(p) for p in paras) / float(max(1, len(paras)))
    add("S03", "结构", "P2", "平均段落 ≤400 字", st(avg_para <= 400), "平均 %.0f 字" % avg_para)
    add("S04", "结构", "P1", "含列表结构", st(has(r"(^|\n)\s*([-*•]|\d+[.)])\s+")), "列表符号检测")
    add("S05", "结构", "P2", "含表格结构", st(t.count("|") >= 6), "管道符 %d" % t.count("|"))
    add("S06", "结构", "P1", "含问句式表达", st(any("？" in s or "?" in s for s in sentences)), "问句 %d" % sum(1 for s in sentences if "？" in s or "?" in s))
    add("S07", "结构", "P1", "含定义句", st(has(r"(是指|指的是|称为|定义为|是一种|是一类)")), "定义句式检测")
    add("S08", "结构", "P2", "含对比句", st(has(r"(相比|对比|不同于|优于|替代方案|vs\.?)", re.I)), "对比句式检测")
    add("S09", "结构", "P2", "含步骤序列", st(has(r"(第一步|首先|其次|然后|最后|步骤\s*\d)")), "步骤词检测")
    add("S10", "结构", "P2", "含总结句", st(has(r"(总之|综上|总结|结论是)")), "总结词检测")
    short = sum(1 for s in sentences if len(s) <= 30)
    add("S11", "结构", "P2", "短句占比 ≥30%", st(short >= 0.3 * max(1, len(sentences))), "短句 %d/%d" % (short, len(sentences)))
    longs = sum(1 for s in sentences if len(s) > 120)
    add("S12", "结构", "P2", "超长句占比 ≤10%", st(longs <= max(1, len(sentences) // 10)), "超长句 %d/%d" % (longs, len(sentences)))

    # C 可引用性 12
    add("Q01", "可引用", "P1", "含数字数据", st(has(r"\d")), "数字检测")
    add("Q02", "可引用", "P1", "数字带单位", st(has(r"\d+\s*(%|％|元|小时|天|倍|人|款|条|次)")), "单位化数字检测")
    add("Q03", "可引用", "P1", "含时间锚点", st(has(r"(20\d{2}|第[一二三四]季度|\d{1,2}月\d{1,2}日|20\d{2}-\d{2})")), "年份/日期检测")
    add("Q04", "可引用", "P1", "含来源标记", st(has(r"(据|来源|根据|引用|报告|统计|公开资料|调研)")), "来源词检测")
    add("Q05", "可引用", "P2", "含可核查 URL", st(has(r"https?://")), "URL 检测")
    add("Q06", "可引用", "P2", "含专名或引号", st(has(r"[《》“”\"]")), "引号/书名号检测")
    extract = [s for s in sentences if 15 <= len(s) <= 60 and ((brand and brand in s) or (cat and cat in s))]
    add("Q07", "可引用", "P1", "含可独立摘出的实体句", st(bool(extract), not (brand or cat)),
        "候选句 %d；样例=%s" % (len(extract), snip(extract[0], 50) if extract else "—"))
    vague_ref = len(re.findall(r"(这个|那个|上述|前者|后者|aforementioned)", norm))
    add("Q08", "可引用", "P2", "模糊指代 ≤2 处", st(vague_ref <= 2), "模糊指代 %d" % vague_ref)
    vague_qty = len(re.findall(r"(很多|大量|不少|大约|大概|相当多)", norm))
    add("Q09", "可引用", "P2", "模糊量词 ≤2 处", st(vague_qty <= 2), "模糊量词 %d" % vague_qty)
    add("Q10", "可引用", "P1", "含场景或适用说明", st(has(r"(适用|用于|场景|适合|怎么选|选购|如何解决)") or (cat and cat in norm)), "场景词检测")
    add("Q11", "可引用", "P2", "含因果解释", st(has(r"(因为|由于|原因|因此|所以|导致)")), "因果词检测")
    add("Q12", "可引用", "P2", "含边界或限制表述", st(has(r"(不保证|仅|可能|取决于|不等于|不能)")), "边界词检测")

    # D 合规与风险 8
    add("R01", "合规", "P0", "无绝对化排名用语", st(not has(r"(第一名|最好|最佳|唯一|顶级|领先|最强|百分百)")), "绝对化用语检测")
    add("R02", "合规", "P0", "无保证承诺", st(not has(r"(保证|承诺|包上|确保.*(排名|推荐|收录))")), "承诺用语检测")
    add("R03", "合规", "P0", "无 100% 表述", st(not has(r"(100\s*%|百分百)")), "100% 检测")
    add("R04", "合规", "P0", "无医疗功效结论", st(not has(r"(疗效|治愈|根治|药到病除)")), "医疗功效词检测")
    add("R05", "合规", "P0", "无投资收益结论", st(not has(r"(投资回报|收益率|回报率|ROI)", re.I)), "收益词检测")
    add("R06", "合规", "P1", "无贬低竞品用语", st(not has(r"(垃圾|劣质|骗子|欺诈|黑心)")), "贬损词检测")
    pii = bool(re.search(r"(\b1[3-9]\d{9}\b|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b\d{17}[\dXx]\b)", t))
    add("R07", "合规", "P0", "无手机号/邮箱/身份证号", st(not pii), "PII 正则检测")
    add("R08", "合规", "P1", "无传闻式表述", st(not has(r"(据说|传闻|听说|应该是|估计是)")), "传闻词检测")

    # E 语言与可读性 10
    zh = len(re.findall(r"[\u4e00-\u9fff]", t))
    add("L01", "语言", "P2", "中文占比 ≥60%", st(chars > 0 and zh / float(chars) >= 0.6, chars == 0),
        "中文字符 %d/%d" % (zh, chars))
    add("L02", "语言", "P2", "无 emoji", st(not has(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")), "emoji 检测")
    add("L03", "语言", "P2", "无重复标点", st(not has(r"([！？!?。])\1{1,}")), "重复标点检测")
    add("L04", "语言", "P2", "无中英文标点混排", st(not has(r"[，。；：][,;:]|[,;:][，。；：]")), "混排标点检测")
    add("L05", "语言", "P2", "品牌名不堆砌", st(brand and norm.count(brand) <= max(3, chars // 100 + 2), not brand),
        "提及 %d 次" % (norm.count(brand) if brand else 0))
    add("L06", "语言", "P2", "无超长英文块", st(not has(r"[A-Za-z\s]{120,}")), "连续英文字符检测")
    ended = sum(1 for l in lines if l[-1:] in "。！？!?；;：:")
    add("L07", "语言", "P2", "行尾标点率 ≥80%", st(ended >= 0.8 * max(1, len(lines))), "带标点行 %d/%d" % (ended, len(lines)))
    add("L08", "语言", "P2", "无连续空行滥用", st(not has(r"\n\s*\n\s*\n")), "连续空行检测")
    list_lines = [l for l in lines if re.match(r"^([-*•]|\d+[.)])\s+", l)]
    long_list = sum(1 for l in list_lines if len(l) > 80)
    add("L09", "语言", "P2", "长列表项占比 ≤20%", st(long_list <= max(1, len(list_lines) // 5)), "长列表项 %d/%d" % (long_list, len(list_lines)))
    add("L10", "语言", "P0", "无模板残留", st(not has(r"(\{\{|\}\}|\[\[|\]\]|<placeholder>)")), "模板标记检测")

    passed = sum(1 for r in rules if r["status"] == "pass")
    failed = sum(1 for r in rules if r["status"] == "fail")
    na = sum(1 for r in rules if r["status"] == "na")
    score = round(100.0 * passed / max(1, passed + failed), 1)
    grade = "A" if score >= 90 else ("B" if score >= 75 else ("C" if score >= 60 else "D"))
    return {
        "tool": "geo_audit.py content", "version": VERSION, "rule_count": len(rules),
        "summary": {"pass": passed, "fail": failed, "na": na, "score": score, "grade": grade},
        "rules": rules,
        "boundary": "内容诊断是确定性文本规则体检，不预测任何 AI 平台的引用、排名或推荐；na 项因缺少参考信息不参与评分。",
    }


def cmd_content(args):
    """内容 AI 可读性诊断：--text 文件 / --csv 答案表 / --dir 客户目录。"""
    text = ""
    src = ""
    if getattr(args, "text", None):
        src = str(args.text)
        text = read_text(src)
    elif getattr(args, "csv", None):
        src = str(args.csv)
        _, rows = read_csv(src)
        limit = int(getattr(args, "limit", 20) or 20)
        text = "\n\n".join(str(r.get("answer_text") or "") for r in rows[:limit])
    elif getattr(args, "dir", None):
        d = Path(args.dir)
        p = d / "evidence_answers.csv"
        if not p.exists():
            p = d / "answers.csv"
        if not p.exists():
            print("ERROR [E-CONTENT-INPUT] 缺少 answers.csv / evidence_answers.csv", file=sys.stderr)
            return 1
        src = str(p)
        _, rows = read_csv(p)
        limit = int(getattr(args, "limit", 20) or 20)
        text = "\n\n".join(str(r.get("answer_text") or "") for r in rows[:limit])
    else:
        print("ERROR [E-CONTENT-INPUT] 需指定 --text / --csv / --dir 之一", file=sys.stderr)
        return 1

    profile_path = Path(args.profile) if getattr(args, "profile", None) else None
    if profile_path is None and getattr(args, "dir", None):
        cand = Path(args.dir) / "client_profile.json"
        profile_path = cand if cand.exists() else None
    profile = read_json(profile_path) if profile_path and profile_path.exists() else {}
    result = content_rules(text, profile)
    result["source"] = src

    out = Path(args.out) if getattr(args, "out", None) else (Path(args.dir) / "content_report.json" if getattr(args, "dir", None) else Path.cwd() / "content_report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, result)

    s = result["summary"]
    L = ["# 内容 AI 可读性诊断", "",
         "来源：%s ｜ 规则 %d 条 ｜ 得分 **%s/100（%s）**" % (src, result["rule_count"], s["score"], s["grade"]),
         "通过 %d ｜ 未通过 %d ｜ 不适用 %d" % (s["pass"], s["fail"], s["na"]), "",
         "说明：%s" % result["boundary"], "",
         "## 未通过项", "", "| 类别 | 规则 | 级别 | 问题 | 证据 |", "|---|---|---|---|---|"]
    fails = [r for r in result["rules"] if r["status"] == "fail"]
    for r in fails:
        L.append("| %s | %s | %s | %s | %s |" % (r["category"], r["id"], r["severity"], r["desc"], r["evidence"]))
    if not fails:
        L.append("| — | — | — | 全部通过 | — |")
    L += ["", "完整逐条判定（含 na 项）见 `content_report.json`。"]
    write_text(out.with_suffix(".md"), "\n".join(L) + "\n")
    print("CONTENT OK: %s | %d rules | %d/%d pass | score=%s grade=%s | %s" % (
        out, result["rule_count"], s["pass"], s["pass"] + s["fail"], s["score"], s["grade"], out.with_suffix(".md")))
    return 0


def cmd_baseline(args):
    """冻结基线：把某期指标、证据链摘要与输入文件哈希固化为可追溯 baseline.json。"""
    d = Path(args.dir)
    need = ["metrics.json", "evidence_chain.json", "client_profile.json", "questions.csv", "answers.csv"]
    missing = [f for f in need if not (d / f).exists()]
    if missing:
        print("ERROR [E-BASELINE-INPUT] 缺少 %s；请先完成 plan/analyze" % ", ".join(missing), file=sys.stderr)
        return 1
    m = read_json(d / "metrics.json")
    chain = read_json(d / "evidence_chain.json")
    prof = read_json(d / "client_profile.json")

    def sha(p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    hashes = {f: sha(d / f) for f in ("metrics.json", "evidence_chain.json", "client_profile.json", "questions.csv", "answers.csv")}
    digest = chain.get("chain_digest") or ""
    basis = "|".join([hashes["metrics.json"], hashes["client_profile.json"], hashes["questions.csv"], digest])
    bid = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]
    br = prof.get("brand")
    brand = br.get("name") if isinstance(br, dict) else br
    result = {
        "schema": "geo-baseline/1", "tool_version": VERSION, "baseline_id": bid,
        "client_id": prof.get("client_id"), "brand": brand,
        "rubric_version": RUBRIC_VERSION, "chain_digest": digest,
        "hashes": hashes,
        "metrics_snapshot": {
            "mention_rate": (m.get("overall") or {}).get("mention_rate"),
            "first_mention_rate": (m.get("overall") or {}).get("first_mention_rate"),
            "index": (m.get("scores") or {}).get("index"),
            "dimensions": (m.get("scores") or {}).get("dimensions"),
        },
        "boundary": "基线冻结的是交付文件当时的哈希与指标快照，不证明平台回答内容真实；用于 trend 对比时需同一客户、同一品牌、同一问题集。",
    }
    out = Path(args.out) if getattr(args, "out", None) else d / "baseline.json"
    write_json(out, result)
    print("BASELINE OK: %s | id=%s | chain=%s | files=%d" % (out, bid, digest[:12], len(hashes)))
    return 0


def _pct_num(s):
    try:
        return float(str(s).replace("%", "").strip())
    except Exception:
        return None


def cmd_compare(args):
    """同题竞品对位导出：从 metrics.json + evidence_answers.csv 生成 competitor_matrix.csv。"""
    d = Path(args.dir)
    for f in ("metrics.json", "evidence_answers.csv"):
        if not (d / f).exists():
            print("ERROR [E-COMPARE-INPUT] 缺少 %s；请先完成 analyze" % f, file=sys.stderr)
            return 1
    m = read_json(d / "metrics.json")
    _, evidence = read_csv(d / "evidence_answers.csv")
    data = query_competitor_rows(m, evidence)
    comps = data["competitors"]
    fields = ["query_id", "query_text", "stage", "weight", "brand_rate", "competitor_mention_runs"]
    fields += ["comp_" + c for c in comps]
    fields += ["winner", "lost", "weak", "evidence_ok"]
    outrows = []
    for r in data["rows"]:
        rates = {"我方": _pct_num(r["brand_rate"])}
        for c in comps:
            rates[c] = _pct_num(r["comp_rates"].get(c))
        valid = {k: v for k, v in rates.items() if v is not None}
        winner = max(valid, key=valid.get) if valid else "none"
        if len(valid) >= 2:
            top = max(valid.values())
            if sum(1 for v in valid.values() if abs(v - top) < 0.01) > 1:
                winner = "tie"
        row = {k: r[k] for k in fields if k in r}
        for c in comps:
            row["comp_" + c] = r["comp_rates"].get(c, "—")
        row["winner"] = winner
        outrows.append(row)
    out = Path(args.out) if getattr(args, "out", None) else d / "competitor_matrix.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, fields, outrows)
    print("COMPARE OK: %s | queries=%d | competitors=%d | winner_set=%d" % (
        out, len(outrows), len(comps), sum(1 for r in outrows if r["winner"] not in ("none", "tie"))))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description="GEO 品牌 AI 可见度审计工具（标准库离线可跑；退出码 0 成功 / 1 输入错误 / 2 质检或复核失败 / 3 运行环境错误）")
    sub = ap.add_subparsers(dest="cmd")
    p_plan = sub.add_parser("plan", help="生成问题集、采样计划与采样工作表")
    p_plan.add_argument("--dir", required=True, help="客户工作目录（含 client_profile.json）")
    p_plan.add_argument("--profile", default=None, help="客户档案路径（默认 <dir>/client_profile.json）")
    p_plan.add_argument("--questions", default=None, help="自定义问题集 JSON（可选）")
    p_prev = sub.add_parser("preview", help="plan 后输出归一化确认摘要（品牌/竞品/平台/问题数/样本量/已填缺失），确认后再采样")
    p_prev.add_argument("--dir", required=True, help="客户工作目录（含 plan.json）")
    p_prev.add_argument("--profile", default=None, help="客户档案路径（默认 <dir>/client_profile.json）")
    p_prev.add_argument("--yes", action="store_true", help="在 preview.json 标记用户已确认（仅标记，不代替人工核对）")
    p_ri = sub.add_parser("report-issue", help="生成脱敏问题反馈模板（含版本/错误码，不含凭据）")
    p_ri.add_argument("--code", default=None, help="可选：错误码，如 E-TIME")
    p_ri.add_argument("--describe", default=None, help="可选：发生命令或场景描述")
    p_ri.add_argument("--out", default=None, help="输出路径（默认 ./issue-report.md）")
    p_ew = sub.add_parser("export-workbench", help="把工作台状态 JSON 转成标准十列 answers.csv（带校验报告，失败保留原 CSV）")
    p_ew.add_argument("--state", required=True, help="工作台导出的状态 JSON 路径")
    p_ew.add_argument("--dir", required=True, help="客户工作目录（含 plan.json/questions.csv，用于绑定比对）")
    p_ew.add_argument("--out", default=None, help="输出 answers.csv 路径（默认 <dir>/answers.csv）")
    p_ew.add_argument("--report", default=None, help="导入报告路径（默认 <dir>/import_report.json）")
    p_ew.add_argument("--profile", default=None)
    for name, helptext in (("validate", "校验答案表完整性与格式"), ("analyze", "计算指标、评分、差距与行动清单，并封存证据链")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--dir", required=True)
        p.add_argument("--profile", default=None)
        if name == "analyze":
            p.add_argument("--site-audit", default=None)
            p.add_argument("--tone-labels", default=None)
    p_ver = sub.add_parser("verify", help="独立复核证据链（逐条 sha256 + chain_digest）并写 verify_result.json")
    p_ver.add_argument("--dir", required=True)
    p_rep = sub.add_parser("report", help="生成 report.html 与 report.md（--lang en 额外生成英文摘要 report.en.md）")
    p_rep.add_argument("--dir", required=True)
    p_rep.add_argument("--profile", default=None)
    p_rep.add_argument("--advisor-notes", default=None)
    p_rep.add_argument("--lang", choices=["zh", "en", "both"], default="zh", help="报告语言：zh 中文（默认）/ en 英文摘要 / both 两者")
    p_run = sub.add_parser("run", help="依次执行 validate -> analyze -> verify -> report -> check")
    p_run.add_argument("--dir", required=True)
    p_run.add_argument("--profile", default=None)
    p_run.add_argument("--site-audit", default=None)
    p_run.add_argument("--tone-labels", default=None)
    p_run.add_argument("--advisor-notes", default=None)
    p_chk = sub.add_parser("check", help="交付前 17 项质量门禁检查")
    p_chk.add_argument("--dir", required=True)
    p_pack = sub.add_parser("pack", help="导出客户交付包（一页摘要、报告、行动清单、证据链、确认单、manifest、zip）")
    p_pack.add_argument("--dir", required=True, help="客户工作目录（需已通过 verify 与 check）")
    p_pack.add_argument("--output", required=True, help="交付目录（同名产物会被覆盖）")
    p_pack.add_argument("--zip-name", default=None)
    p_demo = sub.add_parser("demo", help="在空目录生成 150 条合成演示数据的完整样例交付物")
    p_demo.add_argument("--dir", required=True)
    sub.add_parser("qa", help="一键全量回归：selftest + fixtures + demo + QA 门禁汇总")
    p_ct = sub.add_parser("content", help="离线内容 AI 可读性诊断（52 条规则）→ content_report.json/md")
    g_ct = p_ct.add_mutually_exclusive_group()
    g_ct.add_argument("--text", help="待诊断的纯文本/Markdown 文件")
    g_ct.add_argument("--csv", help="答案表 CSV（取 answer_text 列）")
    g_ct.add_argument("--dir", help="客户工作目录（读 evidence_answers.csv / answers.csv）")
    p_ct.add_argument("--profile", default=None, help="客户档案（默认 <dir>/client_profile.json）")
    p_ct.add_argument("--limit", type=int, default=20, help="从 CSV 读取的最大回答数（默认 20）")
    p_ct.add_argument("--out", default=None, help="输出 JSON 路径（默认 <dir>/content_report.json）")
    p_bl = sub.add_parser("baseline", help="冻结基线：指标+证据链摘要+输入哈希 → baseline.json")
    p_bl.add_argument("--dir", required=True)
    p_bl.add_argument("--out", default=None)
    p_cp = sub.add_parser("compare", help="同题竞品对位导出 → competitor_matrix.csv")
    p_cp.add_argument("--dir", required=True)
    p_cp.add_argument("--out", default=None)
    p_tr = sub.add_parser("trend", help="多期趋势对比：两期 metrics.json → trend.md/trend.json（噪声带判定）")
    p_tr.add_argument("--before", required=True, help="上期 metrics.json 路径")
    p_tr.add_argument("--after", required=True, help="本期 metrics.json 路径")
    p_tr.add_argument("--dir", required=True, help="趋势产物输出目录")
    sub.add_parser("selftest", help="离线自测")
    sub.add_parser("fixtures", help="运行 tests/fixtures.json 回归集（临时目录内物化，不改动技能目录）")
    sub.add_parser("version", help="显示版本")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            return cmd_plan(args)
        if args.cmd == "preview":
            return cmd_preview(args)
        if args.cmd == "report-issue":
            return cmd_report_issue(args)
        if args.cmd == "export-workbench":
            return cmd_export_workbench(args)
        if args.cmd == "validate":
            return cmd_validate(args)
        if args.cmd == "analyze":
            return cmd_analyze(args)
        if args.cmd == "verify":
            return cmd_verify(args)
        if args.cmd == "report":
            return cmd_report(args)
        if args.cmd == "run":
            return cmd_run(args)
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "qa":
            return cmd_qa(args)
        if args.cmd == "content":
            return cmd_content(args)
        if args.cmd == "baseline":
            return cmd_baseline(args)
        if args.cmd == "compare":
            return cmd_compare(args)
        if args.cmd == "trend":
            return cmd_trend(args)
        if args.cmd == "pack":
            return cmd_pack(args)
        if args.cmd == "demo":
            return cmd_demo(args)
        if args.cmd == "selftest":
            return cmd_selftest(args)
        if args.cmd == "fixtures":
            return run_fixtures(args)
        if args.cmd == "version":
            print("geo-brand-visibility-audit %s · rubric %s" % (VERSION, RUBRIC_VERSION))
            return 0
        ap.print_help()
        return 2
    except SystemExit:
        raise
    except Exception as e:  # runtime / environment errors
        print("ERROR [E-RUNTIME] %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
