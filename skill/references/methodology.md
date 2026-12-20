# 审计方法与评分标准（Methodology）

本文件是可见度指标与评分的唯一口径。脚本实现与本文不一致时以代码输出为准并应修订本文；任何对外报告都必须附带置信度与免责声明。

## 1. 两层审计结构

- **回答层实测（核心）**：操作者在目标 AI 平台的公开界面，用固定问题集逐题提问，记录原始回答、平台、轮次、时间与引用 URL。由 `../scripts/geo_audit.py` 确定性计算提及率、首提率、位次、SoV、自有引用、问题覆盖、稳定性与置信区间。这是抽样估计，不是平台排名。
- **站点就绪度（可选诊断）**：由 `../scripts/site_audit.py` 对公开官网做确定性体检，解释「为什么可能不被检索到」。就绪度 ≠ 被 AI 提及或引用，不计入可见度指数。

## 2. 数据来源与采集口径

- 回答只能来自真实采样：操作者在豆包、DeepSeek、通义千问、腾讯元宝、Kimi（或 ChatGPT、Perplexity 等）公开界面提问并复制原文。本技能不自动抓取平台、不调用平台 API、不绕过登录或反爬。
- 每条记录对应 answers.csv 一行：answer_id、query_id、engine、round、sampled_at、answer_text、cited_urls、source_capture。
- source_capture 取值与约束：captured（已核对平台展示的引用来源，`cited_urls` 至少含一个可解析 URL）、none（确认平台未展示引用来源，`cited_urls` 必须为空）、missing（未记录或来源未核实，`cited_urls` 必须为空）。`validate` 强制校验该一致性：captured 的 URL 必须可解析，none/missing 不得携带 URL；`analyze` 只对 captured 记录解析引用 URL，none/missing 的 URL 一律不计入引用指标。
- 引用数据覆盖率以 source_capture 为 captured 或 none 的回答为分母（即实际观察过来源的样本），披露该覆盖率；低于 60% 时 D3 不可用。sampled_at 必须带时区偏移（如 `+08:00` 或 `Z`），无时区时间不予受理，避免跨记录排序时混入 naive/aware 时间导致分析失败。
- **平台端差异（v1.2.0）**：同一平台在 App/网页、登录/未登录、不同会话状态下回答可能不同。报告「平台端差异」章节按 `engine` 字段如实记录本次采样并给出端差异提醒，属于采样口径说明，不是效果结论；不推断具体端行为，不跨端外推。逐平台比率仍按 `per_engine` 计算，分母为该平台有效样本。
- **逐问题竞品对位（v1.2.0）**：同一 `query_id` 下品牌与各竞品的提及率并列展示，竞品提及次数来自 `evidence_answers.csv` 的 `competitors_mentioned` 列（按 `|` 分隔）；仅做并列呈现与失分/薄弱标识，不做统计显著性推断，不把并列差异写成「优于/劣于竞品」的结论。若某问题缺逐条回答证据，逐竞品列显示 `—`。
- 建议每个「问题 × 平台」至少采样 2–3 轮；轮次不足时 D7 不可用。可选 tone_labels.csv 由分析者依据提及上下文标注口碑基调（positive / neutral / mixed / negative），不计入指数。

## 3. 七个维度与计算公式

| 维度 | 权重 | 计算口径（0–100） |
|---|---:|---|
| D1 品牌提及率 | 25 | 提到品牌（含已登记别名）的回答数 ÷ 有效回答数 × 100 |
| D2 首提与位次 | 15 | 100 × [0.5 × 首提率 + 0.5 × 位次得分]；首提率 = 品牌在追踪品牌中最早出现的回答数 ÷ 有效回答数；位次得分 = (N − 被提及时平均位次) ÷ (N − 1) × 100，N = 1 + 竞品数，位次按品牌首次出现位置排序，1 为最早 |
| D3 自有信源引用 | 15 | 100 × (0.6 × 自有引用率 + 0.4 × 自有 URL 占比)；自有引用率 = 含品牌自有域名 URL 的回答数 ÷ 有引用数据的回答数；自有 URL 占比 = 自有域名 URL 数 ÷ 全部引用 URL 数（每条回答内按 URL 去重） |
| D4 竞品声量份额 SoV | 15 | 品牌被提及回答数 ÷ 全部追踪品牌被提及回答数之和 × 100 |
| D5 高意图问题覆盖 | 15 | Σ(有提及问题的 intent_weight) ÷ Σ(全部问题 intent_weight) × 100；意向权重由问题模板给定（0.6–1.2） |
| D6 跨引擎覆盖 | 10 | 至少出现 1 次品牌提及的平台数 ÷ 有数据的平台数 × 100 |
| D7 轮次稳定性 | 5 | (1 − 不稳定单元格数 ÷ 多轮单元格数) × 100；单元格 = 同一问题 × 同一平台且样本 ≥2，不稳定指既有提及又有未提及 |

- 别名匹配为规则法：中文别名按子串匹配，英文/数字别名按词边界匹配；可能漏掉未登记昵称或误召回同名词，需用证据表人工复核。
- 引用域名按确定性字典归类：own（自有）、competitor（竞品自有）、ugc（社区/UGC）、review（评测/目录）、media（行业媒体）、reference（百科/参考）、other（其他）。
- 不可用维度不补零：按可用维度权重之和归一化，并在报告标注「权重已归一化」。

## 4. 指数、等级与样本门槛

- 可见度指数 = Σ(可用维度权重 × 维度得分) ÷ Σ(可用维度权重)，保留 1 位小数。等级：A ≥ 85；B 70–84；C 55–69；D 40–54；E < 40。
- 上述权重、等级带、置信度阈值、噪声带参数与覆盖率门槛的机器可读唯一数据源是 `../data/rubric.json`，具体版本号与快照日期以该文件为准。脚本启动时加载并校验（D1–D7 齐全、权重合计 100、等级带降序含 0 档），把 `rubric_version`、`rubric_sha256`、快照日期写入 metrics.meta 与报告首尾；口径文件变化后旧 metrics 会被 `check` 判 `RUBRIC_FRESH` 失败，需重新 analyze → verify → report → check。
- 样本覆盖档位（机读字段 `confidence` / `confidence_label`）由有效样本 n 与计划覆盖率共同决定：n < 30 或覆盖率 < 60% → 样本不足，不出指数；n < 90 或覆盖率 < 80% → 低（探索版，不建议单独对外引用）；n < 150 → 中；n ≥ 150 且覆盖率 ≥ 80% → 中高。**该档位反映采样覆盖充分性，不是统计置信水平**；对外展示一律称「样本覆盖档位」，不得说成「统计置信度 95%」或「中高置信度」。
- 单平台样本少于 6 条时，该平台结论标注「低样本」；任一问题零样本或任一平台零样本时 validate 报错，需补齐或调整计划后重跑。
- 该指数是内部诊断工具：固定公开权重、跨期自比才有意义；它不是平台排名，未经外部效度验证，不预测流量或营收。

## 5. 波动、置信区间与复测判定

- 比率附 95% Wilson 区间，但它是**独立伯努利试验假设下的近似**：本样本为便利抽样，含同题多轮与同平台重复采样，结果可能相关，实际区间可能偏窄，应作为波动量级参考而非严格统计结论；样本量提高不等于能外推到全部用户、全部时段或平台后台。同一问题集下，提及率的最小可辨识变化（粗略近似）为 1.96 × √(2 × max(p(1−p), 0.01) ÷ n) × 100 个百分点（n=150、p≈0.36 时约 11pp）。
- 复测必须使用同一问题集、同一平台集合与相同轮次，并尽量在相近时段采样；比较前检查两期置信区间与噪声带。
- 判定规则（顾问人工口径）：变化方向与动作预期一致、幅度超过该指标自身噪声带，且连续两次复测同向，才记为「有效」；仅一次超噪声带记「待观察」；与噪声带重叠记「不可判」。若同期模型版本更新或平台改版，只能表述为相关，不可归因为单一动作。
- `trend` 命令为两期机读对比：硬校验问题集/平台/轮次/口径版本一致；有样本量的比率按各自两期 n 与 p 计算噪声带（MDD = z×√(p₀(1−p₀)/n₀ + p₁(1−p₁)/n₁)×100），超过自身噪声带才标「上升/下降」；SoV、指数、维度分等无样本量指标只陈述数值变化（`scalar_change`），不自动判显著。单期 `trend` 不实现也无法证明「连续两次同向」，该结论必须三期数据由顾问人工确认，工具输出 `geo-trend/2` 不含此承诺。
- 回答非确定性是常态：D7 一致率低时，优先增加轮次与样本量，不要用单条回答下结论。

## 6. 已知局限与边界

- 抽样偏差：手工采样存在时段、账号状态、上下文与操作者差异；禁止在同一个会话里连续追问造成污染，建议每次新建会话。
- 别名召回：未登记的简称、错别字、合并实体可能漏检；采样后先看证据表 mention_context 再解释结果。
- 引用捕获：部分平台默认不展示来源或只展示折叠来源，须在采样时如实填 none / missing，不得补造。
- 口碑基调由模型标注，存在主观误差，不进入指数；「是否被推荐」在 v1 不由脚本判定，需人工阅读原文。
- 行业强监管场景（医疗、金融、法律等）只做可见度与信源盘点，不输出效果承诺或合规意见。

## 7. 可复现与证据链

- 同一输入（client_profile、questions、plan、answers、可选 site_audit/tone_labels、artifacts/）重复执行，metrics.json、evidence_answers.csv、action_plan.csv、evidence_chain.json、verify_result.json、report.md、report.html 逐字节一致；报告不写入运行时刻，脚本不读取系统时钟。
- 报告中的每个数字只来自 metrics.json；证据表 evidence_answers.csv 保留每条回答的引擎、轮次、时间、提及上下文、引用域名与基调，question_matrix.csv 保留问题级聚合；顾问解读只解释不改判定，受 `check` 的数字出处与行动编号绑定校验。
- 交付前必须通过 `../scripts/geo_audit.py verify --dir "<客户目录>"` 与 `check --dir "<客户目录>"`；检查项见 qa-checklist.md。

### 7.1 证据链（evidence_chain.json）

由 `../scripts/evidence_chain.py` 实现，analyze 阶段写出，verify 阶段只读重算。

- **封存范围**：answers.csv 每行一个 entry，`answer_sha256` = 对 `{answer_id, query_id, engine, round, sampled_at, answer_text, cited_urls, source_capture, screenshot_note, operator_note}` 的规范 JSON（UTF-8、键升序、无空格、无尾换行；文本换行统一为 LF、去 BOM）取 SHA-256。`artifacts/` 下每个文件单独登记 `{ref, sha256, bytes}`。
- **逐条绑定**：`screenshot_note` 如果恰好等于 artifacts/ 下某个文件名（或相对路径），该条 entry 记 `artifact_ref` 与 `artifact_sha256`；同名多文件或未填则不绑定，仅进全局 artifacts 列表。
- **chain_digest**：对 `{chain_version, meta: {client_id, brand, is_demo, rubric_sha256, valid_runs}, entries: 排序后的投影字段（answer_id, query_id, engine, round, sampled_at, source_capture, answer_sha256, artifact_ref, artifact_sha256）, artifacts: 排序后的 {ref, sha256, bytes}}` 的规范 JSON 取 SHA-256；规则自描述在文件的 `digest_rule`，可脱离本脚本独立复算。
- **verify 语义**：结构校验（字段类型、ID 唯一、摘要格式）→ 重算 chain_digest → 按 answer_id 逐条重算回答哈希并与当前 answers.csv 比对 → 比对 artifacts 文件存在性与哈希 → 列出封存后新增的 answers 行（unbound_rows）与新增附件（unsealed），任一异常 `ok=false` 并写 `reason_code`（E-CHAIN-STRUCTURE / E-CHAIN-DIGEST / E-CHAIN-MISMATCH）。verify 不改证据链与材料文件，只写 verify_result.json。
- **边界**：证据链证明「交付时的回答记录与附件同封存时逐字节一致」，用于发现事后改动与支撑第三方复算；它不证明平台回答内容真实、不证明附件内容真实、不核验 URL 页面，也不代表平台会引用或推荐品牌。它是审计文件的防篡改封条，不是平台侧存证；由于链与摘要都在同一交付包内，拥有全部文件者可改后重新封存，故对外措辞用「复核记录与计算过程」，不用「第三方审计」「可采证」「审计真相」。
- **正式交付规范（L2/复测）**：每条回答的 `screenshot_note` 应指向 artifacts/ 下对应截图/导出物，形成逐条绑定（文件名或相对路径完全一致）；关键摘要（`chain_digest`、报告 sha256、采样窗口）在采样完成当日由交付方单独发给客户确认，留存于交付包之外，作为时点佐证；无法提供截图时须在报告注明「无逐条截图，仅文本记录」，不得声称已存证。 demonstrations/演示数据不适用本规范。

### 7.2 交付包（pack）

`../scripts/deliver_pack.py` 只读客户目录并写出交付目录：01-管理层一页摘要.html（内联样式、A4 打印、无脚本无外链）、02-报告副本、03-行动清单、04-证据链、05-交付确认单.md、manifest-sha256.txt 与固定时间戳的 zip。前置条件：verify ok=true 且 check 全部通过；同一输入重复导出逐字节一致。缺输入或门禁未过退出 1（E-PACK-INPUT），读写失败退出 3（E-PACK-IO）。
## 8. 参考来源（GitHub 项目与公开研究，检索于 2026-12-18）


检索时间：2026-12-18。以下项目用于方法论借鉴与交叉验证，不复制其代码；引用数量级仅作生态参考，Star 数会变化。

### 1. GitHub 上的 GEO / AEO Skills 与工具

| 仓库 | 类型 | 借鉴了什么 | 本技能的差异化 |
|---|---|---|---|
| onvoyage-ai/gtm-engineer-skills（约 1.4k stars） | Claude/Codex 技能集，含 audit-website-aeo | 「确定性检查（脚本）+ 站点评估」两层审计结构；16 项站点检查与报告分级；用可复核分数呈现基线 | 它审计站点与内容，不实测 AI 回答；本技能以问题集多平台实采的提及率/引用率/SoV 为主体，站点体检为可选辅助 |
| elmohq/elmo（约 0.9k stars）及内置 aeo skill | 开源 AEO/GEO 监测平台 + 技能 | 核心测量原则：回答非确定性 → 报告 rate 而非 rank；每个数字标注来源与 n；区分 cited 与 recommended；列出证据不支持的做法（llms.txt、Schema、固定字数切块、GEO +40% 承诺、伪造新鲜度、买榜/水军等） | 它以 SaaS/自托管 + API 抓取实现；本技能不依赖任何 API key，用人工公开界面采样 + 标准库离线分析，面向中小品牌与代理商可负担交付 |
| liangdabiao/GEO-Content-Optimizer-Skill（约 250 stars） | 中文 GEO 工具箱：单页体检、全流程陪练、可视化运营平台 geolook | 中文语境下「内容缺口/深度不足/FAQ/对比/信源」的 GEO 诊断框架；把 GEO 做成持续运营与客户交付包（诊断+优化+执行+验收） | 它在完整部署下需 API Key 与第三方库；本技能聚焦「可复算的审计交付」定位，强调证据链、区间估计、复测定量判定，且全离线、零依赖 |
| OranAi-Ltd/orangeo-ai-visibility-skill（约 145 stars） | 开源 AI 可见度就绪度 skill | robots.txt 的 AI 爬虫清单与 llms.txt/JSON-LD/第三方信号检查；明确区分「就绪度（readiness）」与「实测可见度（measured）」；15 条买家提示词思路 | 本技能把就绪度作为辅助章节，核心仍是实际回答采样；并补充引用域名分类、SoV、置信区间与噪声带 |
| Cognitic-Labs/geoskills（约 39 stars） | 6 个诊断/修复/监测技能 | 诊断—修复—监测的闭环；llms.txt、JSON-LD、结构化数据修复清单 | 本技能把闭环收敛为可交付的报告与行动清单，并加入商业定价与交付手册 |
| amplifying-ai/awesome-generative-engine-optimization、UnderleveledBuilder/awesome-seo-geo-skills | 资源清单 | GEO 研究、工具与中文 GEO 技能生态的索引；帮助确认市场供给与常见话术 | 仅作调研来源 |

### 2. 公开研究与行业资料（方法学依据）

- Aggarwal et al., *GEO: Generative Engine Optimization*, KDD 2024（arXiv:2311.09735）：引用、引述、统计数据可提升在生成式引擎中的可见度；注意其 +40% 类结果来自模拟引擎与受控语料，不能当作对当前模型的承诺（Elmo skill 对此有专门提醒）。
- AirOps《Structuring Content for LLMs》(2025)：对比表、FAQ 块、清晰标题层级与引用的相关性；本技能将其转化为站点就绪度中的结构性信号，而非效果保证。
- Ahrefs（2025）对 1,700 万条 AI 引用研究：AI 引用内容更新更频繁、时效性更强；支撑 freshness_signals 检查。
- SE Ranking（2025）230 万页面研究：长文（2000+ 词）获得更多引用；支撑 answer_structure 的最低篇幅门槛。
- Elmo skill 中汇总的「证据不支持」清单（llms.txt、Schema、内容切块、伪造新鲜度、买榜等）：直接写入 optimization-playbook.md §4 与 site-readiness-checks.md §4，用于销售与交付中的边界管理。

### 3. 与调研的衔接

《热门领域 Skill 机会调研-2026H2》将 GEO 列为 P0（综合 88.5）：需求侧有真实预算，供给侧多为问答式诊断或单平台工具，缺口在「可复算的审计交付 + 证据链 + 从诊断到改什么」。本技能正是对这一缺口的交付化回应，并把「代理商白标 + 订阅复测」作为主要收入结构。

### 4. v1.4.0 增加的确定性诊断口径

- `content` 命令的 52 条内容规则（实体 10 / 结构 12 / 可引用 12 / 合规 8 / 语言 10）只判定文本是否具备可摘取、可核查与合规表达的条件；`na` 表示缺少品牌、品类或域名等参考信息，不参与评分。得分是规则通过率，不是 AI 引用概率，也不预测排名或推荐。
- `site_audit.py` 的 55 项检查分三组：前 12 项为核心 100 分制（决定 A–E 等级），中间 16 项为扩展检查（独立计分，写入 `extended_score`），后 27 项为联网抓取检查 C01–C27（v1.5.0，基于本次真实 HTTP 观察独立计分，写入 `crawl_score` / `crawl_grade`）。三组均不改变核心分数与等级，也不进入 GEO 可见度指数。
- C01–C27 覆盖传输响应（C01–C08）、robots 细节（C09–C13）、sitemap 细节（C14–C18）、内链可达（C19–C20）、内容抽取（C21–C27）；每项 4 分合计 108 归一到 0–100。检查结论是单次抓取的确定性观察，失败项只能作为整改线索，不构成「被 AI 引用」的因果或效果承诺。
- `baseline` 冻结的是交付文件当时的 sha256、证据链 `chain_digest` 与指标快照；`trend` 只在同客户、同品牌、同问题集、同平台、同轮次、同口径下比较，并以各指标自身噪声带判定变化方向，无样本量指标只陈述变化。
- `compare` 的 winner 指同一 `query_id` 下被提及比例最高的实体（品牌或竞品）；并列记 `tie`，无数据记 `none`。顺位与 winner 是采样描述，不等于平台推荐或质量排序。
