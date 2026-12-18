# 站点 AI 就绪度检查说明（Site Readiness）

站点就绪度是对公开官网的**确定性规则体检**，回答「为什么 AI 可能检索不到或读不懂你」，不是 AI 回答中的实测可见度，也不保证被引用。实现见 `../scripts/site_audit.py`，默认抓取首页 + 最多 N 个站内链接、robots.txt、sitemap.xml、llms.txt，仅做普通公开抓取（UA 可识别、单页超时 10 秒、最多 10 页）。所有重定向逐跳做私网/本地地址校验（SSRF 防护），响应体按 HTTP/meta charset 解码（GB2312/GBK 按 GB18030 兼容解码）。

v1.5.0 起，站点体检输出三组互相独立的检查：**核心 12 项（100 分，A–E 等级）**、**扩展 16 项（X01–X16，独立计分）**、**联网抓取 27 项（C01–C27，独立计分）**，共 55 项。三组均不进入 GEO 可见度指数。

## 1. 十二项检查与分值（合计 100）

| 检查 ID | 检查内容 | 分值 | 通过条件 |
|---|---|---:|---|
| ai_crawler_access | robots.txt 对检索类 AI 爬虫的放行情况 | 20 | 未被以下任一屏蔽：Googlebot、OAI-SearchBot、ChatGPT-User、ClaudeBot、Claude-SearchBot、PerplexityBot、Bytespider；训练类（GPTBot、Google-Extended、CCBot）被屏蔽只提示、不扣分 |
| indexability | 页面是否被 noindex 屏蔽 | 12 | 抓取到的页面均无 noindex（meta robots） |
| title | 页面标题 | 8 | ≥ 80% 页面 title 长度 ≥ 8 字符 |
| meta_description | 页面描述 | 6 | ≥ 80% 页面 description ≥ 30 字符 |
| h1_single | 唯一 H1 | 6 | ≥ 80% 页面恰好 1 个 H1 |
| canonical | 规范链接 | 4 | ≥ 80% 页面有 canonical |
| jsonld_entity | JSON-LD 实体标记 | 8 | 至少 1 页含可解析的 JSON-LD（@type） |
| answer_structure | 正文可解析 | 12 | ≥ 50% 页面有 ≥ 2 个 H2 且正文 ≥ 300 字 |
| faq_comparison_signals | 问答/对比/价格信号 | 8 | 至少 1 页标题或正文前 1200 字含 FAQ/常见问题/问答/对比/哪个好/vs/替代/怎么选/价格/收费 等词 |
| sitemap | sitemap.xml | 6 | 可访问且含 urlset / sitemapindex / loc |
| llms_txt | llms.txt | 4 | 存在、≥ 100 字符、含 Markdown 标题与链接；仅作信息性检查 |
| freshness_signals | 时效信号 | 6 | ≥ 50% 页面含 article:published_time / modified_time / time datetime / 近两年年份 |

等级：A ≥ 85；B 70–84；C 55–69；D 40–54；E < 40。

## 1b. 联网抓取检查 C01–C27（v1.5.0，独立计分）

全部基于本次真实 HTTP 观察，不推测、不联网补抓；每项 4 分，合计 108，归一到 0–100 并给 A–E 等级。结果在 `site_audit.json` 的 `crawl_checks` / `crawl_score` / `crawl_grade` / `crawl_passed` 字段，抓取明细在 `fetch_log`。

| 分组 | 检查 ID | 内容 | 通过条件 |
|---|---|---|---|
| 传输 C01–C08 | C01 | 首页可达 | HTTP 200 |
| | C02 | HTTPS 可用 | HTTPS 请求成功且最终 URL 为 HTTPS |
| | C03 | Content-Type | 响应头存在 |
| | C04 | 响应体完整 | 非空且未截断 |
| | C05 | 响应速度 | 首字节 ≤ 5 秒 |
| | C06 | 同域落地 | 最终 URL 与请求同主域 |
| | C07 | 重定向链 | ≤ 3 跳 |
| | C08 | 编码声明 | HTTP charset 或 meta charset |
| robots C09–C13 | C09 | robots.txt | HTTP 200 |
| | C10 | 全站屏蔽 | 未对 `*` 设置 `Disallow: /` |
| | C11 | 检索爬虫放行 | 7 类检索类 AI 爬虫全部放行 |
| | C12 | crawl-delay | ≤ 10 秒 |
| | C13 | Sitemap 声明 | robots.txt 声明 Sitemap |
| sitemap C14–C18 | C14 | sitemap 可达 | HTTP 200 |
| | C15 | 结构可解析 | urlset / sitemapindex |
| | C16 | 条目数 | ≥ 5 |
| | C17 | 同域占比 | ≥ 80% |
| | C18 | 时间信号 | 含 lastmod |
| 内链 C19–C20 | C19 | 抽样可达率 | ≥ 80%（无内链按不适用通过） |
| | C20 | 抽样无错 | 无 4xx/5xx |
| 内容 C21–C27 | C21 | meta refresh | 无跳转屏蔽 |
| | C22 | X-Robots-Tag | 无 noindex/none |
| | C23 | 服务端正文 | 首页正文 ≥ 300 字（非纯 JS 渲染） |
| | C24 | title 长度 | 8–60 字 |
| | C25 | 图片 alt | 覆盖率 ≥ 80% |
| | C26 | JSON-LD | 可解析且含 @type |
| | C27 | html lang | 已声明 |

**边界**：C09–C18 用于诊断技术可发现性，不把「声明 Sitemap / 放行爬虫 / 加 lastmod」当作被 AI 引用的充分条件；C23 仅检查服务端 HTML 是否含正文，不判断内容质量。抽样可达率只看首页前 N 条内链，不能代替全站爬虫日志。`--advise` 会把 C 项未通过项映射为 P0/P1/P2 行动清单。

## 2. 使用方式

```bash
python "<技能目录>/scripts/site_audit.py" https://www.example-brand.com --max-pages 6 --out "<客户目录>/site_audit.json"
python "<技能目录>/scripts/site_audit.py" --selftest   # 离线自测，不联网
```

- 抓取失败、首页非 HTML 时脚本明确报错退出（退出码 1），不编造分数；网络受限时跳过站点体检，报告标注「未执行」。
- 将 site_audit.json 放入客户目录后重新运行 analyze 与 report，报告会新增站点就绪度章节并在行动清单中生成 ACCESS_FIX / ONSITE_STRUCTURE / ONSITE_HYGIENE。
- 关键词信号（faq_comparison_signals、freshness_signals）是规则候选，需人工打开页面复核；不是语义判断。

## 3. 结果解读与修复优先级

1. **先看 ai_crawler_access 与 indexability**：被 robots 屏蔽或被 noindex，后续内容优化基本无效；先修这两项。
2. **再看 answer_structure 与问答/对比信号**：核心页能否被直接抽取答案；配合优化手册 §2.8。
3. **基础项（title / description / H1 / canonical / sitemap / freshness）**：低成本补齐，影响可读性与收录。
4. **JSON-LD 与 llms.txt 是信息性项**：用于实体清晰度与开发者文档，不要当成引用提升的捷径。

## 4. 证据边界（不要对客户过度承诺）

- **robots.txt**：屏蔽训练类爬虫（GPTBot、Google-Extended、CCBot）与屏蔽检索类爬虫影响不同；屏蔽 Google-Extended 并不能让品牌退出 Google AI Overviews。企业按自身内容授权策略选择，不把「全部放行」当唯一正确答案。
- **llms.txt**：目前没有主流消费级 AI 搜索官方声明依赖它；公开日志研究显示 AI 爬虫很少请求它。它适合开发者文档场景，不是引用杠杆，只给 4 分信息性分值。
- **JSON-LD / Schema**：Google 明确 AI 功能不需要特殊标记，公开对照研究未发现引用提升；它主要服务于富结果与实体清晰度（FAQ 富结果也已于 2026-05 停止展示），不是排名保证。
- **内容切块 / 固定字数段落**：没有可靠证据支持「切成 40–60 词」能提升引用；按清晰结构与直接回答写即可。
- **JS 渲染**：部分 AI 爬虫不执行 JavaScript，正文若只在客户端渲染，抓取到的文本可能为空；应保证正文在服务端 HTML 中。
- **关键词信号**：脚本只读首页与正文前 1200 字做匹配，可能漏掉折叠内容或误判；以人工复核为准。

## 5. 与实测回答的关系

- 站点体检全过但回答里没有品牌 → 问题更可能在内容覆盖、第三方信源与竞争格局，回到回答层指标与优化手册 §2.1–2.2。
- 站点体检不过但回答里偶尔出现品牌 → 品牌可能靠第三方信源被提及，自有页面贡献低（看 D3 自有引用率）；修复站点可提升可控性，但复测仍需以回答层为准。
