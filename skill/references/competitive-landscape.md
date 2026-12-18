# GEO / AI 可见度审计工具能力对标（公开资料口径）

> 数据截至 2026-12-18。全部来自厂商官网、官方帮助页与公开评测，**未登录任何平台实操验证**。
> 价格与功能改价频繁，采购或引用前须以官网实时页为准。本文件是定位参考，不是实测报告。

## 1. 核心结论

| 结论 | 说明 |
|---|---|
| 商用工具默认形态是「云端定时自动采集」 | 绑定提示词集 → 每日在 AI 平台跑 → 仪表盘。在引擎数/提示词数/频次上，人工采样 Skill 无法竞争，也不应竞争 |
| **「可验证性」是全行业公开空白列** | 8 家主流工具均未公开承诺 sha256 固化、哈希链、失败留痕、第三方离线复算。最接近的是 Otterly 全档位导出原始回答 CSV/JSON、Peec 的 Chats 导出、Profound 企业版 API 逐次执行行——但都只是「能看到原文」，不是「可验证没被改过」 |
| 最接近的对标对象是 Elmo 的 `aeo` Skill | stdlib-only 脚本 + 每条结论附一手来源 + 手工采样协议作为回退（MIT 开源）；但它**没有 sha256 证据链、没有离线复算**，且自述手工采样只能得到 rough first baseline |
| 行业评测（AnswerOptimizer, 2026-11） | 「截至 2026 年 11 月，未发现对任何 GEO 工具数据的独立验证」 |
| 价格带 | 自助档 $29（Otterly Lite）/ $95（Peec Starter）/ $99（Semrush、Profound 旧价）/ $250（Scrunch Core）/ $295（AthenaHQ）起，企业合同 $2,000–5,000+/月；本 Skill 直接可比成本 $0 + 人力 |

## 2. 同维度能力矩阵

| 维度 | 本 Skill | Profound | Peec | Otterly | Scrunch | AthenaHQ | Semrush | Ahrefs BR | Elmo aeo Skill |
|---|---|---|---|---|---|---|---|---|---|
| 自动采集 AI 回答 | 否（人工落盘） | 是 | 是 | 是 | 是 | 是 | 是 | 是 | 是 |
| 多引擎覆盖 | 取决于人，可含国产 AI | 企业版最多 10 | 自助 3，企业 26 | 基础 4 + 加购 | Core 4 / 企业 9 | Starter 11 | 4–6 | 6 表面 | 10+，可自托管 |
| 原始回答可见 | 是（人工落盘原件） | 是（企业 API） | 是（Chats/CSV） | 是（全档 CSV/JSON） | 是（Responses API） | 弱 | 弱（SERP 快照） | 是（CSV） | 是 |
| **sha256 / 防篡改 / 离线复算** | **是（核心特性）** | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 |
| 失败/缺失留痕并排除分母 | 是 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 未公开 | 需查源码 |
| 方法论公开可复算 | 是（Skill 即文档） | 部分 | 计点口径 | 计点口径 | 计费口径 | 信用点口径 | 配额 | 索引方法论详 | 开源 + 证据文件 |
| 站点技术体检 | 55 项（含 27 项联网抓取） | Agent Analytics | 弱 | GEO Audit（Crawlability/Content） | 站点优化 | 弱 | AI Search Checks | Bot Analytics | 17 爬虫 robots 审计 |
| 交付形态 | 文件包，可离线、无账号 | SaaS | SaaS | SaaS | SaaS | SaaS | SaaS 模块 | SaaS 模块 | 开源 + Skill |
| 成本 | $0 + 人力 | 企业定制，$2k–5k+/月 | $95/$245/$495 | $29/$189/$489 | $250 | $295/$499/$2k+ | $99/域名 | $50 + $199/平台 | 自托管免费 |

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

- Profound 定价与自助档下架：brandgeo.app/zh/guides/profound-review（2026-12-15 复查）；API 能力：docs.tryprofound.com/rest-api/introduction
- Peec 定价与模型清单：peec.ai/pricing
- Otterly 定价与导出：otterly.ai/pricing、otterly.ai 帮助中心
- Scrunch 定价与采样频次：scrunch.com/pricing
- Semrush AI Visibility：semrush.com/kb/1493
- Ahrefs Brand Radar：ahrefs.com/brand-radar
- Elmo aeo Skill：elmohq.com（MIT，2026-10-09 发布）
- 行业评测：AnswerOptimizer（2026-11）、SparkToro 随机性研究
