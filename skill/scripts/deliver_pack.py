#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GEO delivery pack exporter (standard library only, offline, deterministic).

Reads a finished client work dir and writes a client-facing delivery folder:
    01-管理层一页摘要.html    printable A4 one-pager (inline CSS, no script, no external links)
    02-GEO可见度审计报告.html       copy of report.html
    02b-GEO可见度审计报告-A4打印版.html copy of report.print.html (v1.2.0, @page A4)
    03-优化行动清单.csv             copy of action_plan.csv
    04-证据链.json                  copy of evidence_chain.json
    05-交付确认单.md                sample facts + re-test terms + signature block
    manifest-sha256.txt            sha256 of the 6 files above
    GEO交付包-<client>.zip     all of the above, fixed timestamps -> byte-identical on re-run

Preconditions (all verified before writing anything):
    report.html / report.md / report.print.html / metrics.json / action_plan.csv /
    evidence_chain.json / verify_result.json / qa_result.json exist;
    qa_result.ok is true; verify_result.ok is true and its digest matches the chain.

Usage:
    python deliver_pack.py --input <client_dir> --output <delivery_dir> [--zip-name NAME]
Exit codes: 0 ok / 1 input incomplete or gate not passed (E-PACK-INPUT) / 3 IO failure (E-PACK-IO)
"""
import argparse
import html
import json
import re
import sys
import zipfile
from pathlib import Path

PACK_SCHEMA = "geo-delivery-pack/v1"
ZIP_DATE = (2020, 1, 1, 0, 0, 0)

F_REPORT = "report.html"
F_REPORT_MD = "report.md"
F_REPORT_PRINT = "report.print.html"
F_METRICS = "metrics.json"
F_ACTIONS = "action_plan.csv"
F_CHAIN = "evidence_chain.json"
F_VERIFY = "verify_result.json"
F_QA = "qa_result.json"

OUT_ONEPAGER = "01-管理层一页摘要.html"
OUT_REPORT = "02-GEO可见度审计报告.html"
OUT_REPORT_PRINT = "02b-GEO可见度审计报告-A4打印版.html"
OUT_ACTIONS = "03-优化行动清单.csv"
OUT_CHAIN = "04-证据链.json"
OUT_CONFIRM = "05-交付确认单.md"
OUT_MANIFEST = "manifest-sha256.txt"


class PackError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise PackError("E-PACK-INPUT", "无法解析 %s：%s" % (Path(path).name, e))


def _read_csv_rows(path):
    import csv
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return [dict(r) for r in csv.DictReader(f)]


def _pct(v):
    return "—" if v is None else "%.1f%%" % (v * 100)


def _pct_ci(rate):
    if not rate or rate.get("value") is None:
        return "—"
    lo, hi = rate.get("ci95") or [None, None]
    return "%s（95%% CI %s–%s）" % (_pct(rate["value"]), _pct(lo), _pct(hi))


def _esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def sha256_bytes(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------
# One-pager
# --------------------------------------------------------------------------
ONEPAGER_CSS = """
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:#eef2f8;color:#0f172a;font-family:"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",system-ui,sans-serif;font-size:13px;line-height:1.6}
.page{max-width:820px;margin:0 auto;background:#fff;padding:30px 34px 26px}
.eyebrow{font-size:11px;letter-spacing:.14em;color:#1d4ed8;font-weight:700;text-transform:uppercase}
h1{font-size:23px;margin:4px 0 10px}
.chips{margin:0 0 10px}
.chip{display:inline-block;background:#f1f5f9;border:1px solid #e2e8f0;border-radius:99px;padding:2px 9px;font-size:11.5px;color:#334155;margin:0 6px 5px 0}
.demo{background:#fef3c7;border:1px solid #f59e0b;border-radius:6px;padding:8px 11px;font-size:12px;margin:8px 0 4px;font-weight:600}
.hero{display:flex;gap:16px;margin:14px 0 6px;align-items:stretch}
.score{flex:0 0 190px;background:#0f172a;color:#fff;border-radius:10px;padding:14px 16px}
.score .k{font-size:11px;color:#93c5fd}
.score .v{font-size:40px;font-weight:800;line-height:1.1;margin:4px 0}
.score .v span{font-size:14px;font-weight:700;background:#1e3a8a;border-radius:6px;padding:1px 7px;margin-left:6px;vertical-align:middle}
.score .s{font-size:11px;color:#cbd5e1;line-height:1.5}
.kpis{flex:1;display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px}
.kpi{border:1px solid #e2e8f0;border-radius:8px;padding:8px 10px;background:#f8fafc}
.kpi .k{font-size:11px;color:#64748b}.kpi .v{font-size:17px;font-weight:700;margin:1px 0}.kpi .s{font-size:10.5px;color:#64748b}
h2{font-size:14px;margin:18px 0 6px;padding-left:8px;border-left:4px solid #1d4ed8}
ul.find{margin:0;padding-left:18px}ul.find li{margin:2px 0}
table{border-collapse:collapse;width:100%;font-size:11.5px}
th,td{border:1px solid #e2e8f0;padding:5px 7px;text-align:left;vertical-align:top}
th{background:#f1f5f9;font-weight:600}
.p0{color:#b91c1c;font-weight:700}.p1{color:#b45309;font-weight:700}.p2{color:#475569;font-weight:700}
.ev{display:grid;grid-template-columns:1fr 1fr;gap:6px 16px;font-size:11.5px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:9px 12px}
.ev b{font-weight:700}
code{font-family:ui-monospace,Consolas,monospace;font-size:10.5px;background:#f1f5f9;padding:1px 4px;border-radius:4px;word-break:break-all}
.disc{margin-top:16px;border-top:1px solid #e2e8f0;padding-top:9px;font-size:10.5px;color:#64748b;line-height:1.55}
.foot{margin-top:6px;font-size:10px;color:#94a3b8}
@media print{body{background:#fff}.page{max-width:none;padding:8mm 9mm}@page{size:A4;margin:0}}
"""


def build_onepager(m, actions, chain, verify, qa):
    sc, ov, smp = m["scores"], m["overall"], m["sample"]
    meta = m.get("meta") or {}
    brand = _esc(m.get("brand"))
    idx = ("%.1f" % sc["index"]) if sc.get("index") is not None else "N/A"
    grade = _esc(sc.get("grade") or "N/A")
    chips = [
        "采样窗口 %s ~ %s" % (m["window"]["start"], m["window"]["end"]),
        "有效样本 %d / %d（覆盖率 %s）" % (smp["valid_runs"], smp["planned_runs"], _pct(smp["coverage"])),
        "%d 问题 × %d 平台 × %d 轮" % (smp["query_count"], smp["engine_count"], smp["rounds"]),
        "置信度：%s" % smp["confidence_label"],
        "平台：%s" % "、".join(smp.get("engines") or []),
    ]
    demo = ""
    if m.get("is_demo"):
        demo = '<div class="demo">演示合成数据（非真实采样）：本摘要由脚本合成的演示回答生成，仅用于展示格式与交付流程，不代表任何真实品牌或真实 AI 回答。</div>'

    kpis = [
        ("品牌提及率", _pct(ov["mention_rate"]["value"]), "95%% CI %s–%s · n=%d" % (
            _pct((ov["mention_rate"].get("ci95") or [None])[0]), _pct((ov["mention_rate"].get("ci95") or [None, None])[1]), ov["mention_rate"]["denominator"])),
        ("首提率", _pct(ov["first_mention_rate"]["value"]), "被提及时最早出现"),
        ("竞品声量份额 SoV", _pct(ov["share_of_voice"]), "对比 %d 个竞品" % (ov["tracked_entities"] - 1)),
        ("自有信源引用率", _pct(ov["owned_citation_rate"]["value"]), "引用数据覆盖率 %s" % _pct(ov["citation_data_coverage"])),
        ("高意图问题覆盖", _pct(ov["question_coverage"]["weighted_rate"]), "%d/%d 个问题有提及" % (ov["question_coverage"]["covered_questions"], ov["question_coverage"]["total_questions"])),
        ("零提及问题", "%d" % ov["lost_questions"], "其中 %d 个有竞品被提及" % ov["lost_questions_with_competitor"]),
    ]
    kpi_html = "".join('<div class="kpi"><div class="k">%s</div><div class="v">%s</div><div class="s">%s</div></div>' % (
        _esc(k), _esc(v), _esc(s)) for k, v, s in kpis)

    findings = []
    if sc.get("index") is not None:
        findings.append("可见度指数 %.1f / 100（%s 级，置信度：%s）。该指数为内部诊断工具，不是平台排名，不预测流量或营收。" % (
            sc["index"], sc["grade"], sc["confidence_label"]))
    else:
        findings.append("有效样本 %d 条、覆盖率 %.0f%%：样本不足，不出综合指数，仅展示描述性指标。" % (
            smp["valid_runs"], smp["coverage"] * 100))
    findings.append("品牌被提及 %d/%d 条回答，提及率 %s；首提率 %s。" % (
        ov["mention_rate"]["numerator"], ov["mention_rate"]["denominator"], _pct_ci(ov["mention_rate"]), _pct(ov["first_mention_rate"]["value"])))
    findings.append("共 %d/%d 个问题零提及，其中 %d 个问题已有竞品被提及。" % (
        ov["lost_questions"], ov["question_coverage"]["total_questions"], ov["lost_questions_with_competitor"]))
    if ov["total_cited_urls"]:
        top = (m["citations"].get("top_domains") or [{}])[0]
        findings.append("共识别 %d 条引用 URL，自有域名引用率 %s；出现最多的引用域名是 %s（%d 次）。" % (
            ov["total_cited_urls"], _pct(ov["owned_citation_rate"]["value"]), _esc(top.get("domain", "—")), top.get("count", 0)))
    if smp.get("min_detectable_diff_pp_mention"):
        findings.append("按本期样本量，复测时提及率变化需超过约 %.1f 个百分点才可视为超出 95%% 抽样波动（粗略近似）。" % smp["min_detectable_diff_pp_mention"])
    find_html = "".join("<li>%s</li>" % f for f in findings)

    rows = []
    for a in sorted(actions, key=lambda x: int(float(x.get("rank") or 999)))[:3]:
        pc = str(a.get("priority") or "").lower()
        rows.append("<tr><td class=\"%s\">%s</td><td><b>%s</b><br><span style=\"color:#64748b\">%s · 负责 %s · 投入 %s</span></td><td>%s</td><td>%s 天后</td></tr>" % (
            pc, _esc(a.get("priority")), _esc(a.get("title")), _esc(a.get("action_code")), _esc(a.get("owner")), _esc(a.get("effort")),
            _esc(a.get("evidence")), _esc(a.get("verify_after_days"))))
    action_html = ("<table><thead><tr><th style=\"width:52px\">优先级</th><th>动作</th><th>证据</th><th style=\"width:64px\">建议复测</th></tr></thead><tbody>%s</tbody></table>" % "".join(rows)) if rows else "<p>未生成行动清单。</p>"

    qa_ok = sum(1 for c in (qa.get("checks") or []) if c.get("passed"))
    qa_total = len(qa.get("checks") or [])
    digest = chain.get("chain_digest") or ""
    ev_items = [
        ("证据链指纹（SHA-256）", "<code>%s</code>" % _esc(digest)),
        ("封存条目", "%d 条回答记录 · %d 个附件" % (len(chain.get("entries") or []), len(chain.get("artifacts") or []))),
        ("独立复核", "通过" if verify.get("ok") else "未通过（%s）" % _esc(verify.get("reason_code") or "?")),
        ("交付质检", "%d/%d 项自动门禁通过" % (qa_ok, qa_total)),
        ("评分口径", "%s · 快照 %s · 指纹 <code>%s…</code>" % (_esc(meta.get("rubric_version") or "—"), _esc(meta.get("rubric_snapshot_date") or "—"), _esc(str(meta.get("rubric_sha256") or "")[:8]))),
        ("生成工具", "geo-brand-visibility-audit v%s" % _esc(m.get("tool_version") or meta.get("skill_version") or "")),
    ]
    ev_html = "".join("<div><b>%s</b>：%s</div>" % (k, v) for k, v in ev_items)

    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GEO 可见度审计 · 管理层一页摘要 · %(brand)s</title><style>%(css)s</style></head><body><div class="page">
<header><div class="eyebrow">GEO · Brand AI Visibility Audit · 管理层一页摘要</div><h1>%(brand)s · AI 可见度审计摘要</h1>
<div class="chips">%(chips)s</div>%(demo)s</header>
<div class="hero"><div class="score"><div class="k">AI 可见度指数（内部诊断）</div><div class="v">%(idx)s<span>%(grade)s 级</span></div><div class="s">置信度：%(conf)s。固定权重的内部诊断指数，用于同一客户跨期对比，不是平台排名，也不预测流量或营收。</div></div>
<div class="kpis">%(kpis)s</div></div>
<section><h2>一页结论</h2><ul class="find">%(findings)s</ul></section>
<section><h2>优先行动（前 3 项）</h2>%(actions)s</section>
<section><h2>证据与可复核性</h2><div class="ev">%(ev)s</div>
<div class="disc"><b>方法与免责声明</b>：本摘要基于操作者在各 AI 平台公开界面的固定问题集人工抽样（非全网全量监测，非自动抓取），比率附 95%% Wilson 置信区间；引用与位次为规则匹配结果，需结合原始回答复核。口碑基调为模型标注、未计入指数。本报告不承诺任何 AI 平台上的排名、收录、推荐或引用结果，也不构成投资、法律或合规意见。证据链仅证明交付时的回答记录与附件同封存时一致，不证明平台回答内容真实或平台会引用。详见《GEO 可见度审计报告》。</div>
<div class="foot">由 geo-brand-visibility-audit v%(ver)s 生成 · 评分口径 %(rv)s · 证据链 %(short)s…</div>
</section></div></body></html>
""" % {
        "brand": brand, "css": ONEPAGER_CSS, "chips": "".join('<span class="chip">%s</span>' % _esc(c) for c in chips),
        "demo": demo, "idx": _esc(idx), "grade": grade, "conf": _esc(sc["confidence_label"]),
        "kpis": kpi_html, "findings": find_html, "actions": action_html, "ev": ev_html,
        "ver": _esc(m.get("tool_version") or meta.get("skill_version") or ""),
        "rv": _esc(meta.get("rubric_version") or "—"), "short": _esc(digest[:12]),
    }


def build_confirmation(m, actions, chain, verify, qa):
    sc, ov, smp = m["scores"], m["overall"], m["sample"]
    meta = m.get("meta") or {}
    idx_txt = ("%.1f（%s 级，置信度：%s）" % (sc["index"], sc["grade"], sc["confidence_label"])) if sc.get("index") is not None else "样本不足，本期不出综合指数"
    p0 = [a for a in actions if a.get("priority") == "P0"]
    qa_checks = qa.get("checks") or []
    qa_ok = sum(1 for c in qa_checks if c.get("passed"))
    qa_txt = "通过（%d/%d 项）" % (qa_ok, len(qa_checks))
    lines = [
        "# GEO 可见度审计 · 交付确认单",
        "",
        "| 项目 | 内容 |",
        "|---|---|",
        "| 品牌 | %s |" % m.get("brand"),
        "| 客户标识 | %s |" % m.get("client_id"),
        "| 采样窗口 | %s ~ %s |" % (m["window"]["start"], m["window"]["end"]),
        "| 有效样本 / 计划 | %d / %d（覆盖率 %s） |" % (smp["valid_runs"], smp["planned_runs"], _pct(smp["coverage"])),
        "| 设计 | %d 个问题 × %d 个平台 × %d 轮 |" % (smp["query_count"], smp["engine_count"], smp["rounds"]),
        "| 置信度 | %s |" % smp["confidence_label"],
        "| 可见度指数（内部诊断） | %s |" % idx_txt,
        "| 品牌提及率 | %s |" % _pct_ci(ov["mention_rate"]),
        "| 证据链指纹（SHA-256） | `%s` |" % (chain.get("chain_digest") or ""),
        "| 证据链独立复核 | %s |" % ("通过（verify_result.ok=true）" if verify.get("ok") else "未通过"),
        "| 交付质检 | %s |" % qa_txt,
        "| 评分口径 | %s（快照 %s，指纹 %s…） |" % (meta.get("rubric_version"), meta.get("rubric_snapshot_date"), str(meta.get("rubric_sha256") or "")[:12]),
        "",
    ]
    if m.get("is_demo"):
        lines += ["> 演示合成数据（非真实采样）：本交付包仅用于展示格式与流程，不代表任何真实品牌或真实 AI 回答。", ""]
    lines += [
        "## 交付物清单",
        "",
        "1. `01-管理层一页摘要.html`（浏览器打印为 PDF）",
        "2. `02-GEO可见度审计报告.html`（完整报告，另附 Markdown 版 `report.md` 由交付方保留）",
        "3. `02b-GEO可见度审计报告-A4打印版.html`（含 @page A4 规则，浏览器「打印→另存为 PDF」即交付 PDF，零第三方依赖）",
        "4. `03-优化行动清单.csv`（P0/P1/P2 行动，含证据、负责人建议与复测天数）",
        "5. `04-证据链.json`（逐条回答 sha256、附件哈希与 chain_digest）",
        "6. `05-交付确认单.md`（本文件）",
        "7. `manifest-sha256.txt`（以上文件哈希清单）",
        "",
        "## 本期优先动作（P0）",
        "",
    ]
    if p0:
        for a in p0:
            lines.append("- **%s（%s）**：%s" % (a.get("title"), a.get("action_code"), a.get("evidence")))
    else:
        lines.append("- 本期无 P0 项，详见优化行动清单。")
    lines += [
        "",
        "## 复测与验收约定",
        "",
        "- 复测沿用同一问题集（questions.csv 逐行一致）、同一平台集合与相同轮次；否则称为「新一期审计」，不做前后对比。",
        "- 变化判断：幅度超过噪声带（本期约 %s 个百分点，粗略近似）且连续两次同向才记为有效；未超噪声带记「待观察/不可判」。" % (
            ("%.1f" % smp["min_detectable_diff_pp_mention"]) if smp.get("min_detectable_diff_pp_mention") is not None else "—"),
        "- 客户在收到交付包后 5 个工作日内可提出事实性或计算性错误，交付方免费修正；不包含改结论、增加承诺或超出约定样本量的加测。",
        "- 证据链只证明交付时的回答记录与附件同封存时一致，不代表平台回答内容真实，也不代表平台会引用或推荐品牌。",
        "",
        "## 验收确认（人工签署）",
        "",
        "- 客户名称（签章）：____________________",
        "- 确认人 / 日期：____________________",
        "- 交付方 / 日期：____________________",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Pack
# --------------------------------------------------------------------------
def _safe_name(s):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(s or "")).strip("._")
    return s or "client"


def run_pack(input_dir, output_dir, zip_name=None):
    src = Path(input_dir)
    out = Path(output_dir)
    for f in (F_REPORT, F_REPORT_MD, F_REPORT_PRINT, F_METRICS, F_ACTIONS, F_CHAIN, F_VERIFY, F_QA):
        if not (src / f).is_file():
            raise PackError("E-PACK-INPUT", "输入目录缺少 %s；请先完成 analyze -> verify -> report -> check" % f)
    m = _read_json(src / F_METRICS)
    chain = _read_json(src / F_CHAIN)
    verify = _read_json(src / F_VERIFY)
    qa = _read_json(src / F_QA)
    if qa.get("ok") is not True:
        raise PackError("E-PACK-INPUT", "qa_result.json 未通过：请先运行 check 并修复全部失败项")
    if verify.get("ok") is not True:
        raise PackError("E-PACK-INPUT", "verify_result.json 未通过（%s）：请修复证据链后再导出交付包" % (verify.get("reason_code") or "?"))
    if (verify.get("digest") or {}).get("expected") != chain.get("chain_digest"):
        raise PackError("E-PACK-INPUT", "verify_result.json 的摘要与当前证据链不一致：证据链在复核后被改动，请重新 verify 与 check")
    meta = m.get("meta") or {}
    if meta.get("rubric_sha256") and (qa.get("tool_version") or m.get("tool_version")) and m.get("tool_version") != qa.get("tool_version"):
        raise PackError("E-PACK-INPUT", "metrics.json 与 qa_result.json 的工具版本不一致：请重新 analyze -> verify -> report -> check")
    recorded_answers_sha = meta.get("answers_sha256")
    if recorded_answers_sha:
        answers_path = src / "answers.csv"
        if not answers_path.is_file():
            raise PackError("E-PACK-INPUT", "输入目录缺少 answers.csv，无法确认输入新鲜度")
        current_answers_sha = sha256_bytes(answers_path.read_bytes())
        if current_answers_sha != recorded_answers_sha:
            raise PackError("E-PACK-INPUT", "answers.csv 已在本期 analyze 之后改动，现有产物为旧结果；请重新运行 run 后再交付")

    actions = _read_csv_rows(src / F_ACTIONS)
    onepager = build_onepager(m, actions, chain, verify, qa).encode("utf-8")
    confirm = build_confirmation(m, actions, chain, verify, qa).encode("utf-8")
    payload = {
        OUT_ONEPAGER: onepager,
        OUT_REPORT: (src / F_REPORT).read_bytes(),
        OUT_REPORT_PRINT: (src / F_REPORT_PRINT).read_bytes(),
        OUT_ACTIONS: (src / F_ACTIONS).read_bytes(),
        OUT_CHAIN: (src / F_CHAIN).read_bytes(),
        OUT_CONFIRM: confirm,
    }
    manifest = "".join("%s  %s\n" % (sha256_bytes(payload[name]), name) for name in sorted(payload)).encode("utf-8")

    try:
        out.mkdir(parents=True, exist_ok=True)
        for name in sorted(payload):
            (out / name).write_bytes(payload[name])
        (out / OUT_MANIFEST).write_bytes(manifest)
        zname = zip_name or ("GEO交付包-%s.zip" % _safe_name(m.get("client_id") or "client"))
        if not zname.lower().endswith(".zip"):
            zname += ".zip"
        zpath = out / zname
        names = sorted(list(payload) + [OUT_MANIFEST])
        with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for name in names:
                data = manifest if name == OUT_MANIFEST else payload[name]
                info = zipfile.ZipInfo(filename=name, date_time=ZIP_DATE)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (0o644 & 0xFFFF) << 16
                info.flag_bits |= 0x800  # UTF-8 file names
                zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    except PackError:
        raise
    except Exception as e:
        raise PackError("E-PACK-IO", "写出交付包失败：%s" % e)

    return {"ok": True, "output_dir": str(out), "zip": str(zpath), "files": sorted(list(payload) + [OUT_MANIFEST, zname])}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="deliver_pack.py", description="GEO 交付包导出（一页摘要 + 报告 + 行动清单 + 证据链 + 确认单 + manifest + zip）")
    ap.add_argument("--input", required=True, help="客户工作目录（已完成 check 且 verify 通过）")
    ap.add_argument("--output", required=True, help="交付目录（同名产物会被覆盖）")
    ap.add_argument("--zip-name", default=None, help="zip 文件名（默认 GEO交付包-<client_id>.zip）")
    args = ap.parse_args(argv)
    try:
        res = run_pack(args.input, args.output, args.zip_name)
    except PackError as e:
        print("ERROR [%s] %s" % (e.code, e.message), file=sys.stderr)
        return 1 if e.code == "E-PACK-INPUT" else 3
    print("PACK OK: %s" % res["output_dir"])
    for f in res["files"]:
        print("  -", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
