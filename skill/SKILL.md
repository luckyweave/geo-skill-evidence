---
name: geo-brand-visibility-audit
description: 品牌 AI 可见度（GEO）审计与优化：当用户想知道品牌在豆包、DeepSeek、通义千问、腾讯元宝、Kimi 或 ChatGPT、Perplexity 等 AI 回答里有没有被提及、被引用、排在竞品什么位置，或需要产出 GEO 审计报告、证据链复核、前后复测对比、优化行动清单、客户交付包、GEO 接单报价与话术时使用；不用于纯 SEO 关键词或外链操作，不自动抓取 AI 平台，不承诺或保证任何排名、收录与推荐结果。
description_zh: 品牌 AI 可见度（GEO）审计与优化技能：按固定问题集人工采样 AI 回答，产出带置信区间的可见度报告、sha256 证据链与独立复核、优化行动清单、交付确认包与 GEO 接单交付材料；评分口径与证据链均可复算。
description_en: GEO brand AI-visibility audit and optimization skill: samples AI answers on a fixed question set, computes mention, citation, share-of-voice and stability metrics with confidence intervals, seals an independently verifiable sha256 evidence chain, and produces an evidence-backed audit report, prioritized action plan, delivery pack and client-facing toolkit. Not for pure SEO link building, not an automated scraper, and never promises rankings, inclusion or recommendations.
version: 1.5.0
agent_created: true
author: Luckyweave
---

# GEO 品牌 AI 可见度审计与优化

把「品牌在 AI 回答里到底有没有被看见」做成可采证、可复算、可复测、可复核的审计交付物：固定问题集 → 各 AI 平台公开界面实采 → 校验 → 确定性评分 → 证据链封存与独立复核 → 报告 → 16 项质检 → 交付包。

## 何时使用

### 应当触发

- 用户问「品牌在豆包 / DeepSeek / 通义千问 / 腾讯元宝 / Kimi / ChatGPT / Perplexity 里有没有被提到」「AI 推荐竞品不推荐我们」「怎么做 GEO」「AI 可见度审计」「AEO 报告」。
- 用户需要 GEO 审计报告、证据链复核、竞品 AI 声量对比、优化行动清单、复测前后对比、客户交付包，或代理商要批量交付客户的提案与报价话术。

### 不应触发与改问口径

- 要求「保证被 AI 推荐 / 排名第一 / 霸屏 / 买榜刷量」→ 说明本技能不做效果承诺类服务，不承接刷量、买榜或伪造口碑；可改为「只报可复算的可见度基线与优化方向」。
- 要求自动爬取各平台、调用平台 API 批量抓 AI 回答 → 说明本技能只做操作者在公开界面人工采样后的分析；可改为「产出问题集与采样工作表，由人工采样后导入」。
- 纯 SEO 关键词 / 外链 / 建站 / 文案代写 → 交给对应 SEO 或写作技能；可改为附带做一次 AI 可见度基线审计。
- 要求对医疗、金融、法律等强监管行业出效果或合规结论 → 只做可见度与信源盘点，不出疗效、收益或合规判断。
- 要求读取客户后台账号、API Key 或未公开财务数据 → 不读取、不索取；只使用公开界面回答与客户确认的事实。

## 核心原则（必须遵守）

1. **真实采样，不编造**：回答只能来自操作者在 AI 平台公开界面的实际提问与原文记录；本技能不自动抓取平台、不调平台 API、不绕过登录或反爬。缺少数据时报告「样本不足」，绝不虚构回答、引用或分数。
2. **率与区间，而非排名**：AI 回答具有非确定性。对外只报告提及率、首提率、引用率、SoV 等比率与 95% 置信区间、样本量 n；指数是内部诊断工具，不是平台排名，不预测流量或营收。
3. **数字只来自脚本，模型只解释不改判定**：报告中每个数值来自 metrics.json；顾问解读写入 advisor_notes.md，只能引用 metrics.json 中可复算的数字并绑定本期 action_code，`check` 会校验承诺用语、数字出处与行动编号。
4. **证据链可复核**：analyze 把每条回答与 artifacts/ 附件封存为 evidence_chain.json，verify 独立重算并写 verify_result.json；任何改动都会被指出条目。证据链只证明文件与封存时一致，不证明平台回答内容真实。
5. **诚实边界**：不承诺、不保证任何 AI 平台的排名、收录、推荐或引用；不做刷量、买榜、伪造口碑；强监管行业只做可见度与信源盘点。演示数据必须保留「演示合成数据（非真实采样）」标注。
6. **不碰密钥与隐私**：不索取客户后台账号、API Key 或未公开财务数据；交付前对截图中的个人信息打码。

## 第 0 步：环境检查（每次开始主流程前）

```bash
python --version
python "<技能目录>/scripts/check_environment.py"
```

输出 JSON：`status=ready` 直接进入主流程；`needs_setup` / `unavailable` 时只向用户展示缺失项（Python 3.8+ 官方安装指引见 [setup-guide.md](references/setup-guide.md)），**不生成任何报告或指标**，不得用模型记忆或手算数字冒充脚本结果。Windows 找不到 `python` 时改试 `py -3`。

## 输入与取值来源（反编造硬规则）

`<客户目录>` 为本次审计工作目录（建议 `work/<client_id>/<YYYYMMDD>-<round>/`），数据文件放其中，不要把输入输出写进技能安装目录。脚本仅依赖 Python 3.8+ 标准库，任意 cwd 均可运行。

- **客户最小必要信息**（7 项必需）：品牌名与别名、自有域名、品类与产品、目标客户与市场语言、3–5 个竞品（可带别名与域名）、优先 AI 平台、业务目标与合规红线。详见 [intake-and-kpi.md](references/intake-and-kpi.md) 与 [intake_form.md](templates/intake_form.md)。
- **取值约束**：品牌事实只来自客户确认；answers.csv 的 answer_text 只来自平台原文复制（不改写、不摘要），`cited_urls` 只写平台展示的来源（未展示填 `source_capture=none`，忘记记录填 `missing`，不得补造 URL）；`sampled_at` 取实际采样时间（ISO 时间）；截图等产物放 `<客户目录>/artifacts/`，并在 `screenshot_note` 写文件名即可自动绑定到该条证据；tone_labels.csv 只标注被提及回答；advisor_notes.md 只引用 metrics 数字与本报告行动编号。
- 模板占位符【】未替换时 `plan` 直接报 `E-PROFILE-PLACEHOLDER`；脚本不读取系统时钟，报告不写运行时刻，复测日期一律取自 answers.csv。

## 工作流程

### 第 1 步：接单与澄清

- 按 [intake-and-kpi.md](references/intake-and-kpi.md) 收集最小必要信息，可把 [intake_form.md](templates/intake_form.md) 发给客户填写。报价、套餐与话术见 [pricing-and-sales.md](references/pricing-and-sales.md)；服务范围与 13 步交付 SOP 见 [business-playbook.md](references/business-playbook.md)。客户坚持要求「保证排名/推荐」时按拒单话术处理。

### 第 2 步：建立客户档案与采样计划

1. 在 `<客户目录>` 放入 client_profile.json（照 [client_profile.template.json](templates/client_profile.template.json) 填写并替换全部【】）。
2. 生成问题集、计划与采样工作表（可选传客户确认过的问题集 JSON）：

```bash
python "<技能目录>/scripts/geo_audit.py" plan --dir "<客户目录>"
python "<技能目录>/scripts/geo_audit.py" plan --dir "<客户目录>" --questions "<问题集.json>"
```

产出 questions.csv、plan.json、sampling_worksheet.html。确认计划样本量：L1 约 48 条、L2 约 150 条、L3 约 200 条/月。

### 第 3 步：采样（人工，不自动抓取）

- 按 sampling_worksheet.html，在目标平台公开界面**新建独立会话**逐题提问；同题同平台多轮（建议 2–4 轮）。
- 将回答原文整段复制到 `<客户目录>/answers.csv`（列见 [answers.template.csv](templates/answers.template.csv)）：answer_id、query_id、engine、round、sampled_at、answer_text、cited_urls（多个用 `|` 分隔）、source_capture、screenshot_note、operator_note。
- 截图/导出文件放入 `<客户目录>/artifacts/`，`screenshot_note` 写文件名（如 A0001-豆包-R1.png）即与该条回答绑定。

### 第 4 步：校验样本

```bash
python "<技能目录>/scripts/geo_audit.py" validate --dir "<客户目录>"
```

读取 validation_report.json；必须 `ok=true`（0 error）。覆盖率 < 90% 为 warning（报告标注未满样本）；< 60%、问题零样本或平台零样本报错（E-COVERAGE / E-Q-NO-DATA / E-ENGINE-NO-DATA），补齐后重跑。

### 第 5–6 步（可选）：站点就绪度体检与口碑基调标注

```bash
python "<技能目录>/scripts/site_audit.py" https://www.example-brand.com --max-pages 6 --out "<客户目录>/site_audit.json"
```

站点体检仅它联网抓公开页面（含 12 项核心 + 16 项扩展 + 27 项联网抓取检查，共 55 项；仅抓用户指定的公开官网，重定向逐跳防 SSRF，不抓 AI 平台），口径与边界见 [site-readiness-checks.md](references/site-readiness-checks.md)；就绪度不是可见度，不计入指数。口碑基调：先完成第 7 步 analyze 生成 evidence_answers.csv，再按 [tone_labels.template.csv](templates/tone_labels.template.csv) 写 `<客户目录>/tone_labels.csv`，仅标注品牌被提及回答，不计入指数。

### 第 7 步：分析、评分与证据链封存

```bash
python "<技能目录>/scripts/geo_audit.py" analyze --dir "<客户目录>"
```

产出 metrics.json、evidence_answers.csv、question_matrix.csv、action_plan.csv、evidence_chain.json。指标定义与评分标准见 [methodology.md](references/methodology.md)（权重与阈值唯一数据源是 `data/rubric.json`，指纹写入 metrics.meta 与报告）；动作库见 [optimization-playbook.md](references/optimization-playbook.md)。analyze 会清除旧的 verify_result.json，必须重新 verify。

v1.2.0 报告增补三节（数据全部来自 metrics.json 与 evidence_answers.csv，不新增加采样字段）：**平台端差异与采样口径**（逐平台提及率/引用率 + 端差异提醒，不推断 App/网页或登录态行为）、**逐问题竞品对位**（同一 query_id 下品牌与各竞品提及率并列，仅标识失分/薄弱，不做显著性推断）、**A4 可打印版** `report.print.html`（含 `@page` 规则，用浏览器打印为 PDF 即可交付，零第三方依赖）。

### 第 8 步：独立复核证据链

```bash
python "<技能目录>/scripts/geo_audit.py" verify --dir "<客户目录>"
```

- 退出 0：verify_result.json 的 `ok=true`，进入下一步。退出 2：停止交付，按输出定位失败条目——`hash-mismatch`（answers.csv 行被改动）、`missing-answer` / `missing-artifact` / `artifact-mismatch`（记录或附件被删改）、`E-CHAIN-DIGEST`（证据链文件被改）、`E-CHAIN-STRUCTURE`。核对后要么恢复原文件重跑 verify，要么重新 analyze 再 verify，不得手改哈希或摘要。
- 复核只读 answers.csv、artifacts/ 与 evidence_chain.json，不联网；未封存的新增附件会记 `unsealed` 并判失败。

### 第 9 步：撰写顾问解读、生成报告与质检

- 按 [advisor_notes.template.md](templates/advisor_notes.template.md) 写 `<客户目录>/advisor_notes.md`：总体判断、三个关键发现、2–4 个优先动作（引用 action_plan.csv 的 action_code，如 `CONTENT_GAP`）、复测提示。只引用 metrics 中可复算的百分比/指数；不得写「保证」「排名第一」等承诺。
- 生成报告并执行 16 项门禁：

```bash
python "<技能目录>/scripts/geo_audit.py" report --dir "<客户目录>"
python "<技能目录>/scripts/geo_audit.py" check --dir "<客户目录>"
```

check 必须全部 PASS（退出 0）才能交付；不通过时按输出修复后重跑（退出 2），不得绕过。报告三件套：`report.html`（屏幕阅读）、`report.md`（纯文本）、`report.print.html`（A4 打印版，浏览器「打印→另存为 PDF」即交付 PDF）。再按 [qa-checklist.md](references/qa-checklist.md) 做人工复核（别名误判、样本门槛、合规用语、隐私打码）。一条命令串行 validate → analyze → verify → report → check：

```bash
python "<技能目录>/scripts/geo_audit.py" run --dir "<客户目录>"
```

### 第 10 步：导出交付包、解读会、复测与沉淀

```bash
python "<技能目录>/scripts/geo_audit.py" pack --dir "<客户目录>" --output "<客户目录>/交付"
```

pack 前置条件：verify ok 且 check 16/16 通过（否则退出 1 `E-PACK-INPUT`）。产出：01-管理层一页摘要.html（A4 可打印）、02-GEO可见度审计报告.html、02b-GEO可见度审计报告-A4打印版.html（v1.2.0，浏览器打印为 PDF）、03-优化行动清单.csv、04-证据链.json、05-交付确认单.md、manifest-sha256.txt、`GEO交付包-<client_id>.zip`；同名文件直接覆盖，请指向本次专用目录。用 [pricing-and-sales.md](references/pricing-and-sales.md) 的「报告解读 5 段式」开会；复测沿用同一 questions.csv / plan.json 在新目录运行 run，对比两期 metrics 时须超过噪声带且连续两次同向才可表述为有效。案例展示与授权按 [business-playbook.md](references/business-playbook.md) §7 执行。

## 退出码与常见错误码

| 退出码 | 含义 | 处置 |
|---|---|---|
| 0 | 成功（verify 表示结构、摘要与逐条哈希全部通过） | 按交付答复要点汇报实际产物 |
| 1 | 输入错误：档案缺失/占位符/字段非法、answers 校验失败、pack 前置未满足 | 按 stderr/stdout 的 `[E-...]` 代码修正输入后重跑 |
| 2 | 门禁或复核失败：verify 哈希不符、check 未全过、自测/回归失败 | 停止交付，按 verify_result.json / qa_result.json 定位并修复 |
| 3 | 运行环境或读写错误：rubric 损坏、IO 失败、未预期异常 | 检查 data/rubric.json、目录写权限与 Python 版本 |

| 错误码前缀 | 场景 |
|---|---|
| E-PROFILE-* | 档案缺失、占位符、品牌/品类/域名/竞品/平台/轮次/问题数非法 |
| E-MISSING-FILE / E-QUESTIONS-HEADER / E-ANSWERS-HEADER | 缺文件或缺列 |
| E-DUP-ID / E-DUP-CELL / E-UNKNOWN-Q / E-UNKNOWN-ENGINE / E-ROUND / E-TIME / E-EMPTY-ANSWER / E-CAPTURE | answers.csv 行级校验失败 |
| E-COVERAGE / E-Q-NO-DATA / E-ENGINE-NO-DATA | 覆盖率 < 60% 或问题/平台零样本 |
| E-CHAIN-MISSING / E-CHAIN-STRUCTURE / E-CHAIN-DIGEST / E-CHAIN-MISMATCH | 证据链缺失、结构非法、摘要被改、逐条哈希/附件/未封存行不一致 |
| E-PACK-INPUT / E-PACK-IO | 交付包前置未满足 / 写出失败 |
| QA 检查项 ID（如 EVIDENCE_CHAIN_VERIFIED、RUBRIC_FRESH、ADVISOR_GROUNDED） | check 的失败项，见 qa_result.json |

## 输出规范（每次完整交付）

```text
<客户目录>/
├── client_profile.json        客户档案（含别名、域名、竞品、平台、计划）
├── questions.csv / plan.json / sampling_worksheet.html
├── answers.csv                原始回答记录（输入）
├── artifacts/                 截图/导出附件（可选，逐文件哈希入链）
├── validation_report.json     样本校验（必须 ok=true）
├── metrics.json               全部指标、评分、口径版本与指纹（唯一数字源）
├── evidence_answers.csv / question_matrix.csv / action_plan.csv
├── evidence_chain.json        逐条回答与附件的 sha256 + chain_digest
├── verify_result.json         独立复核结果（必须 ok=true 才可交付）
├── site_audit.json / tone_labels.csv   可选
├── advisor_notes.md           顾问解读（可选，模型撰写，受门禁校验）
├── report.html / report.md    主交付物（含证据链指纹与评分口径指纹）
├── report.print.html          A4 可打印版（浏览器打印为 PDF，零依赖）
├── qa_result.json             16 项门禁结果（全部 PASS 才可交付）
└── 交付/                      pack 导出的客户交付包（见第 10 步）
```

- 报告命名与目录：真实客户用 `work/<client_id>/<YYYYMMDD>-<round>/`；演示样例与真实客户文件分开存放。
- 演示：`python "<技能目录>/scripts/geo_audit.py" demo --dir "<空目录>"` 生成 150 条合成样本的完整样例包（含证据链、复核、顾问解读、16 项 QA 全过），报告显著标注「演示合成数据（非真实采样）」。
- 一键回归：`python "<技能目录>/scripts/geo_audit.py" qa` 内部串行 selftest + fixtures + demo + 门禁汇总，不 spawn 子进程、不联网。
- 多期趋势：`python "<技能目录>/scripts/geo_audit.py" trend --before "<上期>/metrics.json" --after "<本期>/metrics.json" --dir "<趋势目录>"` 输出 trend.md/trend.json，按两期较大噪声带判定改善/恶化/噪声内，跨客户或跨品牌拒绝。
- 站点改进建议：`python "<技能目录>/scripts/site_audit.py" --advise "<site_audit.json>" "<out.md>"` 离线把站点体检（核心 + 扩展 + 27 项联网抓取）未通过项映射为 P0/P1/P2 行动清单。
- 内容诊断：`python "<技能目录>/scripts/geo_audit.py" content --dir "<客户目录>"`（或 `--text` / `--csv`）按 52 条规则输出 content_report.json/md；只做文本规则体检，不预测平台引用。
- 基线冻结：`python "<技能目录>/scripts/geo_audit.py" baseline --dir "<客户目录>"` 固化指标、证据链摘要与输入文件哈希，供跨期对比。
- 竞品对位：`python "<技能目录>/scripts/geo_audit.py" compare --dir "<客户目录>"` 导出 competitor_matrix.csv（逐问题我方/竞品并列与 winner）。

## 证据链、评分口径与模型边界

- **评分口径**：`data/rubric.json` 是维度权重、等级阈值、置信度与噪声带参数的唯一数据源；`rubric_version`、`rubric_sha256`、快照日期写入 metrics.meta 与报告首尾；口径变更后旧 metrics 会被 check 判 `RUBRIC_FRESH` 失败，需重新 analyze → verify → report → check。
- **证据链**：evidence_chain.json 的每条 entry 哈希覆盖 answer_id、query_id、engine、round、sampled_at、answer_text、cited_urls、source_capture、screenshot_note、operator_note（换行统一为 LF 后规范 JSON）；`artifacts/` 下每个文件单独哈希；`chain_digest` 为 entries/artifacts 投影的规范 JSON 的 SHA-256（规则自描述在 `digest_rule`，可脱离本脚本复算）。verify_result.json 记录结构、摘要、逐条比对与计数。
- **模型边界**：模型只写顾问解读，不改脚本判定字段；check 校验其无承诺用语、百分比/指数可在 metrics 复算、引用的 action_code 必须出现在本期 action_plan.csv。
- **可复核的边界**：证据链证明的是交付文件与封存时一致，不证明平台回答内容真实、附件内容真实或平台会引用品牌；离线无法核验截图内容。

## 常见坑与边界

- **网页抓取 ≠ AI 回答**：传统 SEO 工具与站点体检测不到「AI 回答里有没有你」；站点体检全过也不代表会被 AI 提及。每次提问新建会话，避免上下文污染。
- **别名漏召回 / 误召回**：中文别名按子串匹配，简称、错别字可能漏检，同名词可能误召回；抽查 evidence_answers.csv 的 mention_context，必要时补别名重跑。
- **引用来源缺失**：平台未展示来源填 none，忘记记录填 missing，不要猜 URL；引用覆盖率 < 60% 时 D3 维度自动剔除并归一化权重。
- **低样本别下强结论**：n < 90 或覆盖率 < 80% 为「低（探索版）」；n < 30 或覆盖率 < 60% 不出指数；单平台少于 6 条标「低样本」。
- **证据链常见误区**：analyze 后不要手改 answers.csv 或 artifacts/（包括换行、补空格、改 operator_note）；重新 analyze 会重新封存；重命名证据链文件或改 digest 无法通过 verify；URL 形式的引用只参与文本哈希，脚本不联网核验页面。
- **不要把它说成保证**：只能承诺「可采证、可复算、可复测、可复核」，不能承诺排名、收录、推荐、流量或营收。
- **站点体检的误判**：回答结构、FAQ/对比、时效信号是关键词或日期规则，需人工复核；llms.txt 与 JSON-LD 不是引用捷径。
- **脚本联网边界**：geo_audit.py、evidence_chain.py、deliver_pack.py、check_environment.py 全程离线；只有 site_audit.py 访问目标官网。

## 参考文档索引

| 文档 | 用途 |
|---|---|
| [methodology.md](references/methodology.md) | 指标定义、七维权重与公式、置信度、噪声带、复测判定、证据链规范（§7）、局限与参考来源 |
| [optimization-playbook.md](references/optimization-playbook.md) | gap → 动作库（CONTENT_GAP 等 9 类）、优先级、30/60/90 天节奏、禁止事项 |
| [business-playbook.md](references/business-playbook.md) | 定位、目标客户与 ICP、痛点、服务范围、交付 SOP、交付物清单、案例展示、角色产能 |
| [pricing-and-sales.md](references/pricing-and-sales.md) | 三档定价与加购、月入 1 万成交组合、诚实前提、冷启动/首诊/报价/异议/解读/续费话术 |
| [intake-and-kpi.md](references/intake-and-kpi.md) | 客户最小必要信息 7 项、预期成果指标、交付侧 KPI、隐私授权 |
| [site-readiness-checks.md](references/site-readiness-checks.md) | 12 项核心 + 16 项扩展 + 27 项联网抓取检查口径、修复优先级、llms.txt / Schema 等证据边界 |
| [qa-checklist.md](references/qa-checklist.md) | 技能验收、16 项自动门禁与人工复核、客户验收标准、复测验收 |
| [setup-guide.md](references/setup-guide.md) | Python 3.8+ 官方安装与验证、环境检查四种状态、可选联网能力边界 |
| [trigger-cases.md](tests/trigger-cases.md) | 触发测试：3 正例 + 5 near-miss，测 description 命中与边界守卫；含执行纪律与记录表 |
| [README.md](README.md) | 命令速查、快速开始、交付物与边界 |
| 数据与回归 | `data/rubric.json`（评分口径）· `tests/fixtures.json`（60 条回归用例）· `skill-dependencies.json`（依赖与降级） |

## 脚本自测与回归

```bash
python "<技能目录>/scripts/check_environment.py"
python "<技能目录>/scripts/geo_audit.py" selftest
python "<技能目录>/scripts/geo_audit.py" fixtures
python "<技能目录>/scripts/site_audit.py" --selftest
```

全部命令均为离线执行，退出码 0 表示通过；`fixtures` 在临时目录物化 60 条用例（22 条正向 + 38 条负向），不改动技能目录。`qa` 一键汇总 selftest/fixtures/demo/门禁；`version` 显示技能与评分口径版本。
