#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GEO report rendering: markdown, HTML, print-ready HTML, radar and matrices.

Imported by geo_audit.py. Standard library only, fully offline. Not an entry point.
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

from geo_core import *  # noqa: F401,F403 (shared constants/helpers)

# --------------------------------------------------------------------------
# Report rendering
# --------------------------------------------------------------------------
def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def pct_ci(rate_obj):
    if not rate_obj or rate_obj.get("value") is None:
        return "—"
    lo, hi = rate_obj["ci95"]
    return "%s（95%% CI %s–%s，n=%d）" % (pct_str(rate_obj["value"]), pct_str(lo), pct_str(hi), rate_obj["denominator"])


def pct_ci_short(rate_obj):
    if not rate_obj or rate_obj.get("value") is None:
        return "—"
    return pct_str(rate_obj["value"])


def build_findings(m):
    out = []
    sc, ov, smp = m["scores"], m["overall"], m["sample"]
    if sc["index"] is not None:
        out.append("可见度指数 %.1f / 100（%s 级，样本覆盖档位：%s）。该指数为内部诊断工具，不是平台排名。" % (sc["index"], sc["grade"], sc["confidence_label"]))
    else:
        out.append("有效样本 %d 条、覆盖率 %.0f%%：样本不足，不出综合指数，仅展示描述性指标。" % (smp["valid_runs"], smp["coverage"] * 100))
    mr = ov["mention_rate"]
    out.append("品牌在 %d 条有效回答中被提及 %d 次，提及率 %s；首提率 %s，竞品声量份额 SoV %s。" % (
        smp["valid_runs"], mr["numerator"], pct_ci(mr), pct_str(ov["first_mention_rate"]["value"]), pct_str(ov["share_of_voice"])))
    avail = [d for d in sc["dimensions"] if d["available"]]
    if avail:
        best = max(avail, key=lambda d: (d["score"], -d["weight"]))
        worst = min(avail, key=lambda d: (d["score"], -d["weight"]))
        out.append("优势维度：%s（%.1f）；短板维度：%s（%.1f）。" % (best["name"], best["score"], worst["name"], worst["score"]))
    out.append("共 %d/%d 个问题在全部样本中零提及，其中 %d 个问题有竞品被提及。" % (
        ov["lost_questions"], ov["question_coverage"]["total_questions"], ov["lost_questions_with_competitor"]))
    if ov["total_cited_urls"]:
        top = (m["citations"]["top_domains"] or [{}])[0]
        out.append("共识别 %d 条引用 URL，自有域名引用率 %s；出现最多的引用域名是 %s（%d 次）。" % (
            ov["total_cited_urls"], pct_str(ov["owned_citation_rate"]["value"]), top.get("domain", "—"), top.get("count", 0)))
    else:
        out.append("本轮样本未捕获到可解析的引用来源 URL，引用维度未计分，建议采样时记录平台展示的来源链接。")
    if m["site_readiness"].get("available"):
        sr = m["site_readiness"]
        out.append("网站 AI 就绪度体检 %s/100（%s 级），未通过 %d 项确定性检查。" % (sr["score"], sr["grade"], len(sr["failed_checks"])))
    if smp.get("min_detectable_diff_pp_mention"):
        out.append("按本期样本量，复测时提及率变化需超过约 %.1f 个百分点才可视为超出 95%% 抽样波动（粗略近似）。" % smp["min_detectable_diff_pp_mention"])
    return out


def build_md_report(profile, m, actions, qm, validation, advisor_text, chain_info=None, evidence_rows=None):
    L = []
    brand = m["brand"]
    sc, ov, smp = m["scores"], m["overall"], m["sample"]
    L.append("# %s · AI 可见度（GEO）审计报告" % brand)
    L.append("")
    L.append("- 采样窗口：%s ~ %s" % (m["window"]["start"], m["window"]["end"]))
    L.append("- 样本：%d / %d 条（覆盖率 %s）；%d 个问题 × %d 个平台 × %d 轮" % (
        smp["valid_runs"], smp["planned_runs"], pct_str(smp["coverage"]), smp["query_count"], smp["engine_count"], smp["rounds"]))
    L.append("- 样本覆盖档位：%s（非统计置信水平）；引擎：%s" % (smp["confidence_label"], "、".join(smp["engines"])))
    if m.get("is_demo"):
        L.append("- **演示合成数据（非真实采样）**：本报告由脚本合成的演示回答生成，仅用于展示格式与流程，不代表任何真实品牌或真实 AI 回答。")
    L.append("- 生成工具：geo-brand-visibility-audit v%s；评分口径：%s（快照 %s，指纹 %s）" % (VERSION, RUBRIC_VERSION, RUBRIC_SNAPSHOT, RUBRIC_SHORT))
    if chain_info and chain_info.get("digest"):
        L.append("- 证据链：%s…（%s；%d 条回答记录，%d 个附件）" % (
            chain_info["digest"][:12], "已复核通过" if chain_info.get("verified") else "未通过复核", chain_info.get("entries", 0), chain_info.get("artifacts", 0)))
    L.append("")
    L.append("## 一页结论")
    L.append("")
    for f in build_findings(m):
        L.append("- " + f)
    L.append("")
    L.append("## 核心指标")
    L.append("")
    L.append("| 指标 | 数值 | 说明 |")
    L.append("|---|---|---|")
    L.append("| 可见度指数 | %s | %s 级；样本覆盖档位 %s |" % (
        ("%.1f" % sc["index"]) if sc["index"] is not None else "样本不足", sc["grade"], sc["confidence_label"]))
    L.append("| 品牌提及率 | %s | 被提及 %d/%d 条回答 |" % (pct_ci(ov["mention_rate"]), ov["mention_rate"]["numerator"], ov["mention_rate"]["denominator"]))
    L.append("| 首提率 | %s | 被提及样本中品牌最早出现 %d 次 |" % (pct_ci(ov["first_mention_rate"]), ov["first_mention_rate"]["numerator"]))
    L.append("| 平均位次（被提及时） | %s | 追踪 %d 个品牌，1 为最早出现 |" % (
        ("%.2f" % ov["avg_position_when_mentioned"]) if ov["avg_position_when_mentioned"] is not None else "—", ov["tracked_entities"]))
    L.append("| 竞品声量份额 SoV | %s | 品牌被提及次数 / 追踪品牌合计 |" % pct_str(ov["share_of_voice"]))
    L.append("| 自有信源引用率 | %s | 有引用数据的回答中含自有域名 |" % pct_str(ov["owned_citation_rate"]["value"]))
    L.append("| 自有 URL 占比 | %s | 自有域名 URL / 全部引用 URL（%d 条） |" % (pct_str(ov["owned_citation_share"]), ov["total_cited_urls"]))
    L.append("| 问题覆盖（加权） | %s | 有提及的问题 %d/%d |" % (
        pct_str(ov["question_coverage"]["weighted_rate"]), ov["question_coverage"]["covered_questions"], ov["question_coverage"]["total_questions"]))
    L.append("| 跨引擎覆盖 | %s | 有提及的平台 %d/%d |" % (
        pct_str(ov["engine_breadth"]["rate"]), ov["engine_breadth"]["engines_mentioned"], ov["engine_breadth"]["engines_with_data"]))
    L.append("")
    L.append("## 审计维度评分")
    L.append("")
    L.append("| 维度 | 权重 | 得分 | 证据 |")
    L.append("|---|---:|---:|---|")
    for d in sc["dimensions"]:
        L.append("| %s %s | %d | %s | %s |" % (d["id"], d["name"], d["weight"], ("%.1f" % d["score"]) if d["available"] else "不可用", d["evidence"].replace("|", "/")))
    L.append("")
    L.append("> 权重合计 100；不可用维度按可用权重归一化（当前可用权重合计 %d）。%s" % (sc["weights_available_sum"], sc["note"]))
    L.append("")
    L.append("## 分平台表现")
    L.append("")
    L.append("| 平台 | 样本 | 提及率（95% CI） | 首提率 | 自有引用率 | SoV | 平均位次 | 备注 |")
    L.append("|---|---:|---|---|---|---|---:|---|")
    for e in m["per_engine"]:
        L.append("| %s | %d | %s | %s | %s | %s | %s | %s |" % (
            e["engine"], e["runs"], pct_ci(e["mention_rate"]), pct_str(e["first_mention_rate"]["value"]),
            pct_str(e["owned_citation_rate"]["value"]) if e["owned_citation_rate"] else "—",
            pct_str(e["sov"]), ("%.2f" % e["avg_position"]) if e["avg_position"] is not None else "—",
            "低样本" if e["low_sample"] else ""))
    L.append("")
    L.append("## 平台端差异与采样口径（v1.2.0）")
    L.append("")
    L.append("同一平台在 App/网页、登录/未登录、不同会话状态下回答可能不同。本节按 `engine` 字段如实记录本次采样，不推断具体端行为，也不跨端外推。")
    L.append("")
    L.append("| 平台 | 样本 | 提及率（95% CI） | 自有引用率 | 采样口径提醒 |")
    L.append("|---|---:|---|---|---|")
    for r in engine_end_rows(m):
        L.append("| %s%s | %d | %s | %s | %s |" % (
            r["engine"], "（低样本）" if r["low_sample"] else "", r["runs"], r["mention"], r["citation"], r["note"]))
    L.append("")
    L.append("## 分意图阶段")
    L.append("")
    L.append("| 阶段 | 问题数 | 样本 | 提及率 | 覆盖问题 |")
    L.append("|---|---:|---:|---|---:|")
    for s in m["per_stage"]:
        L.append("| %s | %d | %d | %s | %d/%d |" % (s["label"], s["questions"], s["runs"], pct_ci(s["mention_rate"]), s["covered_questions"], s["questions"]))
    L.append("")
    L.append("## 高价值失分与薄弱问题")
    L.append("")
    gaps = sorted(qm, key=lambda q: (0 if q["lost"] else 1, -q["intent_weight"], q["query_id"]))
    L.append("| 问题 | 阶段 | 权重 | 提及/样本 | 竞品出现样本 | 被引用第三方域名（前3） | 问题原文 |")
    L.append("|---|---|---:|---|---:|---|---|")
    for q in gaps:
        doms = "、".join("%s(%d)" % (d["domain"], d["count"]) for d in q["top_third_party_domains"]) or "—"
        L.append("| %s%s | %s | %.1f | %d/%d | %d | %s | %s |" % (
            q["query_id"], "（失分）" if q["lost"] else ("（薄弱）" if q["weak"] else ""), q["stage_label"], q["intent_weight"],
            q["brand_mention_runs"], q["runs"], q["competitor_mention_runs"], doms, q["query_text"].replace("|", "/")))
    L.append("")
    qcm = query_competitor_rows(m, evidence_rows)
    L.append("## 逐问题竞品对位（v1.2.0）")
    L.append("")
    L.append("同一 `query_id` 下品牌与各竞品的提及率并列展示；仅做并列与失分标识，不做统计显著性推断。逐条证据见 `evidence_answers.csv` 的 `competitors_mentioned` 列。")
    L.append("")
    comps = qcm["competitors"]
    head = "| 问题 | 阶段 | 权重 | 本品牌 | " + " | ".join(comps) + " | 竞品合计样本 | 状态 |"
    L.append(head)
    L.append("|---" * (6 + len(comps)) + "|")
    for r in qcm["rows"]:
        rate_cells = " | ".join(r["comp_rates"].get(c, "—") for c in comps) if comps else "—"
        state = "失分" if r["lost"] else ("薄弱" if r["weak"] else "—")
        L.append("| %s | %s | %.1f | %s（%d/%d） | %s | %d | %s |" % (
            r["query_id"], r["stage"], r["weight"], r["brand_rate"], r["brand_runs"], r["runs"], rate_cells, r["comp_runs"], state))
    L.append("")
    if not all(r["evidence_ok"] for r in qcm["rows"]):
        L.append("> 注：部分问题缺少逐条回答证据，逐竞品列显示 `—`；请确认 `evidence_answers.csv` 完整后重新生成报告。")
        L.append("")
    L.append("## 引用信源结构")
    L.append("")
    L.append("| 类别 | URL 数 | 占比 |")
    L.append("|---|---:|---:|")
    for c in m["citations"]["by_category"]:
        L.append("| %s（%s） | %d | %s |" % (c["label"], c["category"], c["urls"], pct_str(c["share"])))
    if not m["citations"]["by_category"]:
        L.append("| — | 0 | — |")
    L.append("")
    L.append("| 域名 | 类别 | 次数 | 占比 |")
    L.append("|---|---|---:|---:|")
    for d in m["citations"]["top_domains"]:
        L.append("| %s | %s | %d | %s |" % (d["domain"], d["label"], d["count"], pct_str(d["share"])))
    L.append("")
    if m["tone"].get("available"):
        L.append("## 口碑基调（模型标注，未计入指数）")
        L.append("")
        L.append("已标注 %d 条被提及回答：" % m["tone"]["labeled_runs"] + "；".join(
            "%s %d" % (TONE_LABELS[k], v) for k, v in m["tone"]["counts"].items()))
        L.append("")
    L.append("## 网站 AI 就绪度")
    L.append("")
    sr = m["site_readiness"]
    if sr.get("available"):
        L.append("**%s / 100（%s 级）** · %s · 抓取 %s 页" % (sr["score"], sr["grade"], sr["url"], sr["pages_crawled"]))
        L.append("")
        L.append("| 检查项 | 结果 | 得分 | 说明 |")
        L.append("|---|---|---:|---|")
        for c in sr["checks"]:
            L.append("| %s | %s | %s/%s | %s |" % (c["id"], "通过" if c["passed"] else "未通过", c["earned"], c["points"], c["detail"].replace("|", "/")))
        cc = sr.get("crawl_checks") or []
        if cc:
            L.append("")
            L.append("**联网抓取检查（27 项）**：%s / 100（%s 级），%s/27 通过" % (
                sr.get("crawl_score"), sr.get("crawl_grade"), sr.get("crawl_passed")))
            L.append("")
            L.append("| 检查项 | 结果 | 说明 |")
            L.append("|---|---|---|")
            for c in cc:
                L.append("| %s | %s | %s |" % (c["id"], "通过" if c["passed"] else "未通过", c["detail"].replace("|", "/")))
        L.append("")
        L.append("> 站点就绪度是确定性规则体检，不是 AI 回答中的实测可见度，也不保证被引用。联网抓取检查基于单次真实 HTTP 观察，站点状态变化后需重新体检。")
    else:
        L.append("未执行站点就绪度体检（可选）。可在有公开官网时运行 site_audit.py 生成 site_audit.json 后重新出报告。")
    L.append("")
    L.append("## 优化行动清单")
    L.append("")
    L.append("| 优先级 | 动作 | 证据 | 目标问题 | 负责 | 投入 | 预期信号（非承诺） | 复测天数 | 手册 |")
    L.append("|---|---|---|---|---|---|---|---:|---|")
    for a in actions:
        L.append("| %s | %s（%s） | %s | %s | %s | %s | %s | %d | %s |" % (
            a["priority"], a["title"].replace("|", "/"), a["action_code"], a["evidence"].replace("|", "/"),
            a["target_questions"] or "全站", a["owner"], a["effort"], a["expected_signal"].replace("|", "/"),
            a["verify_after_days"], a["ref"]))
    L.append("")
    L.append("动作说明：")
    L.append("")
    for i, a in enumerate(actions, 1):
        L.append("%d. **%s**：%s" % (i, a["title"], a["detail"]))
    L.append("")
    L.append("## 顾问解读（模型撰写，仅解释不改判定）")
    L.append("")
    L.append(advisor_text.strip() if (advisor_text and advisor_text.strip()) else "（未提供顾问解读。可由交付顾问依据 metrics.json 与 action_plan.csv 补充，不得引入报告之外的数字或绝对化承诺。）")
    L.append("")
    L.append("## 证据链与可复核性")
    L.append("")
    if chain_info and chain_info.get("digest"):
        c_ok = chain_info.get("verified")
        L.append("- 证据链文件：evidence_chain.json；封存 %d 条回答记录、%d 个附件（artifacts/ 目录，可选）；chain_digest = `%s`。" % (
            chain_info.get("entries", 0), chain_info.get("artifacts", 0), chain_info["digest"]))
        L.append("- 独立复核结果：%s（复核明细见 verify_result.json）。" % ("通过" if c_ok else "未通过" + ("（%s）" % chain_info["reason"] if chain_info.get("reason") else "")))
        L.append("- 复核方式：`python <技能目录>/scripts/geo_audit.py verify --dir <客户目录>`；逐条重算回答记录（answer_id、query_id、engine、round、sampled_at、answer_text、cited_urls、source_capture、screenshot_note、operator_note）与附件 sha256，并复算 chain_digest；任何一条被改动都会导致复核失败并指出条目。")
        L.append("- 边界：证据链只证明交付时的回答记录与附件同封存时逐字节一致，用于发现事后改动；不证明平台回答内容真实、不证明附件内容真实，也不代表任何平台会引用或推荐品牌。")
    else:
        L.append("未找到 evidence_chain.json：请运行 analyze 与 verify 后再生成报告；未复核的报告不可交付。")
    L.append("")
    L.append("## 方法、区间与免责声明")
    L.append("")
    for p in methodology_paragraphs(m):
        L.append(p)
        L.append("")
    L.append("---")
    L.append("")
    L.append("证据文件：evidence_answers.csv（逐条回答的引擎、时间、提及、引用与基调标注）、question_matrix.csv（问题级矩阵）、metrics.json（全部指标数值与评分口径指纹）、action_plan.csv（行动清单）、evidence_chain.json / verify_result.json（证据链与复核结果）。报告中的每个数字均可追溯到这些文件。")
    L.append("")
    return "\n".join(L)


def methodology_paragraphs(m):
    smp = m["sample"]
    return [
        "**抽样方法**：本报告基于操作者在各 AI 平台公开界面按固定问题集逐题提问、记录原始回答后的抽样数据（%d 个问题 × %d 个平台 × %d 轮，有效样本 %d 条，计划覆盖率 %s）。回答原文、引擎、采样时间与引用 URL 均保存在证据文件中。这是便利抽样，不是概率抽样：样本量提高不等于结论能外推到全部用户、全部时段或平台后台；同题多轮与同平台内结果可能相关。这不是全网全量监测。" % (
            smp["query_count"], smp["engine_count"], smp["rounds"], smp["valid_runs"], pct_str(smp["coverage"])),
        "**指标定义**：提及率 = 提到品牌（含已登记别名）的回答数 / 有效回答数；首提率 = 品牌在追踪品牌中最早出现的回答占比；位次 = 品牌在回答中首次出现顺序（1 为最早）；SoV = 品牌被提及回答数 / 追踪品牌被提及回答数之和；自有引用率 = 含品牌自有域名 URL 的回答数 / 有引用数据的回答数；问题覆盖按问题意向权重加权。",
        "**区间与噪声（近似口径）**：AI 回答具有非确定性，受模型版本、时间、登录状态与上下文影响。比率均附样本量与 95%% Wilson 区间——该区间按独立伯努利试验近似，而本样本含同题多轮与同平台重复采样，实际相关性可能使区间偏窄，应作为波动量级参考而非严格统计结论。「本期样本覆盖档位」为「%s」（由有效样本量与计划覆盖率决定，是覆盖充分性的分级，不是统计置信水平）。复测须使用同一问题集、平台与轮次；按本样本量，提及率变化需超过约 %s 个百分点才超出该近似噪声带，且不应以单条回答下结论。趋势对比按各指标自身噪声带判定，无样本量指标只陈述变化。" % (
            smp["confidence_label"], ("%.1f" % smp["min_detectable_diff_pp_mention"]) if smp.get("min_detectable_diff_pp_mention") is not None else "—"),
        "**指数说明**：可见度指数（0-100）是本工具内部诊断指数，七个维度权重固定公开（%s，口径 %s / 快照 %s / 指纹 %s），不可用维度按可用权重归一化；它用于同一客户跨期对比，不是任何 AI 平台的排名，不预测流量、转化或营收。口碑基调未计入指数，仅作定性参考。" % (
            "/".join(str(DIM_WEIGHT[d]) for d in ("D1", "D2", "D3", "D4", "D5", "D6", "D7")), RUBRIC_VERSION, RUBRIC_SNAPSHOT, RUBRIC_SHORT),
        "**证据链与复核**：analyze 将每条回答记录与 artifacts/ 附件封存为 evidence_chain.json（逐条 sha256 + chain_digest），verify 由脚本独立重算并写 verify_result.json；报告只引用评分口径与证据链指纹，不写运行时刻。证据链只证明交付文件与封存时一致，不证明平台回答内容真实。",
        "**顾问解读**：由模型依据 metrics.json 与 action_plan.csv 撰写，只解释不改判定；其中引用的百分比/指数须与 metrics 一致并绑定本报告行动编号，check 会校验数字出处与动作编号。",
        "**免责声明**：本报告不承诺任何 AI 平台上的排名、收录、推荐或引用结果，也不构成投资、法律或合规意见。任何优化动作均需遵守平台规则与广告法；禁止刷量、买榜、伪造口碑等违规操作。引用第三方域名仅用于信源结构分析，不代表对其内容的背书。",
    ]


def md_lite(text):
    """Tiny safe markdown subset renderer: headings, bullets, bold, paragraphs."""
    text = (text or "").replace("\r\n", "\n")
    out, para, in_ul = [], [], False

    def inline(s):
        s = esc(s)
        return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)

    def flush_para():
        if para:
            out.append("<p>" + inline(" ".join(x.strip() for x in para)) + "</p>")
            del para[:]

    def close_ul():
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    for raw in text.split("\n"):
        s = raw.rstrip()
        if not s.strip():
            flush_para(); close_ul(); continue
        if s.startswith("### "):
            flush_para(); close_ul(); out.append("<h5>" + inline(s[4:]) + "</h5>")
        elif s.startswith("## "):
            flush_para(); close_ul(); out.append("<h4>" + inline(s[3:]) + "</h4>")
        elif s.startswith("# "):
            flush_para(); close_ul(); out.append("<h4>" + inline(s[2:]) + "</h4>")
        elif re.match(r"^[-*]\s+", s):
            flush_para()
            if not in_ul:
                out.append("<ul>"); in_ul = True
            out.append("<li>" + inline(re.sub(r"^[-*]\s+", "", s)) + "</li>")
        elif re.match(r"^\d+[.)]\s+", s):
            flush_para(); close_ul(); out.append("<p class=num>" + inline(s) + "</p>")
        else:
            close_ul(); para.append(s)
    flush_para(); close_ul()
    return "\n".join(out)


# --------------------------------------------------------------------------
# Report extensions: platform-end notes, query-level competitor matrix, radar chart,
# print-ready HTML. All derived from existing metrics.json; no new sampling
# fields and no third-party dependencies.
# --------------------------------------------------------------------------
ENGINE_END_NOTES = {
    "豆包": "豆包 App 与网页版、不同登录状态下的回答可能不同；本报告按 engine 字段记录，不推断具体端行为。",
    "腾讯元宝": "元宝手机端与网页端在引用展示上可能有差异；以本次采样界面为准，不跨端外推。",
    "DeepSeek": "DeepSeek 是否展示引用来源随版本与设置变化；source_capture 只记录本次所见。",
    "Kimi": "Kimi 的联网与引用展示受会话设置影响；同问多轮结果可能不同，已按 round 分列。",
    "通义千问": "通义千问不同入口的回答策略可能不同；结论仅适用于本次采样入口。",
}
ENGINE_NOTE_GENERIC = "同一平台不同端（App/网页、登录/未登录）与不同轮次的回答可能不同；本报告按 engine 与 round 字段如实记录，不推断端行为，也不跨端外推。"


def engine_end_rows(m):
    """平台端差异明细：逐平台给出关键率值 + 采样口径提醒。"""
    rows = []
    for e in m.get("per_engine") or []:
        eng = e["engine"]
        note = ENGINE_END_NOTES.get(eng, ENGINE_NOTE_GENERIC)
        rows.append({
            "engine": eng,
            "runs": e["runs"],
            "mention": pct_ci(e["mention_rate"]),
            "citation": pct_str(e["owned_citation_rate"]["value"]) if e["owned_citation_rate"] else "—",
            "low_sample": bool(e.get("low_sample")),
            "note": note,
        })
    return rows


def query_competitor_rows(m, evidence_rows=None):
    """逐问题竞品对位：同一 query_id 下品牌与每个竞品的并列提及表现。

    evidence_rows 为 evidence_answers.csv 的行（含 query_id / competitors_mentioned）；
    缺失时退化为只显示品牌提及率与竞品合计，逐竞品列显示 —，并注明证据不足。
    """
    comps = [c["name"] for c in (m.get("competitors") or [])]
    brand = m["brand"]
    per_q = {}
    for r in (evidence_rows or []):
        qid = str(r.get("query_id") or "")
        if not qid:
            continue
        slot = per_q.setdefault(qid, {"n": 0, "counts": {c: 0 for c in comps}})
        slot["n"] += 1
        named = [x.strip() for x in str(r.get("competitors_mentioned") or "").split("|") if x.strip()]
        for c in comps:
            if c in named:
                slot["counts"][c] += 1
    rows = []
    for q in m.get("questions") or []:
        qid = q["query_id"]
        slot = per_q.get(qid)
        rates = {}
        for c in comps:
            if slot and slot["n"]:
                rates[c] = pct_str(round(slot["counts"][c] / slot["n"], 4))
            else:
                rates[c] = "—"
        rows.append({
            "query_id": qid,
            "query_text": q["query_text"],
            "stage": q["stage_label"],
            "weight": q["intent_weight"],
            "brand_runs": q["brand_mention_runs"],
            "runs": q["runs"],
            "brand_rate": pct_ci(q["mention_rate"]),
            "comp_runs": q["competitor_mention_runs"],
            "lost": bool(q.get("lost")),
            "weak": bool(q.get("weak")),
            "competitors": comps,
            "comp_rates": rates,
            "evidence_ok": bool(slot and slot["n"]),
        })
    return {"brand": brand, "competitors": comps, "rows": rows}


def radar_svg(m, size=300):
    """纯标准库 SVG 雷达图：把 scores.dimensions 的 7 维得分画成可读多边形。

    零依赖、零外链、可内联到 HTML/打印版；不可用维度以灰点表示，不假造分数。
    """
    dims = [d for d in (m.get("scores") or {}).get("dimensions") or []]
    if not dims:
        return ""
    n = len(dims)
    cx = cy = size / 2.0
    r = size * 0.34
    import math

    def pt(i, val):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        rr = r * (max(0.0, min(100.0, val)) / 100.0)
        return (cx + rr * math.cos(ang), cy + rr * math.sin(ang))

    def fxy(p):
        return "%.1f,%.1f" % p

    out = ['<svg class="radar" viewBox="0 0 %d %d" role="img" aria-label="七维可见度雷达图" xmlns="http://www.w3.org/2000/svg">' % (size, size)]
    # concentric rings
    for lvl in (25, 50, 75, 100):
        pts = " ".join(fxy(pt(i, lvl)) for i in range(n))
        out.append('<polygon points="%s" fill="none" stroke="#e2e8f0" stroke-width="1"/>' % pts)
    for i in range(n):
        x, y = pt(i, 100)
        out.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#e2e8f0" stroke-width="1"/>' % (cx, cy, x, y))
    avail = [d for d in dims if d.get("available") and isinstance(d.get("score"), (int, float))]
    if avail:
        pts = " ".join(fxy(pt(i, d["score"])) for i, d in enumerate(dims) if d.get("available") and isinstance(d.get("score"), (int, float)))
        # 注意：多边形顶点需按原始维度顺序，不可用维度以 0 处理但用灰点标注
        seq = [(i, d["score"]) for i, d in enumerate(dims) if d.get("available") and isinstance(d.get("score"), (int, float))]
        if len(seq) == n:
            out.append('<polygon points="%s" fill="rgba(37,99,235,0.16)" stroke="#2563eb" stroke-width="2"/>' % " ".join(fxy(pt(i, v)) for i, v in seq))
        else:
            out.append('<polygon points="%s" fill="rgba(37,99,235,0.16)" stroke="#2563eb" stroke-width="2"/>' % pts)
    for i, d in enumerate(dims):
        x, y = pt(i, 100)
        lx, ly = pt(i, 122)
        out.append('<text x="%.1f" y="%.1f" font-size="10" fill="#475569" text-anchor="middle" dominant-baseline="middle">%s</text>' % (lx, ly, esc(d.get("id", ""))))
        if d.get("available") and isinstance(d.get("score"), (int, float)):
            px, py = pt(i, d["score"])
            out.append('<circle cx="%.1f" cy="%.1f" r="3" fill="#2563eb"/>' % (px, py))
        else:
            out.append('<circle cx="%.1f" cy="%.1f" r="2.5" fill="#94a3b8"/>' % (cx, cy))
    out.append("</svg>")
    return "".join(out)


def print_css():
    """A4 打印样式：注入到现有 HTML 报告，浏览器打印为 PDF 即得到可交付 PDF。"""
    return """
@page{size:A4;margin:16mm 14mm 18mm}
@media print{
  html,body{background:#fff!important;font-size:10.5pt}
  .wrap{max-width:none;padding:0}
  .hero{background:#0f172a!important;color:#fff!important;border-radius:0;padding:14mm 0 8mm}
  section{border:0;border-top:1px solid #cbd5e1;border-radius:0;padding:10px 0;margin-top:10px;box-shadow:none;break-inside:auto}
  .card{box-shadow:none;break-inside:avoid}
  h2{break-after:avoid}h3{break-after:avoid}
  table{font-size:9pt}thead{display:table-header-group}tr{break-inside:avoid}
  .chart,.two{break-inside:avoid}
  .metric,.score{break-inside:avoid}
  .disclaimer{break-before:auto}
  footer{break-before:auto}
  a{text-decoration:none;color:inherit}
}
"""


def build_print_html(html_text):
    """在原 HTML 报告基础上注入 A4 打印样式，输出 report.print.html。"""
    marker = "</style>"
    if marker not in html_text:
        raise ValueError("E-PRINT-HTML: 报告缺少 </style> 标记")
    return html_text.replace(marker, print_css() + marker, 1)


REPORT_CSS = """
:root{--ink:#0f172a;--muted:#5b6b82;--bg:#f3f6fb;--card:#ffffff;--line:#e3e9f2;--accent:#1d4ed8;--teal:#0f766e;--amber:#b45309;--red:#b91c1c;--green:#15803d}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font-family:"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",system-ui,-apple-system,Segoe UI,sans-serif;line-height:1.65;font-size:14.5px}
.wrap{max-width:1000px;margin:0 auto;padding:28px 22px 48px}
.hero{background:linear-gradient(135deg,#0f172a 0%,#1e3a8a 62%,#0f766e 100%);color:#fff;border-radius:18px;padding:30px 30px 26px;box-shadow:0 12px 30px rgba(15,23,42,.16)}
.eyebrow{font-size:12px;letter-spacing:.16em;opacity:.82;text-transform:uppercase;margin-bottom:8px}
.hero h1{margin:0 0 14px;font-size:30px;line-height:1.25;font-weight:750}
.meta-row{display:flex;flex-wrap:wrap;gap:8px}
.chip{background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.22);border-radius:99px;padding:4px 11px;font-size:12px;color:#eef4ff}
.demo-banner{margin-top:14px;background:#fef3c7;color:#7c2d12;border:1px solid #f59e0b;border-radius:10px;padding:9px 12px;font-size:12.5px;font-weight:600}
section{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px 24px;margin-top:18px;box-shadow:0 3px 10px rgba(15,23,42,.04)}
h2{font-size:18px;margin:0 0 14px;padding-left:11px;border-left:4px solid var(--accent);line-height:1.3}
h3{font-size:15px;margin:18px 0 8px}
.small,.muted{color:var(--muted);font-size:12.5px}
.grid{display:grid;grid-template-columns:repeat(12,1fr);gap:14px;margin-top:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px 18px;box-shadow:0 3px 10px rgba(15,23,42,.04)}
.score{grid-column:span 4;background:linear-gradient(160deg,#ffffff 0%,#eef4ff 100%);border-color:#c7d7fe}
.metric{grid-column:span 2;min-height:118px}.metric.wide{grid-column:span 3}
.card .k{font-size:12px;color:var(--muted);letter-spacing:.02em}
.card .v{font-size:27px;font-weight:760;margin:4px 0 2px;letter-spacing:-.01em}
.card .s{font-size:11.5px;color:var(--muted);line-height:1.45}
.score .v{font-size:46px;line-height:1.05}
.grade{display:inline-block;font-size:13px;font-weight:700;border-radius:8px;padding:2px 9px;margin-left:6px;vertical-align:middle}
.g-A,.g-B{background:#dcfce7;color:#166534}.g-C{background:#fef3c7;color:#92400e}.g-D,.g-E{background:#fee2e2;color:#991b1b}.g-NA{background:#e2e8f0;color:#334155}
.findings{margin:0;padding-left:19px}.findings li{margin:7px 0}
table{width:100%;border-collapse:collapse;font-size:12.8px;margin-top:6px}
th,td{border-bottom:1px solid var(--line);padding:8px 8px;text-align:left;vertical-align:top}
th{background:#f8fafc;color:#334155;font-weight:650;font-size:12px;white-space:nowrap}
td.num,th.num{text-align:right;white-space:nowrap}
.tablewrap{overflow-x:auto}
.bar{background:#eef2f7;border-radius:99px;height:7px;min-width:74px;overflow:hidden}
.bar>span{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,#2563eb,#0d9488)}
.pill{display:inline-block;border-radius:99px;padding:1px 8px;font-size:11.5px;font-weight:650;white-space:nowrap}
.p0{background:#fee2e2;color:#991b1b}.p1{background:#fef3c7;color:#92400e}.p2{background:#e0f2fe;color:#075985}
.ok{color:var(--green);font-weight:650}.bad{color:var(--red);font-weight:650}
.two{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.action{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-top:10px;background:#fcfdff}
.action .t{font-weight:700;font-size:14px}.action .d{font-size:12.8px;color:#334155;margin-top:4px}
.action .e{font-size:12px;color:var(--muted);margin-top:5px}
.advisor p{margin:8px 0}.advisor h4{margin:14px 0 6px;font-size:14.5px}.advisor ul{margin:6px 0 6px 20px}.advisor li{margin:4px 0}
.radar-wrap{display:grid;grid-template-columns:minmax(240px,340px) 1fr;gap:24px;align-items:center}
.radar{width:100%;max-width:340px;height:auto;display:block}
.radar-legend table{font-size:12.5px}.radar-note{font-size:11.5px;color:var(--muted);margin-top:8px;line-height:1.5}
@media (max-width:860px){.radar-wrap{grid-template-columns:1fr}}
.disclaimer p{font-size:12.6px;color:#334155;margin:7px 0}
footer{color:var(--muted);font-size:11.5px;margin-top:18px;text-align:center}
@media (max-width:860px){.score{grid-column:span 12}.metric,.metric.wide{grid-column:span 6}.two{grid-template-columns:1fr}.hero h1{font-size:24px}}
@media print{body{background:#fff}.wrap{max-width:none;padding:0}section,.card,.hero{box-shadow:none;break-inside:avoid}.hero{-webkit-print-color-adjust:exact;print-color-adjust:exact}section{break-inside:auto}}
"""


def build_html_report(profile, m, actions, qm, validation, advisor_text, chain_info=None, evidence_rows=None):
    brand = esc(m["brand"])
    sc, ov, smp = m["scores"], m["overall"], m["sample"]
    idx_txt = ("%.1f" % sc["index"]) if sc["index"] is not None else "N/A"
    grade_cls = "g-" + (sc["grade"] if sc["grade"] in ("A", "B", "C", "D", "E") else "NA")
    H = []
    H.append('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">')
    H.append("<title>GEO 品牌 AI 可见度审计报告 · %s</title><style>%s</style></head><body><div class=\"wrap\">" % (brand, REPORT_CSS))
    H.append('<header class="hero"><div class="eyebrow">GEO · Brand AI Visibility Audit</div>')
    H.append("<h1>%s · AI 可见度审计报告</h1>" % brand)
    H.append('<div class="meta-row"><span class="chip">采样窗口 %s ~ %s</span><span class="chip">有效样本 %d / %d（%s）</span><span class="chip">%d 问题 × %d 平台 × %d 轮</span><span class="chip">覆盖档位：%s</span>%s</div>' % (
        esc(m["window"]["start"]), esc(m["window"]["end"]), smp["valid_runs"], smp["planned_runs"], esc(pct_str(smp["coverage"])),
        smp["query_count"], smp["engine_count"], smp["rounds"], esc(smp["confidence_label"]),
        ('<span class="chip">证据链：%s · %s…</span><span class="chip">评分口径：%s</span>' % (
            "已复核" if (chain_info and chain_info.get("verified")) else "未复核",
            esc((chain_info or {}).get("digest", "")[:12]), esc(RUBRIC_VERSION))) if chain_info is not None else ""))
    if m.get("is_demo"):
        H.append('<div class="demo-banner">演示合成数据（非真实采样）：本报告由脚本合成的演示回答生成，仅用于展示报告格式与交付流程，不代表任何真实品牌或真实 AI 回答。</div>')
    H.append("</header>")

    # score + metric cards
    H.append('<div class="grid">')
    H.append('<div class="card score"><div class="k">AI 可见度指数（内部诊断）</div><div class="v">%s<span class="grade %s">%s 级</span></div><div class="s">样本覆盖档位：%s（非统计置信水平）。权重固定的内部诊断指数，用于同一客户跨期对比，不是平台排名，也不预测流量或营收。</div></div>' % (
        idx_txt, grade_cls, esc(sc["grade"]), esc(sc["confidence_label"])))
    cards = [
        ("品牌提及率", pct_str(ov["mention_rate"]["value"]), "95%% CI %s–%s · n=%d" % (pct_str(ov["mention_rate"]["ci95"][0]), pct_str(ov["mention_rate"]["ci95"][1]), ov["mention_rate"]["denominator"])),
        ("首提率", pct_str(ov["first_mention_rate"]["value"]), "被提及时最早出现"),
        ("竞品声量份额 SoV", pct_str(ov["share_of_voice"]), "对比 %d 个竞品" % (ov["tracked_entities"] - 1)),
        ("自有信源引用率", pct_str(ov["owned_citation_rate"]["value"]), "引用覆盖率 %s" % pct_str(ov["citation_data_coverage"])),
        ("高意图问题覆盖", pct_str(ov["question_coverage"]["weighted_rate"]), "%d/%d 个问题有提及" % (ov["question_coverage"]["covered_questions"], ov["question_coverage"]["total_questions"])),
        ("跨引擎覆盖", pct_str(ov["engine_breadth"]["rate"]), "%d/%d 个平台有提及" % (ov["engine_breadth"]["engines_mentioned"], ov["engine_breadth"]["engines_with_data"])),
        ("零提及问题", "%d" % ov["lost_questions"], "其中 %d 个有竞品被提及" % ov["lost_questions_with_competitor"]),
        ("引用 URL 总数", "%d" % ov["total_cited_urls"], "去重后逐条统计"),
    ]
    for ci, (k, v, s) in enumerate(cards):
        extra = " wide" if ci >= 4 else ""
        H.append('<div class="card metric%s"><div class="k">%s</div><div class="v">%s</div><div class="s">%s</div></div>' % (extra, esc(k), esc(v), esc(s)))
    H.append("</div>")

    # v1.3.0: 七维雷达图 + 图例（纯 SVG，零依赖）
    radar = radar_svg(m)
    if radar:
        H.append('<section class="radar-section"><h2>七维可见度画像</h2><div class="radar-wrap">%s<div class="radar-legend"><table><thead><tr><th>维度</th><th>权重</th><th class="num">得分</th></tr></thead><tbody>' % radar)
        for d in sc["dimensions"]:
            dv = "%.1f" % d["score"] if d.get("available") and isinstance(d.get("score"), (int, float)) else "不可用"
            H.append('<tr><td>%s %s</td><td>%s%%</td><td class="num">%s</td></tr>' % (esc(d["id"]), esc(d["name"]), d["weight"], dv))
        H.append('</tbody></table><p class="radar-note">雷达图为内部诊断画像，非平台排名；不可用维度以灰点表示，不参与指数计算。</p></div></div></section>')

    # findings
    H.append("<section><h2>一页结论</h2><ul class=\"findings\">")
    for f in build_findings(m):
        H.append("<li>%s</li>" % esc(f))
    H.append("</ul></section>")

    # dimensions
    H.append("<section><h2>审计维度评分</h2><div class=\"tablewrap\"><table><thead><tr><th>维度</th><th class=\"num\">权重</th><th class=\"num\">得分</th><th style=\"width:16%\">水平</th><th>证据</th></tr></thead><tbody>")
    for d in sc["dimensions"]:
        if d["available"]:
            score_cell = "%.1f" % d["score"]
            bar = '<div class="bar"><span style="width:%d%%"></span></div>' % max(0, min(100, int(round(d["score"]))))
        else:
            score_cell = "不可用"; bar = '<span class="muted">数据不足</span>'
        H.append("<tr><td><b>%s</b> %s</td><td class=\"num\">%d</td><td class=\"num\">%s</td><td>%s</td><td>%s</td></tr>" % (
            esc(d["id"]), esc(d["name"]), d["weight"], score_cell, bar, esc(d["evidence"])))
    H.append("</tbody></table></div><p class=\"small\">%s（当前可用权重合计 %d）。</p>" % (esc(sc["note"]), sc["weights_available_sum"]))
    H.append("</section>")

    # per engine
    H.append("<section><h2>分平台表现</h2><div class=\"tablewrap\"><table><thead><tr><th>平台</th><th class=\"num\">样本</th><th>提及率（95% CI）</th><th>首提率</th><th>自有引用率</th><th>SoV</th><th class=\"num\">平均位次</th><th>备注</th></tr></thead><tbody>")
    for e in m["per_engine"]:
        H.append("<tr><td><b>%s</b></td><td class=\"num\">%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class=\"num\">%s</td><td>%s</td></tr>" % (
            esc(e["engine"]), e["runs"], esc(pct_ci(e["mention_rate"])), esc(pct_str(e["first_mention_rate"]["value"])),
            esc(pct_str(e["owned_citation_rate"]["value"]) if e["owned_citation_rate"] else "—"),
            esc(pct_str(e["sov"])), ("%.2f" % e["avg_position"]) if e["avg_position"] is not None else "—",
            "低样本（仅供参考）" if e["low_sample"] else "—"))
    H.append("</tbody></table></div></section>")

    # platform-end notes (v1.2.0)
    H.append('<section class="newsec"><h2>平台端差异与采样口径</h2><p class="small">同一平台在 App/网页、登录/未登录、不同会话状态下回答可能不同。本节按 engine 字段如实记录本次采样，不推断具体端行为，也不跨端外推。</p><div class="tablewrap"><table><thead><tr><th>平台</th><th class="num">样本</th><th>提及率（95% CI）</th><th>自有引用率</th><th>采样口径提醒</th></tr></thead><tbody>')
    for r in engine_end_rows(m):
        H.append("<tr><td><b>%s</b></td><td class=\"num\">%d</td><td>%s</td><td>%s</td><td class=\"small\">%s</td></tr>" % (
            esc(r["engine"] + ("（低样本）" if r["low_sample"] else "")), r["runs"], esc(r["mention"]), esc(r["citation"]), esc(r["note"])))
    H.append("</tbody></table></div></section>")

    # stages
    H.append("<section><h2>分意图阶段表现</h2><div class=\"tablewrap\"><table><thead><tr><th>意图阶段</th><th class=\"num\">问题数</th><th class=\"num\">样本</th><th>提及率（95% CI）</th><th class=\"num\">覆盖问题</th></tr></thead><tbody>")
    for s in m["per_stage"]:
        H.append("<tr><td>%s</td><td class=\"num\">%d</td><td class=\"num\">%d</td><td>%s</td><td class=\"num\">%d/%d</td></tr>" % (
            esc(s["label"]), s["questions"], s["runs"], esc(pct_ci(s["mention_rate"])), s["covered_questions"], s["questions"]))
    H.append("</tbody></table></div></section>")

    # gaps
    H.append("<section><h2>高价值失分与薄弱问题</h2><p class=\"small\">按失分/薄弱优先、意向权重从高到低排列。被引用第三方域名来自对应问题的回答引用，是信源机会线索。</p><div class=\"tablewrap\"><table><thead><tr><th>问题</th><th>阶段</th><th class=\"num\">权重</th><th class=\"num\">提及/样本</th><th class=\"num\">竞品出现</th><th>被引用第三方域名（前3）</th></tr></thead><tbody>")
    gaps = sorted(qm, key=lambda q: (0 if q["lost"] else 1, -q["intent_weight"], q["query_id"]))
    for q in gaps:
        tag = '<span class="pill p0">失分</span> ' if q["lost"] else ('<span class="pill p1">薄弱</span> ' if q["weak"] else "")
        doms = "、".join("%s（%d）" % (d["domain"], d["count"]) for d in q["top_third_party_domains"]) or "—"
        H.append("<tr><td>%s<b>%s</b> %s</td><td>%s</td><td class=\"num\">%.1f</td><td class=\"num\">%d/%d</td><td class=\"num\">%d</td><td>%s</td></tr>" % (
            tag, esc(q["query_id"]), esc(q["query_text"]), esc(q["stage_label"]), q["intent_weight"], q["brand_mention_runs"], q["runs"], q["competitor_mention_runs"], esc(doms)))
    H.append("</tbody></table></div></section>")

    # query-level competitor matrix (v1.2.0)
    qcm = query_competitor_rows(m, evidence_rows)
    comps = qcm["competitors"]
    ths = "".join("<th>%s</th>" % esc(c) for c in comps)
    H.append('<section class="newsec"><h2>逐问题竞品对位</h2><p class="small">同一 query_id 下品牌与各竞品的提及率并列展示；仅做并列与失分标识，不做统计显著性推断。逐条证据见 evidence_answers.csv 的 competitors_mentioned 列。</p><div class="tablewrap"><table><thead><tr><th>问题</th><th>阶段</th><th class="num">权重</th><th>本品牌</th>%s<th class="num">竞品合计样本</th><th>状态</th></tr></thead><tbody>' % ths)
    for r in qcm["rows"]:
        cells = "".join("<td>%s</td>" % esc(r["comp_rates"].get(c, "—")) for c in comps)
        state = "失分" if r["lost"] else ("薄弱" if r["weak"] else "—")
        H.append("<tr><td><b>%s</b> %s</td><td>%s</td><td class=\"num\">%.1f</td><td>%s（%d/%d）</td>%s<td class=\"num\">%d</td><td>%s</td></tr>" % (
            esc(r["query_id"]), esc(r["query_text"]), esc(r["stage"]), r["weight"], esc(r["brand_rate"]),
            r["brand_runs"], r["runs"], cells, r["comp_runs"], state))
    H.append("</tbody></table></div>")
    if not all(r["evidence_ok"] for r in qcm["rows"]):
        H.append('<p class="small muted">注：部分问题缺少逐条回答证据，逐竞品列显示 —；请确认 evidence_answers.csv 完整后重新生成报告。</p>')
    H.append("</section>")

    # citations
    H.append("<section><h2>引用信源结构</h2><div class=\"two\"><div><h3>按类别</h3><table><thead><tr><th>类别</th><th class=\"num\">URL 数</th><th class=\"num\">占比</th></tr></thead><tbody>")
    if m["citations"]["by_category"]:
        for c in m["citations"]["by_category"]:
            H.append("<tr><td>%s</td><td class=\"num\">%d</td><td class=\"num\">%s</td></tr>" % (esc(c["label"]), c["urls"], esc(pct_str(c["share"]))))
    else:
        H.append("<tr><td colspan=\"3\" class=\"muted\">本轮未捕获到可解析的引用 URL</td></tr>")
    H.append("</tbody></table></div><div><h3>高频引用域名</h3><table><thead><tr><th>域名</th><th>类别</th><th class=\"num\">次数</th></tr></thead><tbody>")
    if m["citations"]["top_domains"]:
        for d in m["citations"]["top_domains"][:10]:
            H.append("<tr><td>%s</td><td>%s</td><td class=\"num\">%d</td></tr>" % (esc(d["domain"]), esc(d["label"]), d["count"]))
    else:
        H.append("<tr><td colspan=\"3\" class=\"muted\">—</td></tr>")
    H.append("</tbody></table></div></div></section>")

    # tone
    if m["tone"].get("available"):
        H.append("<section><h2>口碑基调（模型标注，未计入指数）</h2><p class=\"small\">已标注 %d 条被提及回答，由分析者依据提及上下文标注，可能含主观误差，仅作定性参考。</p><div class=\"tablewrap\"><table><thead><tr><th>基调</th><th class=\"num\">条数</th><th class=\"num\">占比</th></tr></thead><tbody>" % m["tone"]["labeled_runs"])
        for k in ("positive", "neutral", "mixed", "negative"):
            v = m["tone"]["counts"].get(k, 0)
            H.append("<tr><td>%s</td><td class=\"num\">%d</td><td class=\"num\">%s</td></tr>" % (TONE_LABELS[k], v, pct_str(v / max(1, m["tone"]["labeled_runs"]))))
        H.append("</tbody></table></div></section>")

    # site readiness
    H.append("<section><h2>网站 AI 就绪度（确定性体检）</h2>")
    sr = m["site_readiness"]
    if sr.get("available"):
        H.append("<p><b style=\"font-size:22px\">%s</b> / 100 <span class=\"grade g-%s\">%s 级</span> <span class=\"muted\">· %s · 抓取 %s 页</span></p>" % (
            sr["score"], esc(sr["grade"]), esc(sr["grade"]), esc(sr["url"]), sr["pages_crawled"]))
        H.append("<div class=\"tablewrap\"><table><thead><tr><th>检查项</th><th>结果</th><th class=\"num\">得分</th><th>说明</th></tr></thead><tbody>")
        for c in sr["checks"]:
            res = '<span class="ok">通过</span>' if c["passed"] else '<span class="bad">未通过</span>'
            H.append("<tr><td>%s</td><td>%s</td><td class=\"num\">%s/%s</td><td>%s</td></tr>" % (esc(c["id"]), res, c["earned"], c["points"], esc(c["detail"])))
        H.append("</tbody></table></div><p class=\"small\">站点就绪度是确定性规则体检，用来解释「为什么可能不被检索到」，不是 AI 回答中的实测可见度，也不保证被引用。llms.txt 与 JSON-LD 仅作信息性与实体清晰度检查。</p>")
        cc = sr.get("crawl_checks") or []
        if cc:
            H.append("<h3>联网抓取检查（27 项）：%s / 100（%s 级），%s/27 通过</h3>" % (
                esc(str(sr.get("crawl_score"))), esc(str(sr.get("crawl_grade"))), esc(str(sr.get("crawl_passed")))))
            H.append("<div class=\"tablewrap\"><table><thead><tr><th>检查项</th><th>结果</th><th>说明</th></tr></thead><tbody>")
            for c in cc:
                res = '<span class="ok">通过</span>' if c["passed"] else '<span class="bad">未通过</span>'
                H.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                    esc(c["id"]), res, esc(c["detail"])))
            H.append("</tbody></table></div><p class=\"small\">联网抓取检查基于单次真实 HTTP 观察；站点状态变化后需重新体检。</p>")
    else:
        H.append("<p class=\"muted\">未执行站点就绪度体检（可选）。如需排查技术可发现性与内容结构，可对公开官网运行 site_audit.py 生成 site_audit.json 后重新生成报告。</p>")
    H.append("</section>")

    # actions
    H.append("<section><h2>优化行动清单</h2><p class=\"small\">按影响面、意向权重与投入估算确定性排序；预期信号是复测观察项，不是效果承诺。完整动作库见 optimization-playbook.md。</p>")
    for a in actions:
        pc = "p0" if a["priority"] == "P0" else ("p1" if a["priority"] == "P1" else "p2")
        H.append('<div class="action"><div class="t"><span class="pill %s">%s</span> %d. %s <span class="muted">· %s · 负责 %s · 投入 %s</span></div><div class="d">%s</div><div class="e">证据：%s%s · 预期信号（非承诺）：%s · 建议复测：%d 天后 · 参考：%s</div></div>' % (
            pc, a["priority"], a["rank"], esc(a["title"]), esc(a["action_code"]), esc(a["owner"]), esc(a["effort"]), esc(a["detail"]),
            esc(a["evidence"]), (" · 目标问题：" + esc(a["target_questions"])) if a["target_questions"] else "", esc(a["expected_signal"]),
            a["verify_after_days"], esc(a["ref"])))
    H.append("</section>")

    # advisor notes
    H.append("<section><h2>顾问解读（模型撰写，仅解释不改判定）</h2>")
    if advisor_text and advisor_text.strip():
        H.append('<div class="advisor">' + md_lite(advisor_text) + "</div>")
        H.append('<p class="small muted">本节由模型依据 metrics.json 与 action_plan.csv 撰写；其中的百分比与指数须与指标文件一致，行动编号须来自本报告行动清单，交付质检已校验。</p>')
    else:
        H.append("<p class=\"muted\">未提供顾问解读。可由交付顾问依据 metrics.json 与 action_plan.csv 补充：总体判断、关键发现、优先动作与复测建议；不得引入报告之外的数字或绝对化承诺。</p>")
    H.append("</section>")

    # evidence chain
    H.append("<section><h2>证据链与可复核性</h2>")
    if chain_info and chain_info.get("digest"):
        vbadge = '<span class="ok">已复核通过</span>' if chain_info.get("verified") else ('<span class="bad">未通过复核</span>' + (' <span class="muted">（%s）</span>' % esc(chain_info.get("reason") or "") if chain_info.get("reason") else ""))
        H.append('<p>证据链文件 <code>evidence_chain.json</code> 封存 <b>%d</b> 条回答记录与 <b>%d</b> 个附件（artifacts/ 可选）；chain_digest：<code style="word-break:break-all">%s</code>；独立复核：%s（明细见 verify_result.json）。</p>' % (
            chain_info.get("entries", 0), chain_info.get("artifacts", 0), esc(chain_info["digest"]), vbadge))
        H.append('<p class="small">复核方式：<code>python &lt;技能目录&gt;/scripts/geo_audit.py verify --dir &lt;客户目录&gt;</code>，逐条重算回答记录与附件 sha256 并复算 chain_digest；任何一条被改动都会复核失败并指出条目。</p>')
        H.append('<p class="small muted">边界：证据链只证明交付时的回答记录与附件同封存时逐字节一致，用于发现事后改动；不证明平台回答内容真实、不证明附件内容真实，也不代表任何平台会引用或推荐品牌。</p>')
    else:
        H.append('<p class="muted">未找到 evidence_chain.json：请运行 analyze 与 verify 后再生成报告；未复核的报告不可交付。</p>')
    H.append("</section>")

    # methodology
    H.append("<section class=\"disclaimer\"><h2>方法、区间与免责声明</h2>")
    for p in methodology_paragraphs(m):
        H.append("<p>" + esc(p.replace("**", "")) + "</p>")
    H.append("</section>")
    H.append("<footer>由 geo-brand-visibility-audit v%s 生成 · 评分口径 %s（指纹 %s）· 证据链 %s · 证据文件：evidence_answers.csv / question_matrix.csv / metrics.json / action_plan.csv / evidence_chain.json / verify_result.json</footer>" % (
        VERSION, esc(RUBRIC_VERSION), esc(RUBRIC_SHORT), esc((chain_info or {}).get("digest", "")[:12] or "未封存")))
    H.append("</div></body></html>")
    return "\n".join(H)


def build_en_report(profile, m, actions, chain_info=None):
    """G-T10: English executive report (Markdown). All numbers come from metrics.json.

    This is a faithful English rendering of the core findings, metrics table,
    dimension scores, action plan and evidence-chain boundary. The full Chinese
    report (report.html/md/print) remains the canonical deliverable; --lang en
    produces an additional report.en.md without changing any numeric口径.
    """
    DIM_EN = {
        "D1": "Brand mention rate", "D2": "First mention & position",
        "D3": "Owned-source citation", "D4": "Competitor share of voice",
        "D5": "High-intent question coverage", "D6": "Cross-engine coverage",
        "D7": "Round-to-round stability",
    }
    sc, ov, smp = m["scores"], m["overall"], m["sample"]
    def en_rate(obj):
        if not isinstance(obj, dict) or obj.get("value") is None:
            return "—"
        ci = obj.get("ci95") or [None, None]
        return "%s (95%% CI %s–%s, n=%s)" % (
            pct_str(obj["value"]), pct_str(ci[0]), pct_str(ci[1]), obj.get("denominator", "?"))
    tier_en = {"低（探索版）": "Low (exploratory)", "中": "Medium", "中高": "Medium-high",
               "高": "High", "N/A": "N/A"}.get(str(smp.get("confidence_label")), str(smp.get("confidence_label")))
    L = []
    L.append("# %s · AI Visibility (GEO) Audit Report" % m["brand"])
    L.append("")
    L.append("- Sampling window: %s ~ %s" % (m["window"]["start"], m["window"]["end"]))
    L.append("- Valid samples: %d / %d (coverage %s); %d questions × %d engines × %d rounds" % (
        smp["valid_runs"], smp["planned_runs"], pct_str(smp["coverage"]),
        smp["query_count"], smp["engine_count"], smp["rounds"]))
    L.append("- Coverage tier: %s (not a statistical confidence level); engines: %s" % (
        tier_en, ", ".join(smp["engines"])))
    if m.get("is_demo"):
        L.append("- **SYNTHETIC DEMO DATA (NOT REAL SAMPLING)**: generated from scripted answers solely to demonstrate format and workflow; no real brand or real AI answers are represented.")
    L.append("- Tool: geo-brand-visibility-audit v%s; rubric: %s (snapshot %s, fingerprint %s)" % (
        VERSION, RUBRIC_VERSION, RUBRIC_SNAPSHOT, RUBRIC_SHORT))
    if chain_info and chain_info.get("digest"):
        L.append("- Evidence chain: %s… (%s; %d answer entries, %d artifacts)" % (
            chain_info["digest"][:12], "verified" if chain_info.get("verified") else "NOT verified",
            chain_info.get("entries", 0), chain_info.get("artifacts", 0)))
    L.append("")
    L.append("## Executive summary")
    L.append("")
    idx = ("%.1f" % sc["index"]) if sc["index"] is not None else "insufficient sample"
    L.append("- Visibility index (internal diagnostic): %s / 100 (grade %s). This is a fixed-weight internal index for the same client across periods, not a platform ranking, and does not predict traffic or revenue." % (idx, sc["grade"]))
    L.append("- Brand mention rate: %s (mentioned in %d/%d answers); first-mention rate: %s." % (
        en_rate(ov["mention_rate"]), ov["mention_rate"]["numerator"], ov["mention_rate"]["denominator"],
        en_rate(ov["first_mention_rate"])))
    L.append("- Competitor share of voice: %s; owned-source citation rate: %s; question coverage (weighted): %s." % (
        pct_str(ov["share_of_voice"]), pct_str(ov["owned_citation_rate"]["value"]),
        pct_str(ov["question_coverage"]["weighted_rate"])))
    L.append("- Zero-mention questions: %d (of which %d have a competitor mentioned)." % (
        ov["lost_questions"], ov["lost_questions_with_competitor"]))
    L.append("")
    L.append("## Core metrics")
    L.append("")
    L.append("| Metric | Value | Note |")
    L.append("|---|---|---|")
    L.append("| Visibility index | %s | grade %s; coverage tier %s |" % (idx, sc["grade"], tier_en))
    L.append("| Brand mention rate | %s | mentioned in %d/%d answers |" % (
        en_rate(ov["mention_rate"]), ov["mention_rate"]["numerator"], ov["mention_rate"]["denominator"]))
    L.append("| First-mention rate | %s | brand mentioned first %d times |" % (
        en_rate(ov["first_mention_rate"]), ov["first_mention_rate"]["numerator"]))
    L.append("| Avg. position (when mentioned) | %s | %d entities tracked; 1 = earliest |" % (
        ("%.2f" % ov["avg_position_when_mentioned"]) if ov["avg_position_when_mentioned"] is not None else "—",
        ov["tracked_entities"]))
    L.append("| Competitor share of voice | %s | brand mentions / all tracked entities |" % pct_str(ov["share_of_voice"]))
    L.append("| Owned-source citation rate | %s | answers with citation data containing owned domains |" % pct_str(ov["owned_citation_rate"]["value"]))
    L.append("| Owned URL share | %s | owned URLs / all cited URLs (%d) |" % (
        pct_str(ov["owned_citation_share"]), ov["total_cited_urls"]))
    L.append("| Question coverage (weighted) | %s | %d/%d questions mentioned |" % (
        pct_str(ov["question_coverage"]["weighted_rate"]), ov["question_coverage"]["covered_questions"], ov["question_coverage"]["total_questions"]))
    L.append("| Cross-engine coverage | %s | %d/%d engines mentioned |" % (
        pct_str(ov["engine_breadth"]["rate"]), ov["engine_breadth"]["engines_mentioned"], ov["engine_breadth"]["engines_with_data"]))
    L.append("")
    L.append("## Dimension scores")
    L.append("")
    L.append("| ID | Dimension | Weight | Score | Available |")
    L.append("|---|---|---|---|---|")
    for d in sc.get("dimensions") or []:
        L.append("| %s | %s | %s%% | %s | %s |" % (
            d.get("id"), DIM_EN.get(d.get("id"), d.get("name")), d.get("weight"),
            ("%.1f" % d["score"]) if isinstance(d.get("score"), (int, float)) else "—",
            "yes" if d.get("available") else "no"))
    L.append("")
    L.append("## Prioritized actions")
    L.append("")
    if actions:
        L.append("| Priority | Action code | Verify after (days) |")
        L.append("|---|---|---|")
        for a in actions:
            L.append("| %s | %s | %s |" % (
                a.get("priority", ""), a.get("action_code", ""), a.get("verify_after_days", 30)))
    else:
        L.append("No actions in this run.")
    L.append("")
    L.append("## Evidence chain & boundaries")
    L.append("")
    L.append("- The evidence chain proves that delivered files match what was sealed and that the computation is reproducible. It does **not** prove that AI answers are truthful, that screenshots depict real content, or that a platform will cite the brand.")
    L.append("- Rates are reported with 95%% Wilson intervals and sample size n; convenience sampling does not support population inference. At this sample size, the minimum detectable difference on mention rate is about %s pp." % smp.get("min_detectable_diff_pp_mention", "—"))
    L.append("- No guarantee of ranking, inclusion, recommendation or traffic. Regulated industries: visibility and source inventory only, no efficacy/return/compliance conclusions.")
    L.append("")
    L.append("---")
    L.append("English rendering generated by geo-brand-visibility-audit v%s; the full Chinese report is the canonical deliverable. All figures are taken from metrics.json and are identical to the Chinese report." % VERSION)
    return "\n".join(L) + "\n"


def cmd_report(args):
    outdir = Path(args.dir)
    profile_path = Path(args.profile) if args.profile else outdir / "client_profile.json"
    for need in (profile_path, outdir / "metrics.json", outdir / "validation_report.json"):
        if not need.exists():
            print("ERROR [E-REPORT-INPUT] 缺少 %s；请先完成 validate、analyze 与 verify" % need, file=sys.stderr)
            return 1
    profile = read_json(profile_path)
    m = read_json(outdir / "metrics.json")
    validation = read_json(outdir / "validation_report.json")
    _, actions = read_csv(outdir / "action_plan.csv")
    for a in actions:
        try:
            a["verify_after_days"] = int(float(a.get("verify_after_days") or 30))
        except Exception:
            a["verify_after_days"] = 30
        try:
            a["rank"] = int(float(a.get("rank") or 0))
        except Exception:
            a["rank"] = 0
    qm = m["questions"]
    adv_path = Path(args.advisor_notes) if getattr(args, "advisor_notes", None) else outdir / "advisor_notes.md"
    advisor_text = read_text(adv_path) if adv_path.exists() else ""
    chain_info = None
    if (outdir / "evidence_chain.json").exists():
        chain = read_json(outdir / "evidence_chain.json")
        vr = read_json(outdir / "verify_result.json") if (outdir / "verify_result.json").exists() else None
        chain_info = {
            "digest": chain.get("chain_digest") or "",
            "entries": len(chain.get("entries") or []),
            "artifacts": len(chain.get("artifacts") or []),
            "verified": bool(vr and vr.get("ok") and (vr.get("digest") or {}).get("expected") == chain.get("chain_digest")),
            "reason": (vr or {}).get("reason_code"),
        }
    evidence_rows = []
    ev_path = outdir / "evidence_answers.csv"
    if ev_path.exists():
        _, ev = read_csv(ev_path)
        evidence_rows = ev
    md = build_md_report(profile, m, actions, qm, validation, advisor_text, chain_info=chain_info, evidence_rows=evidence_rows)
    html_text = build_html_report(profile, m, actions, qm, validation, advisor_text, chain_info=chain_info, evidence_rows=evidence_rows)
    print_html = build_print_html(html_text)
    write_text(outdir / "report.md", md)
    write_text(outdir / "report.html", html_text)
    write_text(outdir / "report.print.html", print_html)
    lang = getattr(args, "lang", "zh")
    if lang in ("en", "both"):
        en = build_en_report(profile, m, actions, chain_info=chain_info)
        write_text(outdir / "report.en.md", en)
        print("REPORT EN: %s" % (outdir / "report.en.md"))
    print("REPORT OK: %s | %s | %s" % (outdir / "report.html", outdir / "report.md", outdir / "report.print.html"))
    return 0


