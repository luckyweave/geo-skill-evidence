#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GEO audit core: constants, rubric loading, basic I/O, text matching, statistics.

Shared by geo_audit.py (pipeline commands) and geo_report.py (rendering).
Standard library only, fully offline. Not an entry point.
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


VERSION = "2.0.0"
TZ_CN = timezone(timedelta(hours=8))
# 已知向量：workbench_core.js 的 fnv1a64 对该字符串的输出，用于 selftest 跨语言一致性断言
_JS_FNV_VECTOR = "38d04a295357591e"

RUBRIC_PATH = SKILL_DIR / "data" / "rubric.json"
def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_rubric(path=RUBRIC_PATH):
    """Load and validate data/rubric.json; adds _fingerprint (sha256 of canonical JSON)."""
    p = Path(path)
    try:
        r = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise RuntimeError("E-RUBRIC-LOAD: 无法读取评分口径 data/rubric.json（%s）" % e)
    errs = []
    if not isinstance(r, dict):
        raise RuntimeError("E-RUBRIC-INVALID: data/rubric.json 顶层不是对象")
    if not str(r.get("rubric_version") or "").strip():
        errs.append("rubric_version 缺失")
    if not str(r.get("snapshot_date") or "").strip():
        errs.append("snapshot_date 缺失")
    dims = r.get("dimensions")
    if not isinstance(dims, list) or [d.get("id") if isinstance(d, dict) else None for d in dims] != ["D1", "D2", "D3", "D4", "D5", "D6", "D7"]:
        errs.append("dimensions 需按顺序包含 D1-D7")
    else:
        for d in dims:
            if not str(d.get("name") or "").strip() or not isinstance(d.get("weight"), int) or d["weight"] <= 0:
                errs.append("维度 %s 的 name/weight 非法" % d.get("id"))
        if sum(d.get("weight", 0) for d in dims if isinstance(d, dict)) != 100:
            errs.append("维度权重合计须为 100")
    bands = r.get("grade_bands")
    if not isinstance(bands, list) or len(bands) < 2 or not all(isinstance(b, dict) for b in bands):
        errs.append("grade_bands 缺失或格式非法")
    else:
        mins = [b.get("min") for b in bands]
        if mins != sorted(mins, reverse=True) or mins[-1] != 0 or not all(isinstance(b.get("grade"), str) and b.get("grade") for b in bands):
            errs.append("grade_bands 需按 min 降序、含 0 档并带 grade 字母")
    conf = r.get("confidence") or {}
    for k in ("min_sample", "min_coverage", "medium_sample", "medium_coverage", "medium_high_sample", "low_engine_sample"):
        if not isinstance(conf.get(k), (int, float)) or isinstance(conf.get(k), bool):
            errs.append("confidence.%s 缺失或非数值" % k)
    nb = r.get("noise_band") or {}
    for k in ("z", "min_variance"):
        if not isinstance(nb.get(k), (int, float)) or isinstance(nb.get(k), bool):
            errs.append("noise_band.%s 缺失或非数值" % k)
    cg = r.get("coverage_gate") or {}
    for k in ("hard_min", "warn_min"):
        if not isinstance(cg.get(k), (int, float)) or isinstance(cg.get(k), bool):
            errs.append("coverage_gate.%s 缺失或非数值" % k)
    if errs:
        raise RuntimeError("E-RUBRIC-INVALID: data/rubric.json 校验失败：" + "；".join(errs))
    r["_fingerprint"] = _sha256_text(canonical_json({k: v for k, v in r.items() if not k.startswith("_")}))
    return r


RUBRIC = load_rubric()
RUBRIC_VERSION = RUBRIC["rubric_version"]
RUBRIC_SHA256 = RUBRIC["_fingerprint"]
RUBRIC_SHORT = RUBRIC_SHA256[:12]
RUBRIC_SNAPSHOT = RUBRIC["snapshot_date"]
DIM_WEIGHT = {d["id"]: d["weight"] for d in RUBRIC["dimensions"]}
GRADE_BANDS = [(b["min"], b["grade"]) for b in RUBRIC["grade_bands"]]
CONF = RUBRIC["confidence"]
NOISE = RUBRIC["noise_band"]
GATE = RUBRIC["coverage_gate"]

STAGE_LABELS = {
    "category_recommendation": "品类推荐",
    "comparison": "竞品对比",
    "branded": "品牌核实",
    "alternatives": "替代方案",
    "use_case": "场景选型",
    "pricing": "价格决策",
    "trust": "信任与风险",
    "implementation": "上手落地",
    "after_sales": "售后服务",
    "scenario": "经营场景",
}

# (stage, intent_weight, template). Templates may use {brand},{category},{audience},{competitor}.
QUESTION_TEMPLATES = [
    ("category_recommendation", 1.0, "有哪些好用的{category}？适合{audience}的"),
    ("comparison", 1.2, "{brand}和{competitor}相比，{audience}应该选哪个？"),
    ("branded", 0.9, "{brand}怎么样？主要适合哪些企业？"),
    ("alternatives", 1.0, "除了{brand}，还有哪些{category}值得考虑？"),
    ("use_case", 1.1, "{audience}第一次选{category}，应该重点看什么？"),
    ("pricing", 1.2, "{category}一般怎么收费？大概多少钱？"),
    ("trust", 1.0, "{category}靠谱吗？数据安全和售后有没有保障？"),
    ("category_recommendation", 1.0, "2026年{audience}常用的{category}有哪些推荐？"),
    ("comparison", 1.2, "{brand}、{competitor}哪个更适合{audience}？"),
    ("implementation", 0.8, "{category}怎么上手？从注册到正常使用需要多久？"),
    ("after_sales", 0.6, "{category}的售后服务一般包含什么？"),
    ("scenario", 0.9, "刚成立的小团队需要{category}吗？应该如何开始？"),
]

# Dimension names, weights (D1-D7) and grade bands come from data/rubric.json (loaded above).
CONFIDENCE_LABELS = {
    "insufficient": "样本不足（不出综合指数）",
    "low": "低（探索版）",
    "medium": "中",
    "medium_high": "中高",
}

# Domain suffix -> citation category. Deterministic; unknown domains stay "other".
DOMAIN_CATEGORIES = {
    "ugc": ["zhihu.com", "xiaohongshu.com", "douyin.com", "weibo.com", "bilibili.com", "tieba.baidu.com",
            "jianshu.com", "reddit.com", "youtube.com", "tiktok.com", "x.com", "twitter.com", "facebook.com",
            "linkedin.com", "instagram.com", "pinterest.com", "quora.com"],
    "review": ["g2.com", "capterra.com", "trustpilot.com", "producthunt.com", "getapp.com", "softwareadvice.com",
               "alternativeto.net", "saasworthy.com", "trustradius.com"],
    "media": ["36kr.com", "huxiu.com", "sspai.com", "sohu.com", "sina.com.cn", "163.com", "ifeng.com",
              "thepaper.cn", "geekpark.net", "iresearch.cn", "analysys.cn", "qq.com", "toutiao.com",
              "baijiahao.baidu.com", "csdn.net", "infoq.cn", "woshipm.com", "techcrunch.com", "forbes.com",
              "zaker.cn", "donews.com"],
    "reference": ["wikipedia.org", "baike.baidu.com", "wikiwand.com", "britannica.com", "wikidata.org"],
}

BANNED_REPORT_PHRASES = [
    "霸屏", "保证排名", "保证推荐", "保证收录", "保证被推荐", "保证见效",
    "稳居第一", "排名第一", "绝对第一", "100%被引用", "100% 被引用", "零风险", "躺赚",
]

REQUIRED_REPORT_PHRASES = ["抽样", "置信", "不承诺", "免责声明", "证据"]
# --------------------------------------------------------------------------
# Basic I/O
# --------------------------------------------------------------------------
def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def read_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = [dict(r) for r in reader]
        return list(reader.fieldnames or []), rows


def write_csv(path, fieldnames, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def read_text(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# --------------------------------------------------------------------------
# Text & entity matching
# --------------------------------------------------------------------------
def norm_text(s):
    return unicodedata.normalize("NFKC", s or "").lower()


def has_cjk(s):
    return bool(re.search(r"[\u4e00-\u9fff]", s or ""))


def build_matcher(names):
    aliases = []
    for n in names or []:
        n = norm_text(str(n).strip())
        if n and n not in aliases:
            aliases.append(n)
    cjk = [a for a in aliases if has_cjk(a)]
    ascii_alias = [a for a in aliases if not has_cjk(a)]
    regexes = [re.compile(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])") for a in ascii_alias]
    return {"cjk": cjk, "ascii": regexes}


def find_mentions(text_norm, matcher):
    positions = []
    for a in matcher["cjk"]:
        start = 0
        while True:
            idx = text_norm.find(a, start)
            if idx < 0:
                break
            positions.append(idx)
            start = idx + len(a)
    for rx in matcher["ascii"]:
        for m in rx.finditer(text_norm):
            positions.append(m.start())
    positions.sort()
    return len(positions), (positions[0] if positions else None)


def context_snippet(text, pos, width=24):
    if pos is None:
        return ""
    return re.sub(r"\s+", " ", text[max(0, pos - width):pos + width + 12]).strip()


def norm_domain(d):
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = d.split("/")[0].split(":")[0]
    if d.startswith("www."):
        d = d[4:]
    return d


def host_of(url):
    try:
        u = url.strip()
        if not re.match(r"^https?://", u, re.I):
            u = "https://" + u
        host = urllib_parse_host(u)
        if host.startswith("www."):
            host = host[4:]
        return host if ("." in host or host == "localhost") else ""
    except Exception:
        return ""


def urllib_parse_host(u):
    # tiny local helper to avoid importing urllib at module import time twice
    import urllib.parse
    return (urllib.parse.urlsplit(u).netloc or "").lower().split(":")[0]


def domain_matches(host, owned):
    return any(host == d or host.endswith("." + d) for d in owned if d)


def classify_domain(host, owned_domains, competitor_domains):
    if not host:
        return "other"
    if domain_matches(host, owned_domains):
        return "own"
    if domain_matches(host, competitor_domains):
        return "competitor"
    for cat, suffixes in DOMAIN_CATEGORIES.items():
        if domain_matches(host, suffixes):
            return cat
    return "other"


def parse_citations(text, owned_domains, competitor_domains):
    """Return (valid_items, invalid_count); each item: {url, domain, category}."""
    items, invalid = [], 0
    raw = (text or "").replace("\n", "|").replace("；", "|").replace(";", "|")
    for chunk in raw.split("|"):
        chunk = chunk.strip()
        if not chunk:
            continue
        host = host_of(chunk)
        if not host:
            invalid += 1
            continue
        url = chunk if re.match(r"^https?://", chunk, re.I) else "https://" + chunk
        items.append({"url": url, "domain": host, "category": classify_domain(host, owned_domains, competitor_domains)})
    # de-duplicate by URL, keep order
    seen, out = set(), []
    for it in items:
        if it["url"] not in seen:
            seen.add(it["url"])
            out.append(it)
    return out, invalid


# --------------------------------------------------------------------------
# Statistics helpers
# --------------------------------------------------------------------------
def wilson_ci(k, n, z=1.96):
    if n <= 0:
        return [None, None]
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def rate_obj(k, n):
    if n <= 0:
        return {"numerator": 0, "denominator": 0, "value": None, "ci95": [None, None]}
    return {"numerator": k, "denominator": n, "value": round(k / n, 4), "ci95": wilson_ci(k, n)}


def safe_div(a, b):
    return (a / b) if b else None


def pct_str(v):
    if v is None:
        return "—"
    return "%.1f%%" % (v * 100)


def grade_for_index(score):
    if score is None:
        return "N/A"
    for floor, letter in GRADE_BANDS:
        if score >= floor:
            return letter
    return "E"


VALID_TONES = ("positive", "neutral", "mixed", "negative")
TONE_LABELS = {"positive": "正面", "neutral": "中性", "mixed": "褒贬混合", "negative": "负面"}
CATEGORY_LABELS = {"own": "品牌自有", "competitor": "竞品自有", "ugc": "社区/UGC", "review": "评测/目录",
                   "media": "行业媒体", "reference": "百科/参考资料", "other": "其他"}

# --------------------------------------------------------------------------
# Error fix hints (G-T03): every E-* error carries an actionable fix line.
# Prefix matching: a code falls back to the longest matching prefix key.
# --------------------------------------------------------------------------
ERROR_FIXES = {
    "E-PROFILE": "按 templates/client_profile.template.json 填全字段并替换全部【】占位符后重跑 plan",
    "E-MISSING-FILE": "确认文件已生成且路径正确；主流程按 plan → validate → analyze → verify → report → check 顺序执行",
    "E-QUESTIONS-HEADER": "questions.csv 需含 query_id,question,intent,weight 四列，先重跑 plan",
    "E-ANSWERS-HEADER": "answers.csv 需为十列契约（answer_id…operator_note），照 templates/answers.template.csv",
    "E-DUP-ID": "answer_id 每条唯一，删除重复行后重跑 validate",
    "E-DUP-CELL": "同一 query_id/engine/round 只能一条，删除重复行后重跑 validate",
    "E-UNKNOWN-Q": "query_id 必须在 questions.csv 中，重跑 plan 生成问题集后再填 answers",
    "E-UNKNOWN-ENGINE": "engine 必须在 plan.engines 中，或改 profile.engines 后重新 plan",
    "E-ROUND": "round 为 1 到 plan.rounds 的整数，修正后重跑 validate",
    "E-TIME": "sampled_at 需带时区偏移，如 2026-12-19T10:00:00+08:00 或 ...Z",
    "E-EMPTY-ANSWER": "answer_text 粘贴平台回答原文（≥10 字符），不要摘要或留空",
    "E-CAPTURE": "source_capture 填 captured / none / missing 之一",
    "E-CAPTURE-URL": "captured 须有可解析 URL；无来源改填 none；未核实填 missing",
    "E-CAPTURE-CONFLICT": "source_capture=none/missing 时 cited_urls 必须为空；有确认来源改填 captured",
    "E-COVERAGE": "有效样本覆盖率低于硬门槛，补齐采样到 ≥60% 后重跑 validate",
    "E-Q-NO-DATA": "每个问题至少采 1 条样本，补齐零样本问题后重跑 validate",
    "E-ENGINE-NO-DATA": "每个平台至少采 1 条；不测的平台从 profile.engines 删除后重新 plan",
    "E-CHAIN": "按 verify_result.json 定位：恢复被改文件重跑 verify，或重新 analyze → verify，不得手改哈希",
    "E-PACK": "pack 前置 verify ok 且 check 全过；先跑 run 或依次 analyze → verify → report → check",
    "E-WB": "检查工作台状态 JSON 的十列契约、时区与来源三态，重新导出后运行 export-workbench",
    "E-TREND": "两期须同客户/同品牌、同问题集（含权重指纹）/同平台/同轮次/同口径",
    "E-BASELINE": "先完成 analyze 生成 metrics.json 与证据链，再运行 baseline",
    "E-COMPARE": "先完成 analyze 生成 metrics.json 与 evidence_answers.csv，再运行 compare",
    "E-CONTENT": "提供 --dir（含客户目录）或 --text / --csv 之一",
    "E-ENV": "安装 Python 3.8+ 官方发行版，确认 data/rubric.json 可加载，见 references/setup-guide.md",
}


def fix_for(code):
    """Return an actionable fix hint for an error code (longest-prefix match)."""
    code = str(code or "").strip()
    if code in ERROR_FIXES:
        return ERROR_FIXES[code]
    best = ""
    for k in ERROR_FIXES:
        if code.startswith(k) and len(k) > len(best):
            best = k
    if best:
        return ERROR_FIXES[best]
    return "按输出定位输入问题后重跑；完整错误码见 references/cli-and-checks.md"


def attach_fixes(report):
    """Attach a non-empty `fix` hint to every error/warning item in a report.

    Adds a field only; does not change code/message/exit codes, so existing
    fixtures that assert on error codes remain valid.
    """
    for bucket in ("errors", "warnings"):
        for item in report.get(bucket) or []:
            if isinstance(item, dict) and "code" in item:
                item.setdefault("fix", fix_for(item["code"]))
    return report
