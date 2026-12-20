# GEO / AI 可见度审计工具能力对标（公开资料口径）

> 数据截至 2026-12-18；2026-12-21 公开信息复查（见 §6）。全部来自厂商官网、官方帮助页与公开评测，**未登录任何平台实操验证**。
> 价格与功能改价频繁，采购或引用前须以官网实时页为准。本文件是定位参考，不是实测报告。

## 1. 核心结论

| 结论 | 说明 |
|---|---|
| 商用工具默认形态是「云端定时自动采集」 | 绑定提示词集 → 每日在 AI 平台跑 → 仪表盘。在引擎数/提示词数/频次上，人工采样 Skill 无法竞争，也不应竞争 |
| **「可验证性」是全行业公开空白列** | 8 家主流工具均未公开承诺 sha256 固化、哈希链、失败留痕、第三方离线复算。最接近的是 Otterly 全档位导出原始回答 CSV/JSON、Peec 的 Chats 导出、Profound 企业版 API 逐次执行行——但都只是「能看到原文」，不是「可验证没被改过」 |
| 最接近的对标对象是 Elmo 的 `aeo` Skill | stdlib-only 脚本 + 每条结论附一手来源 + 手工采样协议作为回退（MIT 开源）；但它**没有 sha256 证据链、没有离线复算**，且自述手工采样只能得到 rough first baseline |
| 行业评测（AnswerOptimizer, 2026-11） | 「截至 2026 年 11 月，未发现对任何 GEO 工具数据的独立验证」 |
| 2026-12-21 复查 | 定位未变：头部工具持续加码自动采集/Agent/dashboard，公开资料仍未见 sha256 哈希链 + 第三方离线复算能力；但价格与档位变动大，见 §6 |
| 价格带 | 自助档 $29（Otterly Lite）/ $95（Peec Starter）/ $99（Semrush）/ $250（Scrunch Core）/ $295（AthenaHQ）起；Profound 品牌侧自助档已于 2026-09 退役（见 §6）；企业合同 $2,000–5,000+/月；本 Skill 直接可比成本 $0 + 人力 |

## 2. 同维度能力矩阵

| 维度 | 本 Skill | Profound | Peec | Otterly | Scrunch | AthenaHQ | Semrush | Ahrefs BR | Elmo aeo Skill |
|---|---|---|---|---|---|---|---|---|---|
| 自动采集 AI 回答 | 否（人工落盘） | 是 | 是 | 是 | 是 | 是 | 是 | 是 | 是 |
| 多引擎覆盖 | 取决于人，可含国产 AI | 企业版最多 10（2026-12 口径） | 自助 3，企业 26 | 7 引擎可选（2026-11 起，credit 计费） | Core 4 / 企业 9 | Starter 11 | 4–6 | 6 表面 | 10+，可自托管 |
| 原始回答可见 | 是（人工落盘原件） | 是（企业 API） | 是（Chats/CSV） | 是（全档 CSV/JSON） | 是（Responses API） | 弱 | 弱（SERP 快照） | 是（CSV） | 是 |
| **sha256 / 防篡改 / 离线复算** | **是（核心特性）** | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 |
| 失败/缺失留痕并排除分母 | 是 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 需查源码 |
| 方法论公开可复算 | 是（Skill 即文档） | 部分 | 计点口径 | 计点口径 | 计费口径 | 信用点口径 | 配额 | 索引方法论详 | 开源 + 证据文件 |
| 站点技术体检 | 55 项（含 27 项联网抓取） | Agent Analytics | 弱 | GEO Audit（Crawlability/Content） | 站点优化 | 弱 | AI Search Checks | Bot Analytics | 17 爬虫 robots 审计 |
| 交付形态 | 文件包，可离线、无账号 | SaaS | SaaS | SaaS | SaaS | SaaS | SaaS 模块 | SaaS 模块 | 开源 + Skill |
| 成本 | $0 + 人力 | 品牌侧仅企业定制（$2k–5k+/月，Vendr 中位 ~$34.5k/年）；Agency $99+$399/客户 | $95/$245/$495 | $29/$189/$489（2026-11 改 credit 计费，价未变） | $250 | $295/$499/$2k+ | $99/域名 | $50 + $199/平台 | 自托管免费 |

## 3. 本 Skill 的可 defend 定位

**不要比覆盖面和频次，要比可验证性。**

1. **唯一空白列**：证据包 sha256 固化 + 哈希链 + 失败留痕 + 失败排除分母 + 任何人拿离线 Python 标准库即可复算。8 家均未公开同类能力。
2. **产品化证据链**：manifest.json（每文件 sha256 + 整包 bundle 哈希）+ 原始回答原文 + 提示词集快照（含哈希）+ 失败记录 → 客户/第三方「拿到就能复算」。
3. **承认并量化人工采样短板**：AI 回答跨次随机性极高（SparkToro：同一品牌名单重复出现率 <1/100 次）。交付中须标注 n 与时间窗、给比率而非排名、声明方向性信号。本 Skill 的 `trend` 已内置噪声带判定，与「不做显著性推断」的边界一致。

## 4. 不可宣称的部分（避免过度承诺）

- 不宣称「超过 Profound / Peec」——它们在采样规模、引擎覆盖、时效性上客观领先。
- 不宣称「竞品没有 sha256」——只能说「公开文档中未发现」，内部实现无法从外部确认。
- 不引用未登录验证的功能细节为实测结论；所有对标均标注「公开资料口径」。

## 5. 主要来源

- Profound 定价与自助档下架：tryprofound.com/pricing 官方 FAQ（2026-11-16 更新，确认 Starter/Growth 于 2026-09 退役）；goorbit.io/pricing-guides/profound、reoptimize.ai/profound-pricing（2026-12 复查）；API 能力：docs.tryprofound.com/rest-api/introduction
- Peec 定价与模型清单：peec.ai/pricing
- Otterly 定价与导出：otterly.ai/pricing、help.otterly.ai/pricing-of-otterlyai、otterly.ai/blog/new-pricing-choose-your-ai-search-engines（2026-11-10 credit 计费改版）；targetlytics.com/en/compare/otterly-pricing（2026-11-28 复查）
- Scrunch 定价与采样频次：scrunch.com/pricing
- Semrush AI Visibility：semrush.com/kb/1493
- Ahrefs Brand Radar：ahrefs.com/brand-radar
- Elmo aeo Skill：elmohq.com（MIT，2026-10-09 发布）
- 行业评测：AnswerOptimizer（2026-11）、SparkToro 随机性研究


## 6. 复查记录（2026-12-21，公开信息）

> 方法：仅用公开搜索核对厂商官网/帮助页与第三方评测，**未登录任何平台、未使用任何账号或 API Key、不读取后台数据**。口径为公开资料，非实测。

| 项 | 2026-12-18 初版 | 2026-12-21 复查 | 影响 |
|---|---|---|---|
| Profound 品牌侧档位 | Starter $99 / Growth $399 自助档 | 官方 FAQ（2026-11-16 更新）确认 Starter/Growth 于 2026-09 退役；品牌侧仅 7 天试用 + 定制企业价；Vendr 中位合同约 $34.5k/年（$2.3k–5.1k/月）；Agency 侧仍有 $99 基础 + $399/客户工作区 | 初版「Profound 旧价 $99」标注为历史，不再作为在售参考 |
| Otterly 计费 | 4 引擎，$29/$189/$489 | 2026-11-10 改 credit 计费，价未变；引擎扩至 7（ChatGPT、Google AI Overviews、Perplexity、Copilot、Gemini、AI Mode、Claude 等），prompt 数按所选引擎数浮动；Qwen/DeepSeek/Grok 列为后续 | 能力矩阵「基础 4 + 加购」更新为「7 引擎可选」 |
| Profound 规模 | — | 2026 年 C 轮估值约 $10 亿（appscribed 口径）；约 15 亿真实 AI 对话的 Prompt Volumes 数据集 | 进一步印证「不比覆盖面/频次」的定位 |
| 可验证性空白列 | 8 家均未公开 sha256 哈希链 + 离线复算 | 复查未见变化：头部持续加码自动采集/Agent/dashboard/credit，公开资料仍无同类可验证性承诺 | 核心定位仍成立；口径保持「公开文档中未发现」，不宣称「竞品没有」 |

**红线复核**：本次复查未登录、未索取凭据、未读取后台；不宣称「超过 Profound/Peec」（它们在规模/引擎/时效上客观领先）；不宣称「竞品没有 sha256」，只说「公开文档中未发现」。价格与档位变动频繁，引用前须以官网实时页为准。
