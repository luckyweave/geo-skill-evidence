#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Site readiness audit for GEO (Generative Engine Optimization).

Deterministic, standard-library-only checks of whether a public website is
technically readable and structurally citable by AI answer engines. This is a
*readiness* signal only. It does not measure whether any AI engine mentions or
cites the brand, and it does not guarantee citations.

Usage:
    python site_audit.py <url> [--max-pages 6] [--out site_audit.json]
    python site_audit.py --selftest
"""
import argparse
import ipaddress
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser

VERSION = "2.0.0"
UA = "geo-readiness-audit/1.1.0 (+standard-library; respectful single-page fetch)"
MAX_BYTES = 1500000

# v1.5.0: 27 项联网抓取检查（C01–C27），独立于核心 100 分与扩展 16 项。
# 每项 4 分，合计 108，归一化到 0–100；全部基于真实 HTTP 观察，不推测。
CRAWL_CHECKS = [
    ("C01", "首页 HTTP 200 可达"),
    ("C02", "HTTPS 可用（TLS 握手成功）"),
    ("C03", "响应头含 Content-Type"),
    ("C04", "响应体非空且未截断"),
    ("C05", "首字节响应耗时 ≤ 5 秒"),
    ("C06", "最终 URL 与请求 URL 同域"),
    ("C07", "重定向链 ≤ 3 跳"),
    ("C08", "编码声明存在（HTTP 或 meta）"),
    ("C09", "robots.txt 返回 200"),
    ("C10", "robots.txt 未对 * 全站 Disallow"),
    ("C11", "检索类 AI 爬虫全部放行"),
    ("C12", "robots.txt crawl-delay ≤ 10 秒"),
    ("C13", "robots.txt 声明 Sitemap"),
    ("C14", "sitemap.xml 返回 200"),
    ("C15", "sitemap 结构可解析"),
    ("C16", "sitemap URL 数 ≥ 5"),
    ("C17", "sitemap URL 同域占比 ≥ 80%"),
    ("C18", "sitemap 含 lastmod 时间信号"),
    ("C19", "站内链接抽样可达率 ≥ 80%"),
    ("C20", "站内链接抽样无 4xx/5xx"),
    ("C21", "首页无 meta refresh 跳转屏蔽"),
    ("C22", "响应头 X-Robots-Tag 未屏蔽"),
    ("C23", "正文在服务端 HTML（非纯 JS 渲染）"),
    ("C24", "title 长度 8–60 字"),
    ("C25", "图片 alt 覆盖率 ≥ 80%"),
    ("C26", "JSON-LD 可解析（含 @type）"),
    ("C27", "HTML 声明 lang"),
]

# (bot token, label, role). role: retrieval / training / both
AI_BOTS = [
    ("Googlebot", "Google 搜索索引", "retrieval"),
    ("OAI-SearchBot", "ChatGPT 搜索索引", "retrieval"),
    ("ChatGPT-User", "ChatGPT 用户实时访问", "retrieval"),
    ("ClaudeBot", "Anthropic/Claude 抓取", "retrieval"),
    ("Claude-SearchBot", "Claude 搜索索引", "retrieval"),
    ("PerplexityBot", "Perplexity 检索", "retrieval"),
    ("Bytespider", "字节/豆包生态爬虫", "retrieval"),
    ("GPTBot", "OpenAI 模型训练抓取", "training"),
    ("Google-Extended", "Gemini/Google AI 训练控制", "training"),
    ("CCBot", "Common Crawl 公共语料", "training"),
]

CHECKS = [
    ("ai_crawler_access", "AI 爬虫可访问（robots.txt）", 20),
    ("indexability", "页面未被 noindex 屏蔽", 12),
    ("title", "页面标题（title）完整", 8),
    ("meta_description", "页面描述（meta description）完整", 6),
    ("h1_single", "每页唯一 H1", 6),
    ("canonical", "规范链接（canonical）", 4),
    ("jsonld_entity", "结构化数据（JSON-LD 实体）", 8),
    ("answer_structure", "正文结构可解析（≥2 个 H2 且正文 ≥300 字）", 12),
    ("faq_comparison_signals", "问答/对比类内容信号", 8),
    ("sitemap", "站点地图（sitemap.xml）", 6),
    ("llms_txt", "llms.txt（信息性检查，非引用保证）", 4),
    ("freshness_signals", "内容时效信号", 6),
]

GRADE_BANDS = [(85, "A"), (70, "B"), (55, "C"), (40, "D"), (0, "E")]


def grade_for(score):
    for floor, letter in GRADE_BANDS:
        if score >= floor:
            return letter
    return "E"


class PageParser(HTMLParser):
    """Extract the handful of signals the audit needs from one HTML page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.meta_description = ""
        self.meta_robots = []
        self.canonical = ""
        self.h1_count = 0
        self.h2_count = 0
        self.jsonld_blocks = []
        self._in_jsonld = False
        self._jsonld_buf = []
        self.links = []
        self.text_parts = []
        self._skip_depth = 0
        self.time_datetimes = []
        self.freshness_meta = []
        self.lang = ""
        self.meta_charset = ""
        self.meta_refresh = ""
        self.img_total = 0
        self.img_with_alt = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        t = tag.lower()
        if t == "html" and attrs.get("lang"):
            self.lang = attrs.get("lang", "")
        if t == "img":
            self.img_total += 1
            if (attrs.get("alt") or "").strip():
                self.img_with_alt += 1
        if t == "title":
            self._in_title = True
        elif t == "meta":
            name = (attrs.get("name") or "").lower()
            prop = (attrs.get("property") or "").lower()
            content = attrs.get("content") or ""
            if name == "description":
                self.meta_description = content
            if name == "robots":
                self.meta_robots.append(content.lower())
            if name == "refresh":
                self.meta_refresh = content.lower()
            if name == "charset":
                self.meta_charset = content.strip()
            if prop in ("article:published_time", "article:modified_time", "og:updated_time"):
                self.freshness_meta.append(content)
        elif t == "link":
            rel = (attrs.get("rel") or "").lower()
            if "canonical" in rel.split():
                self.canonical = attrs.get("href") or self.canonical
        elif t == "h1":
            if self._skip_depth == 0:
                self.h1_count += 1
        elif t == "h2":
            if self._skip_depth == 0:
                self.h2_count += 1
        elif t == "script":
            stype = (attrs.get("type") or "").lower()
            if "ld+json" in stype:
                self._in_jsonld = True
                self._jsonld_buf = []
            else:
                self._skip_depth += 1
        elif t == "style":
            self._skip_depth += 1
        elif t == "a":
            href = attrs.get("href") or ""
            if href:
                self.links.append(href)
        if t == "time" and attrs.get("datetime"):
            self.time_datetimes.append(attrs.get("datetime") or "")
        if t in ("script", "style", "noscript") and not (t == "script" and self._in_jsonld):
            if self._skip_depth == 0 and t != "script":
                self._skip_depth += 1

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t == "script":
            if self._in_jsonld:
                self._in_jsonld = False
                self.jsonld_blocks.append("".join(self._jsonld_buf).strip())
            elif self._skip_depth > 0:
                self._skip_depth -= 1
        elif t == "style" and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_jsonld:
            self._jsonld_buf.append(data)
            return
        if self._skip_depth == 0:
            self.text_parts.append(data)

    def result(self):
        text = re.sub(r"\s+", " ", "".join(self.text_parts)).strip()
        text_chars = len(re.sub(r"\s+", "", text))
        schema_types = []
        for block in self.jsonld_blocks:
            schema_types.extend(extract_schema_types(block))
        return {
            "title": self.title.strip(),
            "meta_description": self.meta_description.strip(),
            "meta_robots": self.meta_robots,
            "canonical": self.canonical.strip(),
            "h1_count": self.h1_count,
            "h2_count": self.h2_count,
            "jsonld_blocks": len(self.jsonld_blocks),
            "schema_types": sorted(set(schema_types)),
            "text_chars": text_chars,
            "text_excerpt": text[:240],
            "plain_text": text,
            "links": self.links,
            "time_datetimes": self.time_datetimes,
            "freshness_meta": self.freshness_meta,
            "lang": self.lang,
            "meta_charset": self.meta_charset,
            "meta_refresh": self.meta_refresh,
            "img_total": self.img_total,
            "img_with_alt": self.img_with_alt,
        }


def extract_schema_types(block):
    types = []
    try:
        data = json.loads(block)
    except Exception:
        m = re.search(r'"@type"\s*:\s*"([^"]+)"', block)
        return [m.group(1)] if m else []
    stack = [data]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            tp = cur.get("@type")
            if isinstance(tp, str):
                types.append(tp)
            elif isinstance(tp, list):
                types.extend([x for x in tp if isinstance(x, str)])
            if "@graph" in cur:
                stack.append(cur["@graph"])
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(cur)
    return types


def parse_robots(text):
    groups = []
    cur = None
    cur_has_rules = False
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if cur is None or cur_has_rules:
                cur = {"agents": [], "allow": [], "disallow": []}
                groups.append(cur)
                cur_has_rules = False
            cur["agents"].append(value.lower())
        elif key in ("allow", "disallow") and cur is not None:
            cur[key].append(value)
            cur_has_rules = True
    return groups


def bot_allowed(groups, bot, path="/"):
    bot_l = bot.lower()
    specific, wildcard = [], []
    for g in groups:
        agents = g["agents"]
        if any(a == bot_l or (a != "*" and bot_l in a) for a in agents):
            specific.append(g)
        if "*" in agents:
            wildcard.append(g)
    chosen = specific or wildcard
    rules = []
    for g in chosen:
        for p in g["allow"]:
            if p:
                rules.append((len(p), 1, p))
        for p in g["disallow"]:
            if p:
                rules.append((len(p), 0, p))
    if not rules:
        return True
    rules.sort(key=lambda r: (r[0], r[1]), reverse=True)
    target = path or "/"
    for _, allow_flag, prefix in rules:
        if target.startswith(prefix):
            return allow_flag == 1
    return True


def clean_url(url):
    url = (url or "").strip()
    if not url:
        return ""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    try:
        p = urllib.parse.urlsplit(url)
        if not p.netloc:
            return ""
        path = p.path or "/"
        return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), path, p.query, ""))
    except Exception:
        return ""


def site_host(url):
    host = (urllib.parse.urlsplit(url).netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _private_ip(ip_text):
    try:
        ip = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def is_private_target(url):
    """拒绝私网/环回/本地地址，避免站点体检被误用为内网探测。"""
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    except Exception:
        return True
    if not host:
        return True
    if host in ("localhost", "localhost.localdomain") or host.endswith(".localhost"):
        return True
    if _private_ip(host):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return False  # 解析失败交由 fetch 报错，不在这里伪造结论
    return any(_private_ip(info[4][0]) for info in infos)


def internal_links(base_url, links):
    base_host = site_host(base_url)
    out = []
    for href in links:
        href = (href or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        absu = clean_url(urllib.parse.urljoin(base_url, href))
        if not absu:
            continue
        if site_host(absu) != base_host:
            continue
        path = urllib.parse.urlsplit(absu).path.lower()
        if re.search(r"\.(pdf|jpg|jpeg|png|gif|webp|svg|zip|rar|mp4|mp3|ico|css|js)$", path):
            continue
        if absu not in out:
            out.append(absu)
    return out


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """跟随重定向，但每一跳都做私网/本地地址校验，避免 SSRF。"""

    def __init__(self):
        self.chain = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if is_private_target(newurl):
            raise ValueError("重定向目标为私网或本地地址，已拒绝：%s" % newurl[:120])
        self.chain.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def decode_body(raw, content_type, html_head=""):
    """按 HTTP charset 或 HTML meta charset 解码，避免中文站点乱码。"""
    m = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type or "", re.I)
    charset = m.group(1) if m else ""
    if not charset and html_head:
        hm = re.search(r"<meta[^>]+charset\s*=\s*[\"']?([\w-]+)", html_head, re.I)
        charset = hm.group(1) if hm else ""
    charset = (charset or "utf-8").lower()
    if charset in ("gb2312", "gbk"):
        charset = "gb18030"  # GB18030 兼容 GB2312/GBK，减少缺字
    try:
        return raw.decode(charset, errors="replace"), charset
    except (LookupError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace"), "utf-8"


def fetch(url, timeout=10, _depth=0):
    """公开页面抓取：返回响应头/状态/耗时/重定向链/编码，重定向逐跳防 SSRF。"""
    if _depth > 10:
        return {"ok": False, "status": 0, "text": "", "content_type": "", "headers": {},
                "elapsed_ms": 0, "final_url": url, "redirect_chain": [],
                "error": "重定向次数超过 10 次，已终止"}
    if is_private_target(url):
        return {"ok": False, "status": 0, "text": "", "content_type": "", "headers": {},
                "elapsed_ms": 0, "final_url": url, "redirect_chain": [],
                "error": "拒绝访问私网或本地地址（仅允许公开网站体检）"}
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6"})
    started = time.time()
    guard = _SafeRedirectHandler()
    opener = urllib.request.build_opener(guard)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(MAX_BYTES + 1)
            truncated = len(raw) > MAX_BYTES
            if truncated:
                raw = raw[:MAX_BYTES]
            ctype = resp.headers.get("Content-Type", "")
            head_hint = raw[:1024].decode("latin-1", errors="replace")
            text, charset = decode_body(raw, ctype, head_hint)
            return {"ok": True, "status": getattr(resp, "status", 200), "text": text,
                    "content_type": ctype, "headers": {k.lower(): v for k, v in resp.headers.items()},
                    "elapsed_ms": int((time.time() - started) * 1000),
                    "final_url": getattr(resp, "geturl", lambda: url)(),
                    "redirect_chain": list(guard.chain), "charset": charset,
                    "truncated": truncated, "bytes": len(raw), "error": ""}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": int(getattr(e, "code", 0) or 0), "text": "", "content_type": "",
                "headers": {}, "elapsed_ms": int((time.time() - started) * 1000),
                "final_url": url, "redirect_chain": list(guard.chain), "error": "HTTP %s" % getattr(e, "code", "?")}
    except Exception as e:
        return {"ok": False, "status": 0, "text": "", "content_type": "", "headers": {},
                "elapsed_ms": int((time.time() - started) * 1000), "final_url": url,
                "redirect_chain": list(guard.chain),
                "error": "%s: %s" % (type(e).__name__, str(e)[:160])}


def is_html(resp):
    ctype = (resp.get("content_type") or "").lower()
    if "html" in ctype or "xml" in ctype and "sitemap" not in ctype:
        return True
    head = (resp.get("text") or "")[:300].lower()
    return "<html" in head or "<!doctype html" in head


def analyze_page(url, html):
    p = PageParser()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    data = p.result()
    data["url"] = url
    return data


def evaluate_extended(base_url, pages, robots_text, sitemap_text, llms_text):
    """v1.4.0 扩展站点检查（16 项，独立计分，不改核心 100 分与等级）。

    只使用已抓取页面能观察到的信号；不联网、不推测、不承诺被 AI 引用。
    """
    ext = []
    base_url = clean_url(base_url)
    n = max(1, len(pages))

    def add(cid, passed, detail):
        ext.append({"id": cid, "points": 4, "earned": 4 if passed else 0,
                    "passed": bool(passed), "detail": detail})

    def ratio(pred):
        return sum(1 for pg in pages if pred(pg)) / float(n)

    r_title = ratio(lambda pg: 8 <= len(pg.get("title", "")) <= 60)
    add("X01", r_title >= 0.8, "title 长度合规率 %.0f%%（8–60 字，阈值 80%%）" % (r_title * 100))
    r_desc = ratio(lambda pg: 30 <= len(pg.get("meta_description", "")) <= 160)
    add("X02", r_desc >= 0.8, "description 长度合规率 %.0f%%（30–160 字，阈值 80%%）" % (r_desc * 100))
    r_lang = ratio(lambda pg: bool(pg.get("lang")))
    add("X03", r_lang >= 0.8, "html lang 声明率 %.0f%%（阈值 80%%）" % (r_lang * 100))
    add("X04", base_url.lower().startswith("https://"), "站点协议：%s" % ("HTTPS" if base_url.lower().startswith("https://") else "HTTP"))
    host = site_host(base_url)
    r_canon = ratio(lambda pg: bool(pg.get("canonical")) and site_host(pg.get("canonical", "")) == host)
    add("X05", r_canon >= 0.8, "canonical 同源率 %.0f%%（阈值 80%%）" % (r_canon * 100))
    r_h2 = ratio(lambda pg: pg.get("h2_count", 0) >= 2)
    add("X06", r_h2 >= 0.5, "≥2 个 H2 的页面占比 %.0f%%（阈值 50%%）" % (r_h2 * 100))
    r_text = ratio(lambda pg: pg.get("text_chars", 0) >= 300)
    add("X07", r_text >= 0.5, "正文 ≥300 字页面占比 %.0f%%（阈值 50%%）" % (r_text * 100))
    r_links = ratio(lambda pg: len(internal_links(base_url, pg.get("links") or [])) >= 3)
    add("X08", r_links >= 0.5, "≥3 条站内链接页面占比 %.0f%%（阈值 50%%）" % (r_links * 100))
    faq = any("FAQPage" in (pg.get("schema_types") or []) or
              any(k in (pg.get("plain_text") or "")[:1200] for k in ("常见问题", "问答", "FAQ")) for pg in pages)
    add("X09", faq, "FAQ 结构或关键词：%s" % ("有" if faq else "无"))
    org = any("Organization" in (pg.get("schema_types") or []) for pg in pages)
    add("X10", org, "Organization JSON-LD：%s" % ("有" if org else "无"))
    prod = any(any(t in (pg.get("schema_types") or []) for t in ("Product", "Article", "BlogPosting", "Service")) for pg in pages)
    add("X11", prod, "Product/Article/Service JSON-LD：%s" % ("有" if prod else "无"))
    tsignal = ratio(lambda pg: bool(pg.get("time_datetimes")) or bool(pg.get("freshness_meta")))
    add("X12", tsignal >= 0.5, "结构化时间信号页面占比 %.0f%%（阈值 50%%）" % (tsignal * 100))
    imgs = [pg for pg in pages if pg.get("img_total", 0) > 0]
    alt_ok = sum(1 for pg in imgs if pg.get("img_with_alt", 0) / float(max(1, pg.get("img_total", 0))) >= 0.8)
    add("X13", not imgs or alt_ok >= 0.5 * len(imgs),
        "图片 alt 覆盖率：%d/%d 页面达标%s" % (alt_ok, len(imgs), "（无图片页面，按不适用通过）" if not imgs else ""))
    sitemap_decl = bool(re.search(r"Sitemap\s*:", robots_text or "", flags=re.I))
    add("X14", sitemap_decl, "robots.txt 声明 sitemap：%s" % ("是" if sitemap_decl else "否"))
    llms_items = len(re.findall(r"^\s*[-*]\s+\[", llms_text or "", flags=re.M))
    add("X15", llms_items >= 3, "llms.txt 列表项 %d（阈值 3）" % llms_items)
    loc_items = len(re.findall(r"<loc>", sitemap_text or "", flags=re.I))
    add("X16", loc_items >= 5, "sitemap.xml 条目 %d（阈值 5）" % loc_items)
    return ext


def evaluate_crawl(obs):
    """v1.5.0：27 项联网抓取检查（C01–C27）。

    纯函数：只读取 obs 中已采集的 HTTP 观察，不联网、不推测。
    obs = {
      base_url, home: fetch结果, robots: fetch结果, sitemap: fetch结果,
      llms: fetch结果, pages: [analyze_page结果], link_samples: [fetch结果],
      robots_text, sitemap_text, llms_text
    }
    每项 4 分，合计 108，归一化到 0–100。
    """
    out = []
    base_url = clean_url(obs.get("base_url", ""))
    home = obs.get("home") or {}
    robots = obs.get("robots") or {}
    sitemap = obs.get("sitemap") or {}
    pages = obs.get("pages") or []
    samples = obs.get("link_samples") or []
    robots_text = obs.get("robots_text") or ""
    sitemap_text = obs.get("sitemap_text") or ""
    home_page = pages[0] if pages else {}

    def add(cid, passed, detail):
        out.append({"id": cid, "points": 4, "earned": 4 if passed else 0,
                    "passed": bool(passed), "detail": detail})

    def hdr(name):
        return (home.get("headers") or {}).get(name.lower(), "")

    # --- 传输与响应层 C01–C08 ---
    add("C01", home.get("status") == 200,
        "首页 HTTP 状态 %s" % (home.get("status", "无响应")))
    https_ok = base_url.lower().startswith("https://") and bool(home.get("ok")) and \
        str(home.get("final_url", "")).lower().startswith("https://")
    add("C02", https_ok, "HTTPS 可用：%s" % ("是" if https_ok else "否或非 HTTPS"))
    add("C03", bool(home.get("content_type")),
        "Content-Type 响应头：%s" % (home.get("content_type") or "缺失"))
    add("C04", bool(home.get("ok")) and int(home.get("bytes") or 0) > 0 and not home.get("truncated"),
        "响应体 %s 字节，截断：%s" % (home.get("bytes", 0), "是" if home.get("truncated") else "否"))
    elapsed = int(home.get("elapsed_ms") or 0)
    add("C05", bool(home.get("ok")) and 0 < elapsed <= 5000,
        "首字节响应耗时 %dms（阈值 5000ms）" % elapsed)
    final_url = str(home.get("final_url") or base_url)
    add("C06", bool(home.get("ok")) and site_host(final_url) == site_host(base_url),
        "最终 URL 同域：%s（%s）" % ("是" if site_host(final_url) == site_host(base_url) else "否",
                                  final_url[:100]))
    chain = home.get("redirect_chain") or []
    add("C07", len(chain) <= 3, "重定向链 %d 跳（阈值 ≤3）" % len(chain))
    ct_header = hdr("content-type") or home.get("content_type") or ""
    charset_declared = "charset=" in ct_header.lower() or bool(home.get("charset")) or \
        bool(home_page.get("meta_charset"))
    ct_charset = (re.search(r"charset\s*=\s*([\w-]+)", ct_header, re.I).group(1)
                  if re.search(r"charset\s*=\s*([\w-]+)", ct_header, re.I) else (home.get("charset") or "无"))
    add("C08", charset_declared,
        "编码声明：%s（HTTP charset=%s，meta charset=%s）" % (
            "有" if charset_declared else "无", ct_charset, home_page.get("meta_charset") or "无"))

    # --- robots 细节 C09–C13 ---
    add("C09", robots.get("status") == 200,
        "robots.txt HTTP 状态 %s" % (robots.get("status", "无响应")))
    groups = parse_robots(robots_text)
    wildcard_full = any(
        "*" in [a.lower() for a in g.get("agents", [])] and
        any(p.strip() in ("/", "/*") for p in g.get("disallow", []))
        for g in groups)
    add("C10", not wildcard_full, "robots.txt 对 * 全站 Disallow：%s" % ("是" if wildcard_full else "否"))
    retrieval = [t for t, label, role in AI_BOTS if role == "retrieval"]
    blocked_ret = [t for t in retrieval if not bot_allowed(groups, t, "/")]
    add("C11", not blocked_ret,
        "检索类 AI 爬虫被屏蔽：%s" % (", ".join(blocked_ret) or "无"))
    delays = [int(x) for x in re.findall(r"crawl-delay\s*:\s*(\d+)", robots_text, re.I)]
    add("C12", not delays or max(delays) <= 10,
        "crawl-delay：%s（阈值 ≤10s）" % (", ".join(map(str, delays)) or "未声明"))
    sitemap_declared = bool(re.search(r"^\s*sitemap\s*:", robots_text, re.I | re.M))
    add("C13", sitemap_declared, "robots.txt 声明 Sitemap：%s" % ("是" if sitemap_declared else "否"))

    # --- sitemap 细节 C14–C18 ---
    add("C14", sitemap.get("status") == 200,
        "sitemap.xml HTTP 状态 %s" % (sitemap.get("status", "无响应")))
    sm_parsable = "<urlset" in sitemap_text.lower() or "<sitemapindex" in sitemap_text.lower()
    add("C15", sm_parsable, "sitemap 结构：%s" % ("可解析" if sm_parsable else "不可解析或缺失"))
    locs = re.findall(r"<loc>\s*([^<]+)</loc>", sitemap_text, re.I)
    add("C16", len(locs) >= 5, "sitemap URL 数 %d（阈值 ≥5）" % len(locs))
    same_host = sum(1 for u in locs if site_host(u.strip()) == site_host(base_url))
    ratio_host = same_host / float(len(locs)) if locs else 0.0
    add("C17", bool(locs) and ratio_host >= 0.8,
        "sitemap URL 同域占比 %.0f%%（阈值 80%%）" % (ratio_host * 100))
    add("C18", bool(re.search(r"<lastmod>", sitemap_text, re.I)),
        "sitemap lastmod 时间信号：%s" % ("有" if re.search(r"<lastmod>", sitemap_text, re.I) else "无"))

    # --- 内链可达 C19–C20 ---
    if samples:
        ok_n = sum(1 for s in samples if s.get("ok") and 200 <= int(s.get("status") or 0) < 300)
        bad_n = sum(1 for s in samples if int(s.get("status") or 0) >= 400)
        add("C19", ok_n / float(len(samples)) >= 0.8,
            "站内链接抽样可达 %d/%d（阈值 80%%）" % (ok_n, len(samples)))
        add("C20", bad_n == 0, "站内链接抽样 4xx/5xx %d 条" % bad_n)
    else:
        add("C19", True, "站内链接抽样为空（首页无可用内链，按不适用通过）")
        add("C20", True, "站内链接抽样为空（按不适用通过）")

    # --- 内容抽取 C21–C27 ---
    add("C21", "refresh" not in (home_page.get("meta_refresh") or ""),
        "首页 meta refresh：%s" % (home_page.get("meta_refresh") or "无"))
    xrt = hdr("x-robots-tag").lower()
    add("C22", "noindex" not in xrt and "none" not in xrt,
        "X-Robots-Tag：%s" % (hdr("x-robots-tag") or "未设置"))
    text_chars = int(home_page.get("text_chars") or 0)
    add("C23", text_chars >= 300,
        "服务端 HTML 正文字数 %d（阈值 ≥300，检查非纯 JS 渲染）" % text_chars)
    tlen = len(home_page.get("title", ""))
    add("C24", 8 <= tlen <= 60, "首页 title 长度 %d 字（8–60）" % tlen)
    img_total = int(home_page.get("img_total") or 0)
    img_alt = int(home_page.get("img_with_alt") or 0)
    alt_ratio = img_alt / float(img_total) if img_total else 1.0
    add("C25", alt_ratio >= 0.8,
        "首页图片 alt 覆盖率 %.0f%%（%d/%d，阈值 80%%）" % (alt_ratio * 100, img_alt, img_total))
    add("C26", bool(home_page.get("schema_types")),
        "JSON-LD @type：%s" % (", ".join(home_page.get("schema_types", [])) or "无"))
    add("C27", bool(home_page.get("lang")),
        "HTML lang：%s" % (home_page.get("lang") or "未声明"))

    return out


def evaluate_site(base_url, pages, robots_text, sitemap_text, llms_text, robots_fetch_ok=True):
    """Pure scoring function; pages is a list of analyze_page results."""
    base_url = clean_url(base_url)
    checks = []
    groups = parse_robots(robots_text or "")
    blocked = []
    for token, label, role in AI_BOTS:
        if not bot_allowed(groups, token, "/"):
            blocked.append({"bot": token, "label": label, "role": role})
    retrieval_blocked = [b for b in blocked if b["role"] == "retrieval"]
    training_blocked = [b for b in blocked if b["role"] == "training"]
    if not robots_fetch_ok or not (robots_text or "").strip():
        detail = "未发现可解析的 robots.txt（默认允许抓取）；建议显式声明 AI 爬虫规则"
        earned = 20 if not robots_text else 10
    else:
        detail = "检索类爬虫被屏蔽: %s；仅训练类被屏蔽: %s" % (
            ", ".join(b["bot"] for b in retrieval_blocked) or "无",
            ", ".join(b["bot"] for b in training_blocked) or "无",
        )
        earned = 20 if not retrieval_blocked else 0
    checks.append({"id": "ai_crawler_access", "points": 20, "earned": earned, "passed": earned == 20, "detail": detail})

    n = max(1, len(pages))

    def ratio(pred):
        return sum(1 for pg in pages if pred(pg)) / float(n)

    def add(cid, pts, passed, detail):
        checks.append({"id": cid, "points": pts, "earned": pts if passed else 0, "passed": bool(passed), "detail": detail})

    noindex_pages = [pg["url"] for pg in pages if any("noindex" in v for v in pg.get("meta_robots", []))]
    add("indexability", 12, bool(pages) and not noindex_pages,
        "noindex 页面: %s" % (", ".join(noindex_pages) or "无"))

    r_title = ratio(lambda pg: len(pg.get("title", "")) >= 8)
    add("title", 8, r_title >= 0.8, "title 完整率 %.0f%%（阈值 80%%）" % (r_title * 100))

    r_desc = ratio(lambda pg: len(pg.get("meta_description", "")) >= 30)
    add("meta_description", 6, r_desc >= 0.8, "description 完整率 %.0f%%（阈值 80%%）" % (r_desc * 100))

    r_h1 = ratio(lambda pg: pg.get("h1_count", 0) == 1)
    add("h1_single", 6, r_h1 >= 0.8, "唯一 H1 页面占比 %.0f%%（阈值 80%%）" % (r_h1 * 100))

    r_canon = ratio(lambda pg: bool(pg.get("canonical")))
    add("canonical", 4, r_canon >= 0.8, "canonical 覆盖率 %.0f%%（阈值 80%%）" % (r_canon * 100))

    schema_pages = [pg["url"] for pg in pages if pg.get("schema_types")]
    add("jsonld_entity", 8, bool(schema_pages),
        "含 JSON-LD 实体标记的页面 %d 个（用于实体清晰度，不保证被 AI 引用）" % len(schema_pages))

    r_struct = ratio(lambda pg: pg.get("h2_count", 0) >= 2 and pg.get("text_chars", 0) >= 300)
    add("answer_structure", 12, r_struct >= 0.5,
        "结构完整页面占比 %.0f%%（≥2 个 H2 且正文 ≥300 字；阈值 50%%）" % (r_struct * 100))

    def has_faq_compare(pg):
        blob = (pg.get("title", "") + " " + pg.get("plain_text", pg.get("text_excerpt", ""))[:1200]).lower()
        keys = ["faq", "常见问题", "问答", "对比", "比较", "哪个好", "vs", "alternativ", "替代方案", "怎么选", "价格", "收费"]
        return any(k in blob for k in keys)

    n_faq = sum(1 for pg in pages if has_faq_compare(pg))
    add("faq_comparison_signals", 8, n_faq > 0,
        "检测到问答/对比/价格类信号的页面 %d 个（基于标题与正文前 240 字的关键词信号，仅供人工复核）" % n_faq)

    sitemap_urls = len(re.findall(r"<loc>", sitemap_text or "", flags=re.I))
    add("sitemap", 6, sitemap_urls > 0 or "<urlset" in (sitemap_text or "").lower() or "<sitemapindex" in (sitemap_text or "").lower(),
        "sitemap.xml 可访问，条目数 %d" % sitemap_urls)

    llms_ok = bool(llms_text) and len(llms_text.strip()) >= 100 and ("#" in llms_text) and ("](" in llms_text or "http" in llms_text)
    add("llms_txt", 4, llms_ok,
        "llms.txt %s；信息性检查，公开证据显示其不是主流 AI 引用的杠杆" % ("存在且基本完整" if llms_ok else "缺失或过于简单"))

    year_now = date.today().year
    years = {str(year_now), str(year_now - 1)}

    def fresh(pg):
        if pg.get("freshness_meta") or pg.get("time_datetimes"):
            return True
        blob = pg.get("title", "") + " " + pg.get("plain_text", pg.get("text_excerpt", ""))[:3000]
        return any((y + "年") in blob or ("/" + y) in blob for y in years)

    r_fresh = ratio(fresh)
    add("freshness_signals", 6, r_fresh >= 0.5, "含时效信号页面占比 %.0f%%（阈值 50%%）" % (r_fresh * 100))

    ext = evaluate_extended(base_url, pages, robots_text, sitemap_text, llms_text)
    ext_score = round(100.0 * sum(c["earned"] for c in ext) / max(1, sum(c["points"] for c in ext)), 1)
    score = sum(c["earned"] for c in checks)
    return {
        "tool": "site_audit.py",
        "version": VERSION,
        "url": base_url,
        "score": score,
        "grade": grade_for(score),
        "checks": checks,
        "extended_checks": ext,
        "extended_score": ext_score,
        "extended_grade": grade_for(ext_score),
        "check_total": len(checks) + len(ext),
        "blocked_bots": blocked,
        "pages_crawled": len(pages),
        "pages": [
            {
                "url": pg["url"], "title": pg.get("title", ""), "h1_count": pg.get("h1_count", 0),
                "h2_count": pg.get("h2_count", 0), "text_chars": pg.get("text_chars", 0),
                "schema_types": pg.get("schema_types", []), "meta_robots": pg.get("meta_robots", []),
            }
            for pg in pages
        ],
        "notes": [
            "本结果为网站 AI 就绪度体检（确定性规则），不是 AI 回答中的实测可见度，也不保证被任何 AI 引用或推荐。",
            "llms.txt、JSON-LD 仅作信息性与实体清晰度检查；公开证据不支持把它们当作 AI 引用排名杠杆。",
            "关键词信号（问答/对比/价格）仅作候选提示，需人工复核。",
            "27 项联网抓取检查（C01–C27）为本次真实 HTTP 观察的确定性判定，独立于核心 100 分；不保证被任何 AI 引用。",
        ],
    }


def run_site_audit(url, max_pages=6, timeout=10):
    url = clean_url(url)
    if not url:
        raise ValueError("URL 无效：请提供 http(s) 开头的完整网址")
    max_pages = max(1, min(int(max_pages), 10))
    parts = urllib.parse.urlsplit(url)
    origin = "%s://%s" % (parts.scheme, parts.netloc)
    home = fetch(url, timeout=timeout)
    if not home["ok"] or not home["text"]:
        raise RuntimeError("首页抓取失败（%s）：%s。请确认网址可公开访问后重试。" % (url, home.get("error") or "无响应"))
    if not is_html(home):
        raise RuntimeError("首页不是 HTML 文档（Content-Type: %s），无法审计。" % (home.get("content_type") or "unknown"))
    robots = fetch(origin + "/robots.txt", timeout=timeout)
    robots_text = robots["text"] if robots["ok"] else ""
    sitemap_text = ""
    sm = fetch(origin + "/sitemap.xml", timeout=timeout)
    if sm["ok"]:
        sitemap_text = sm["text"]
    llms = fetch(origin + "/llms.txt", timeout=timeout)
    llms_text = llms["text"] if llms["ok"] else ""

    pages = [analyze_page(url, home["text"])]
    queue = internal_links(url, pages[0]["links"])
    seen = {url}
    link_samples = []
    for link in queue:
        if len(pages) >= max_pages:
            break
        if link in seen:
            continue
        seen.add(link)
        r = fetch(link, timeout=timeout)
        link_samples.append(r)
        if r["ok"] and r["text"] and is_html(r):
            pages.append(analyze_page(link, r["text"]))
        time.sleep(0.15)
    result = evaluate_site(url, pages, robots_text, sitemap_text, llms_text, robots_fetch_ok=robots["ok"])
    # v1.5.0：27 项联网抓取检查，基于本次真实抓取观察
    crawl_obs = {
        "base_url": url, "home": home, "robots": robots, "sitemap": sm, "llms": llms,
        "pages": pages, "link_samples": link_samples,
        "robots_text": robots_text, "sitemap_text": sitemap_text, "llms_text": llms_text,
    }
    crawl_checks = evaluate_crawl(crawl_obs)
    crawl_earned = sum(c["earned"] for c in crawl_checks)
    crawl_possible = sum(c["points"] for c in crawl_checks)
    crawl_score = round(100.0 * crawl_earned / max(1, crawl_possible), 1)
    result["crawl_checks"] = crawl_checks
    result["crawl_score"] = crawl_score
    result["crawl_grade"] = grade_for(crawl_score)
    result["crawl_passed"] = sum(1 for c in crawl_checks if c["passed"])
    result["check_total"] = result["check_total"] + len(crawl_checks)
    result["fetch_log"] = [
        {"url": home.get("final_url") or url, "status": home.get("status"), "ms": home.get("elapsed_ms"),
         "bytes": home.get("bytes"), "characters": home.get("charset"), "error": home.get("error")},
        {"url": "%s/robots.txt" % origin, "status": robots.get("status"), "error": robots.get("error")},
        {"url": "%s/sitemap.xml" % origin, "status": sm.get("status"), "error": sm.get("error")},
        {"url": "%s/llms.txt" % origin, "status": llms.get("status"), "error": llms.get("error")},
    ] + [
        {"url": str(s.get("final_url") or ""), "status": s.get("status"), "ms": s.get("elapsed_ms"),
         "error": s.get("error")}
        for s in link_samples
    ]
    result["robots_txt_found"] = bool(robots["ok"] and robots["text"].strip())
    result["sitemap_found"] = bool(sm["ok"])
    result["llms_txt_found"] = bool(llms["ok"])
    return result


def _selftest():
    errors = []
    # private/local address guard
    for blocked in ("http://127.0.0.1", "http://localhost", "http://10.0.0.5",
                    "http://192.168.1.1", "http://[::1]", "http://169.254.1.1"):
        if not is_private_target(blocked):
            errors.append("private target should be blocked: %s" % blocked)
    if is_private_target("https://www.example.com/"):
        errors.append("public host should not be blocked (offline DNS may fail; must stay False)")
    # robots parsing
    robots = "User-agent: *\nDisallow: /private\n\nUser-agent: GPTBot\nDisallow: /\n\nUser-agent: PerplexityBot\nDisallow: /\n"
    groups = parse_robots(robots)
    if bot_allowed(groups, "PerplexityBot", "/"):
        errors.append("PerplexityBot should be blocked")
    if bot_allowed(groups, "GPTBot", "/"):
        errors.append("GPTBot should be blocked")
    if not bot_allowed(groups, "Googlebot", "/") or bot_allowed(groups, "Googlebot", "/private/x"):
        errors.append("wildcard group rules wrong")
    same_len = parse_robots("User-agent: CCBot\nAllow: /\nDisallow: /\n")
    if not bot_allowed(same_len, "CCBot", "/"):
        errors.append("same-length allow should win over disallow")

    html_home = """<!doctype html><html lang="zh-CN"><head><title>示例演示站点 - 企业服务说明</title>
    <meta name="description" content="这是一段用于自测的页面描述，长度超过三十个字符，用来验证描述检查逻辑是否生效。">
    <link rel="canonical" href="https://demo.example/">
    <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"Demo"},{"@type":"FAQPage"}]}</script>
    </head><body><h1>演示标题</h1><h2>常见问题</h2><p>""" + ("内容" * 170) + """</p><h2>价格对比</h2>
    <p>更新于 2026年12月。对比竞品与替代方案。</p><a href="/pricing">价格</a></body></html>"""
    pg = analyze_page("https://demo.example/", html_home)
    if pg["h1_count"] != 1 or pg["h2_count"] != 2:
        errors.append("heading counts wrong")
    if "FAQPage" not in pg["schema_types"] or "Organization" not in pg["schema_types"]:
        errors.append("json-ld @graph types not parsed")
    clean_robots = "User-agent: *\nAllow: /\n"
    res = evaluate_site("https://demo.example/", [pg], clean_robots, "<urlset><url><loc>https://demo.example/</loc></url></urlset>",
                        "# Demo\n\n- [Home](https://demo.example/)\n" + "x" * 110)
    if res["score"] != 100 or res["grade"] != "A":
        errors.append("expected 100/A on perfect demo, got %s/%s" % (res["score"], res["grade"]))
    res2 = evaluate_site("https://demo.example/", [pg], "User-agent: *\nDisallow: /\n", "", "")
    if res2["checks"][0]["passed"]:
        errors.append("blocked site should fail crawler access check")
    if res2["score"] >= 100:
        errors.append("blocked site should lose points")
    # idempotence of pure evaluation
    if json.dumps(res, ensure_ascii=False, sort_keys=True) != json.dumps(
            evaluate_site("https://demo.example/", [pg], clean_robots, "<urlset><url><loc>https://demo.example/</loc></url></urlset>",
                          "# Demo\n\n- [Home](https://demo.example/)\n" + "x" * 110), ensure_ascii=False, sort_keys=True):
        errors.append("evaluate_site is not deterministic")
    # v1.3.0: advise 离线建议生成（确定性 + 优先级排序）
    adv = build_advice(res)
    if not isinstance(adv.get("items"), list) or "boundary" not in adv:
        errors.append("build_advice did not return expected structure")
    if build_advice(res) != adv:
        errors.append("build_advice is not deterministic")
    # v1.4.0: extended checks (16) => 27 total, independent score
    if len(res.get("extended_checks") or []) != 16 or res.get("check_total") != 28:
        errors.append("extended checks missing: ext=%s total=%s" % (len(res.get("extended_checks") or []), res.get("check_total")))
    if not (0 <= res.get("extended_score", -1) <= 100):
        errors.append("extended_score out of range")
    if res2.get("check_total") != 28 or "X15" not in [i["check_id"] for i in build_advice(res2)["items"]]:
        errors.append("blocked site should surface extended advice items (X15)")
    # v1.5.0: 27 项联网抓取检查（纯函数，离线观察对象）
    good_obs = {
        "base_url": "https://demo.example/",
        "home": {"ok": True, "status": 200, "bytes": 9000, "truncated": False, "elapsed_ms": 320,
                 "final_url": "https://demo.example/", "redirect_chain": [], "content_type": "text/html; charset=utf-8",
                 "charset": "utf-8", "headers": {"x-robots-tag": ""}, "error": ""},
        "robots": {"status": 200}, "sitemap": {"status": 200}, "llms": {"status": 200},
        "pages": [pg], "link_samples": [],
        "robots_text": "User-agent: *\nAllow: /\nSitemap: https://demo.example/sitemap.xml\n",
        "sitemap_text": "<urlset>" + "".join("<url><loc>https://demo.example/p%d</loc><lastmod>2026-12-01</lastmod></url>" % i for i in range(6)) + "</urlset>",
        "llms_text": "",
    }
    crawl = evaluate_crawl(good_obs)
    if len(crawl) != 27 or [c["id"] for c in crawl] != ["C%02d" % i for i in range(1, 28)]:
        errors.append("crawl checks must be exactly C01-C27")
    if not all(c["passed"] for c in crawl):
        fails = [c["id"] for c in crawl if not c["passed"]]
        errors.append("good crawl obs should pass all 27, failed: %s" % fails)
    # 降级观察：首页 500、robots 屏蔽、sitemap 404、链接 4xx，应触发对应 C 项失败
    bad_obs = dict(good_obs)
    bad_obs["home"] = dict(good_obs["home"], status=500, ok=False, elapsed_ms=9000,
                           headers={"x-robots-tag": "noindex"}, final_url="https://other.example/")
    bad_obs["robots"] = {"status": 404}
    bad_obs["sitemap"] = {"status": 404}
    bad_obs["robots_text"] = "User-agent: *\nDisallow: /\nCrawl-delay: 60\n"
    bad_obs["sitemap_text"] = ""
    bad_obs["link_samples"] = [{"ok": False, "status": 404}, {"ok": False, "status": 500}]
    bad_crawl = evaluate_crawl(bad_obs)
    bad_ids = [c["id"] for c in bad_crawl if not c["passed"]]
    for must_fail in ("C01", "C05", "C06", "C09", "C10", "C11", "C12", "C13", "C14", "C15", "C16", "C18", "C19", "C20", "C22"):
        if must_fail not in bad_ids:
            errors.append("degraded crawl obs should fail %s" % must_fail)
    if json.dumps(crawl, ensure_ascii=False, sort_keys=True) != json.dumps(
            evaluate_crawl(good_obs), ensure_ascii=False, sort_keys=True):
        errors.append("evaluate_crawl is not deterministic")
    # advise 覆盖 C 项
    res_crawl = dict(res)
    res_crawl["crawl_checks"] = bad_crawl
    cids_adv = [i["check_id"] for i in build_advice(res_crawl)["items"]]
    if "C01" not in cids_adv or "C14" not in cids_adv:
        errors.append("advice should surface crawl check ids C01/C14")
    # 编码解码：GBK 中文不应乱码成 U+FFFD
    gb = "中文品牌企业服务".encode("gb18030")
    decoded, enc = decode_body(gb, "text/html; charset=gb2312")
    if "\ufffd" in decoded or "中文" not in decoded or enc != "gb18030":
        errors.append("GB2312 decode failed: %s / %s" % (decoded, enc))
    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print("site_audit selftest: PASS (robots, parser, scoring, idempotence, advise, 28-check depth, 27 crawl checks, decode, SSRF)")
    return 0



ADVICE = {
    "ai_crawler_access": ("P0", "显式声明允许检索类 AI 爬虫（GPTBot/PerplexityBot 等）访问公开页面；不要把训练类与检索类一并屏蔽。", "robots.txt"),
    "indexability": ("P0", "移除公开落地页的 noindex，确保可被检索引擎与 AI 检索侧发现。", "页面 meta robots"),
    "title": ("P1", "为 ≥80% 页面补齐 8 字以上的描述性 title，直接写品类与品牌。", "页面 title"),
    "meta_description": ("P1", "为 ≥80% 页面补齐 ≥30 字 description，含品类、受众与差异点。", "meta description"),
    "h1_single": ("P1", "每页保持唯一 H1，且与页面主题一致。", "页面 H1"),
    "canonical": ("P2", "补齐 canonical，减少重复页稀释实体信号。", "link rel=canonical"),
    "jsonld_entity": ("P1", "在首页与核心产品页加 Organization/Product JSON-LD，帮助实体消歧；不保证被引用。", "JSON-LD"),
    "answer_structure": ("P1", "核心页拆成 ≥2 个 H2，正文 ≥300 字，把问答式表述前置。", "正文结构"),
    "faq_comparison_signals": ("P1", "补充常见问题/对比/价格类小节，覆盖高意图问题；关键词仅为候选，需人工复核。", "问答/对比内容"),
    "sitemap": ("P1", "发布可访问的 sitemap.xml 并在 robots.txt 声明。", "sitemap.xml"),
    "llms_txt": ("P2", "可补 llms.txt 作为信息性入口，但公开证据不支持其为引用杠杆，优先级最低。", "llms.txt"),
    "freshness_signals": ("P1", "在 ≥50% 页面展示明确的时间/版本信号，避免内容陈旧印象。", "时效信号"),
    "X01": ("P2", "把 title 控制在 8–60 字，直接写品牌与品类，避免空泛标题。", "title"),
    "X02": ("P1", "把 description 控制在 30–160 字，补齐受众、场景与差异点。", "meta description"),
    "X03": ("P2", "为 html 标签声明 lang（如 zh-CN），帮助语言与地域识别。", "html lang"),
    "X04": ("P0", "全站启用 HTTPS，避免明文站点被判定为低可信来源。", "协议"),
    "X05": ("P1", "canonical 指向本站同源 URL，避免域名变体稀释实体信号。", "canonical"),
    "X06": ("P1", "核心页拆成 ≥2 个 H2，形成可摘取的问答式结构。", "H2 结构"),
    "X07": ("P1", "核心页正文扩展到 ≥300 字，补足可被摘取的完整表述。", "正文长度"),
    "X08": ("P2", "每页保留 ≥3 条有效站内链接，强化主题聚合与可达性。", "内链"),
    "X09": ("P1", "补 FAQPage 结构或常见问题小节，覆盖高意图问法。", "FAQ"),
    "X10": ("P1", "在首页补 Organization JSON-LD，明确实体名称与域名。", "Organization JSON-LD"),
    "X11": ("P2", "在产品/文章页补 Product、Article 或 Service JSON-LD。", "页面级 JSON-LD"),
    "X12": ("P1", "用 time 标签或 article:modified_time 标注更新时间。", "结构化时间"),
    "X13": ("P2", "为图片补齐 alt 文本（≥80%），说明产品与场景。", "图片 alt"),
    "X14": ("P2", "在 robots.txt 声明 Sitemap 地址，便于发现全部公开页。", "robots.txt"),
    "X15": ("P2", "llms.txt 至少列出 3 个带链接的条目；仅作信息性入口。", "llms.txt"),
    "X16": ("P2", "sitemap.xml 至少覆盖 5 个公开页面。", "sitemap.xml"),
    # v1.5.0: C01–C27 联网抓取检查的可执行修复建议
    "C01": ("P0", "排查首页无法访问（防火墙/CDN/源站），确保公开 HTTP 200。", "首页可达性"),
    "C02": ("P0", "部署有效 TLS 证书并强制 HTTPS；避免证书过期或链不完整。", "HTTPS"),
    "C03": ("P1", "为 HTML 响应声明 Content-Type（text/html; charset=utf-8）。", "HTTP 响应头"),
    "C04": ("P1", "排查响应体为空或被截断（压缩/分块/代理问题），保证完整 HTML 送达。", "响应体"),
    "C05": ("P1", "优化首字节响应（CDN、缓存、数据库查询），把 TTFB 降到 5 秒内。", "响应速度"),
    "C06": ("P1", "取消跳转到第三方域名的镜像页，统一到品牌主域。", "重定向"),
    "C07": ("P2", "缩短重定向链到 ≤3 跳，避免多级跳转丢失抓取预算。", "重定向"),
    "C08": ("P1", "在 HTTP 头或 meta 声明字符编码（推荐 utf-8），避免中文乱码。", "字符编码"),
    "C09": ("P0", "发布 robots.txt 并确保返回 200；404 不等于允许所有爬虫。", "robots.txt"),
    "C10": ("P0", "移除 robots.txt 中对 * 的 Disallow: /，否则全站不可抓取。", "robots.txt"),
    "C11": ("P0", "放行检索类 AI 爬虫（Googlebot/OAI-SearchBot/PerplexityBot 等），区分训练类。", "robots.txt"),
    "C12": ("P2", "把 crawl-delay 控制在 10 秒内，避免过长 delays 拖慢抓取。", "robots.txt"),
    "C13": ("P2", "在 robots.txt 声明 Sitemap 绝对地址，便于发现全部公开页。", "robots.txt"),
    "C14": ("P1", "发布可访问的 sitemap.xml（HTTP 200）。", "sitemap.xml"),
    "C15": ("P1", "用标准 urlset 或 sitemapindex 结构重写 sitemap。", "sitemap.xml"),
    "C16": ("P2", "sitemap 至少收录 5 个公开页面。", "sitemap.xml"),
    "C17": ("P2", "从 sitemap 移除跨域或失效 URL，保持 ≥80% 同域。", "sitemap.xml"),
    "C18": ("P2", "为 sitemap URL 增加 lastmod 时间信号，帮助识别更新。", "sitemap.xml"),
    "C19": ("P1", "修复站内失效链接，保证抽样可达率 ≥80%。", "内链可达性"),
    "C20": ("P1", "排查内链 4xx/5xx（路径变更/权限/重定向错误），逐条修复。", "内链健康"),
    "C21": ("P1", "移除 meta refresh 跳转，改用服务端 301 或直接渲染内容。", "meta refresh"),
    "C22": ("P0", "移除 X-Robots-Tag 中的 noindex/none，否则页面会被排除索引。", "HTTP 响应头"),
    "C23": ("P0", "把正文放进服务端 HTML（SSR/静态），避免仅客户端渲染导致抽取为空。", "服务端渲染"),
    "C24": ("P2", "把首页 title 控制在 8–60 字，写明品牌与品类。", "title"),
    "C25": ("P2", "为图片补齐 alt（≥80%），说明产品与场景。", "图片 alt"),
    "C26": ("P1", "在首页补可解析的 JSON-LD（Organization/Product 等 @type）。", "JSON-LD"),
    "C27": ("P2", "为 html 标签声明 lang（如 zh-CN），帮助语言与地域识别。", "html lang"),
}


def build_advice(result):
    """从 site_audit.json 生成离线可执行建议清单（不联网、不编造）。"""
    checks = list(result.get("checks") or []) + list(result.get("extended_checks") or []) + \
        list(result.get("crawl_checks") or [])
    items = []
    for c in checks:
        if c.get("passed"):
            continue
        cid = c.get("id", "")
        pri, action, target = ADVICE.get(cid, ("P2", "按检查结果人工复核该项。", cid))
        items.append({"check_id": cid, "priority": pri, "action": action, "target": target,
                      "detail": c.get("detail", ""), "points_lost": c.get("points", 0) - c.get("earned", 0)})
    order = {"P0": 0, "P1": 1, "P2": 2}
    items.sort(key=lambda x: (order.get(x["priority"], 9), -x["points_lost"]))
    return {
        "tool": "site_audit.py advise", "version": VERSION, "url": result.get("url", ""),
        "score": result.get("score"), "grade": result.get("grade"),
        "items": items,
        "boundary": "站点就绪度是确定性规则体检，不是 AI 回答中的实测可见度；建议不保证被任何 AI 引用或推荐。",
    }


def cmd_advise(inp, out):
    result = json.load(open(inp, encoding="utf-8"))
    adv = build_advice(result)
    L = ["# 站点 AI 就绪度改进行动清单", "", "站点：%s ｜ 得分 %s/100（%s）" % (adv["url"], adv["score"], adv["grade"]), "",
         "说明：%s" % adv["boundary"], "", "| 优先级 | 检查项 | 失分 | 动作 | 目标 |", "|---|---|---:|---|---|"]
    for it in adv["items"]:
        L.append("| %s | %s | %d | %s | %s |" % (it["priority"], it["check_id"], it["points_lost"], it["action"], it["target"]))
    if not adv["items"]:
        L.append("| — | 全部通过 | 0 | 无需整改，保持现状并定期复测 | — |")
    L += ["", "生成方式：site_audit.py advise（离线、确定性、仅基于本次 site_audit.json）。"]
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    print("ADVICE OK: %s | %d items (P0=%d P1=%d P2=%d)" % (
        out, len(adv["items"]),
        sum(1 for i in adv["items"] if i["priority"] == "P0"),
        sum(1 for i in adv["items"] if i["priority"] == "P1"),
        sum(1 for i in adv["items"] if i["priority"] == "P2")))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="站点 AI 就绪度体检（确定性检查，标准库离线可跑）")
    ap.add_argument("url", nargs="?", help="要审计的公开网址")
    ap.add_argument("--max-pages", type=int, default=6, help="最多抓取页面数，1-10，默认 6")
    ap.add_argument("--timeout", type=int, default=10, help="单页超时秒数，默认 10")
    ap.add_argument("--out", default="site_audit.json", help="输出 JSON 路径，默认 site_audit.json")
    ap.add_argument("--selftest", action="store_true", help="离线自测，不联网")
    ap.add_argument("--advise", nargs=2, metavar=("SITE_AUDIT_JSON", "OUT_MD"), help="离线生成站点改进行动清单")
    args = ap.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.advise:
        return cmd_advise(args.advise[0], args.advise[1])
    if not args.url:
        ap.print_help()
        return 2
    try:
        result = run_site_audit(args.url, max_pages=args.max_pages, timeout=args.timeout)
    except Exception as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("Site readiness: %s/100 (Grade %s) | pages=%d | blocked bots=%s" % (
        result["score"], result["grade"], result["pages_crawled"],
        ",".join(b["bot"] for b in result["blocked_bots"]) or "none"))
    for c in result["checks"]:
        print("  [%s] %-24s %2d/%2d  %s" % ("PASS" if c["passed"] else "FAIL", c["id"], c["earned"], c["points"], c["detail"]))
    if "crawl_score" in result:
        print("Crawl checks: %s/100 (Grade %s) | passed=%d/27 | checks=%d" % (
            result["crawl_score"], result["crawl_grade"], result["crawl_passed"], result["check_total"]))
    print("Saved:", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
