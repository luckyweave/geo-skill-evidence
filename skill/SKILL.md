---
name: geo-brand-visibility-audit
description: 品牌 AI 可见度（GEO）审计与优化：当用户想知道品牌在豆包、DeepSeek、通义千问、腾讯元宝、Kimi 或 ChatGPT、Perplexity 等 AI 回答里有没有被提及、被引用、排在竞品什么位置，或需要产出 GEO 审计报告、证据链复核、前后复测对比、优化行动清单、客户交付包、GEO 接单报价与话术时使用；仅在公开界面按固定问题集人工采样，不编写或交付任何自动抓取脚本、爬虫、API 定时采集程序，不接收账号密码/API Key、不代登录后台、不读取后台或财务数据，不用于纯 SEO 关键词或外链操作，不承诺或保证任何排名、收录与推荐结果。
description_zh: 品牌 AI 可见度（GEO）审计与优化技能：按固定问题集在公开界面人工采样 AI 回答，产出带置信区间的可见度报告、sha256 证据链与独立复核、优化行动清单、交付确认包与 GEO 接单交付材料；评分口径与证据链均可复算；不编写自动抓取脚本、爬虫或 API 定时采集程序，不接收凭据、不代登录后台。
description_en: GEO brand AI-visibility audit and optimization skill: samples AI answers manually through public interfaces on a fixed question set, computes mention, citation, share-of-voice and stability metrics with confidence intervals, seals an independently verifiable sha256 evidence chain, and produces an evidence-backed audit report, prioritized action plan, delivery pack and client-facing toolkit. Not for pure SEO link building; never writes or delivers scraping scripts, crawlers or scheduled API collectors; never accepts credentials or logs into accounts; never promises rankings, inclusion or recommendations.
version: 2.0.1
agent_created: true
author: Luckyweave
---

# GEO 品牌 AI 可见度审计与优化

把「品牌在 AI 回答里有没有被看见」做成可复核、可复算、可复测的审计交付物：固定问题集 → 公开界面人工采样 → 校验 → 确定性评分 → 证据链封存与独立复核 → 报告 → 17 项质检 → 交付包。证据链只证明交付文件与封存时一致、计算可复算，不证明 AI 回答内容真实。

## 何时使用

**触发**：问「品牌在豆包/DeepSeek/通义千问/元宝/Kimi/ChatGPT/Perplexity 里有没有被提到」「AI 推荐竞品不推荐我们」「怎么做 GEO」「AI 可见度/AEO 审计」；或要 GEO 报告、证据链复核、竞品声量对比、优化清单、复测对比、客户交付包、接单报价与话术。

**不触发 / 改问口径**：
- 保证推荐/排名第一/霸屏/买榜刷量 → 不做效果承诺与刷量，改为「只报可复算基线与优化方向」。
- 自动抓取平台、调 API 批量抓回答 → 只做公开界面人工采样后的分析，改为「产出问题集与采样表，人工采样后导入」。
- 纯 SEO 关键词/外链/建站/文案代写 → 转介 SEO/写作技能；强监管行业疗效/收益/合规结论 → 只做可见度与信源盘点。
- 索取后台账号、API Key、未公开财务数据 → 不读取、不索取，只用公开界面回答与客户确认的事实。

## 核心原则（必须遵守）

1. **真实采样，不编造**：回答只来自操作者公开界面实际提问的原文；不自动抓取、不调 API、不绕过登录反爬。缺数据报「样本不足」，绝不虚构回答/引用/分数。
2. **率与区间，而非排名**：只报告提及率、首提率、引用率、SoV 等比率与 95% 置信区间、样本量 n；指数是内部诊断，不是平台排名，不预测流量营收。
3. **数字只来自脚本，模型只解释不改判定**：报告每个数值来自 metrics.json；顾问解读写入 advisor_notes.md，只引用可复算数字并绑定本期 action_code，`check` 校验承诺用语与数字出处。
4. **证据链可复核**：analyze 封存回答与附件为 evidence_chain.json，verify 独立重算写 verify_result.json。链只证明文件与封存一致，不证明回答真实。
5. **诚实边界**：不承诺任何排名/收录/推荐/引用；不做刷量买榜伪造口碑；演示数据须标注「演示合成数据（非真实采样）」。
6. **不碰密钥与隐私**：不索取账号/API Key/财务数据；交付前对截图个人信息打码。

## 第 0 步：环境检查（每次主流程前）

```bash
python --version
python "<技能目录>/scripts/check_environment.py"
```

`status=ready` 进入主流程；`needs_setup`/`unavailable` 只展示缺失项（安装指引见 [setup-guide.md](references/setup-guide.md)），**不生成任何报告或指标**，不得用模型记忆或手算冒充脚本结果。Windows 找不到 `python` 改试 `py -3`。

## 主流程

输入目录 `<客户目录>` 建议 `work/<client_id>/<YYYYMMDD>-<round>/`，数据放其中，不写进技能安装目录。仅依赖 Python 3.8+ 标准库，任意 cwd 可运行。每步命令形如 `python "<技能目录>/scripts/geo_audit.py" <子命令>`。

**第 1 步 · 接单澄清**：按 [intake-and-kpi.md](references/intake-and-kpi.md) 收集 7 项最小必要信息，可发 [intake_form.md](templates/intake_form.md)。报价话术见 [pricing-and-sales.md](references/pricing-and-sales.md)，SOP 见 [business-playbook.md](references/business-playbook.md)。

**第 2 步 · 档案与计划**：放入 client_profile.json（照 [模板](templates/client_profile.template.json)，替换全部【】）→ 生成问题集/计划/采样表：

```bash
python "<技能目录>/scripts/geo_audit.py" plan --dir "<客户目录>" [--questions "<问题集.json>"]
```

产出 questions.csv、plan.json、sampling_worksheet.html、sampling_workbench.html。样本量：L1≈48、L2≈150、L3≈200/月。先跑 `preview --dir "<客户目录>"` 输出归一化确认摘要（品牌/竞品/平台/问题数/样本量/已填缺失）给用户确认，确认后再采样（`--yes` 仅作标记，不代替人工核对）。

**第 3 步 · 采样（人工）**：平台公开界面**新建独立会话**逐题提问，同题同平台 2–4 轮。手工 CSV（照 [模板](templates/answers.template.csv)）或用采样工作台（浏览器打开 sampling_workbench.html 逐条粘贴、确认来源与时间、草稿续做；用法见 [workbench-guide.md](references/workbench-guide.md)）。工作台不评分、不联网。十列契约：answer_id、query_id、engine、round、sampled_at、answer_text、cited_urls（`|` 分隔）、source_capture、screenshot_note、operator_note。原文不摘要改写；`sampled_at` 带时区；`captured` 须有可解析 URL、`none`/`missing` 须清空 URL。截图放 `artifacts/`，`screenshot_note` 写文件名即绑定。

**第 4 步 · 校验**：用工作台先把状态 JSON 转十列 CSV，再校验：

```bash
python "<技能目录>/scripts/geo_audit.py" export-workbench --state "<状态.json>" --out "<客户目录>/answers.csv" --dir "<客户目录>"
python "<技能目录>/scripts/geo_audit.py" validate --dir "<客户目录>"
```

必须 `ok=true`（0 error）；覆盖率 <90% 为 warning、<60% 或零样本报错，补齐后重跑。

**第 5–6 步（可选）· 站点体检与口碑基调**：`python "<技能目录>/scripts/site_audit.py" <URL> --max-pages 6 --out "<客户目录>/site_audit.json"`。仅它联网抓公开官网（12 核心 + 16 扩展 + 27 联网抓取，共 55 项；逐跳防 SSRF，不抓 AI 平台），口径见 [site-readiness-checks.md](references/site-readiness-checks.md)，就绪度不计入指数。口碑基调：先 analyze 生成 evidence_answers.csv，再照 [模板](templates/tone_labels.template.csv) 写 tone_labels.csv，只标注被提及回答，不计入指数。

**第 7 步 · 分析评分与封存**：`python "<技能目录>/scripts/geo_audit.py" analyze --dir "<客户目录>"`。产出 metrics.json、evidence_answers.csv、question_matrix.csv、action_plan.csv、evidence_chain.json。口径唯一数据源 `data/rubric.json`；动作库见 [optimization-playbook.md](references/optimization-playbook.md)。analyze 强制重跑 validate 并清除旧 verify_result.json。

**第 8 步 · 独立复核**：`python "<技能目录>/scripts/geo_audit.py" verify --dir "<客户目录>"`。退出 0 且 `ok=true` 才继续；退出 2 停止交付，按错误码定位（hash-mismatch / E-CHAIN-DIGEST 等），恢复原文件或重新 analyze 再 verify，不得手改哈希。

**第 9 步 · 解读、报告与质检**：照 [模板](templates/advisor_notes.template.md) 写 advisor_notes.md（总体判断、三发现、2–4 动作引用 action_code、复测提示；只引用可复算数字，无承诺用语）→ 生成报告 → 17 项门禁：

```bash
python "<技能目录>/scripts/geo_audit.py" report --dir "<客户目录>"
python "<技能目录>/scripts/geo_audit.py" check --dir "<客户目录>"
```

check 全 PASS（退出 0）才可交付。报告三件套：report.html（屏幕）、report.md（文本）、report.print.html（A4 打印版）。再按 [qa-checklist.md](references/qa-checklist.md) 人工复核。一键串行 validate→analyze→verify→report→check：`python "<技能目录>/scripts/geo_audit.py" run --dir "<客户目录>"`。

**第 10 步 · 交付包与复测**：`python "<技能目录>/scripts/geo_audit.py" pack --dir "<客户目录>" --output "<客户目录>/交付"`。前置 verify ok + check 全过。复测沿用同 questions.csv/plan.json 在新目录运行 run，用 `trend` 对比两期（硬校验同题集/平台/轮次/口径，按噪声带判方向）。案例授权见 [business-playbook.md](references/business-playbook.md) §7。

## 按场景读（路由表）

| 想做什么 | 读这份 | 跑这条 |
|---|---|---|
| 完整跑一单 / 命令、错误码、退出码 | [cli-and-checks.md](references/cli-and-checks.md) | `run`、`qa` |
| 工作台用法 / 来源三态 / 草稿续做 | [workbench-guide.md](references/workbench-guide.md) | `export-workbench` |
| 指标定义、权重、置信区间、证据链规范 | [methodology.md](references/methodology.md) | `analyze` |
| 失分怎么改 / 动作库 / 30-60-90 天 | [optimization-playbook.md](references/optimization-playbook.md) | `content` |
| 定价、套餐、话术、冷启动 | [pricing-and-sales.md](references/pricing-and-sales.md) | — |
| 定位、ICP、交付 SOP、案例授权 | [business-playbook.md](references/business-playbook.md) | — |
| 客户信息 7 项、KPI、隐私授权 | [intake-and-kpi.md](references/intake-and-kpi.md) | `plan` |
| 站点体检口径与优先级 | [site-readiness-checks.md](references/site-readiness-checks.md) | `site_audit.py`、`--advise` |
| 竞品工具能力对标 | [competitive-landscape.md](references/competitive-landscape.md) | `compare` |
| 验收门禁与人工复核 | [qa-checklist.md](references/qa-checklist.md) | `check` |
| 安装、环境四态、兼容边界 | [setup-guide.md](references/setup-guide.md) | `check_environment.py` |
| 触发测试用例与执行纪律 | [trigger-cases.md](tests/trigger-cases.md) | — |
| 英文报告 / 问题反馈 / 一致性 | [cli-and-checks.md](references/cli-and-checks.md) | `report --lang en`、`report-issue`、`consistency_check.py` |
| 版本变更历史 | [CHANGELOG.md](CHANGELOG.md) | `version` |

## 边界与参考

- **口径**：`data/rubric.json` 是权重/阈值/噪声带唯一数据源；口径变更后旧 metrics 被 check 判 `RUBRIC_FRESH` 失败，需重跑 analyze→verify→report→check。
- **证据链**：逐条十字段规范哈希 + artifacts 逐文件哈希 + `chain_digest`（可脱离脚本复算）；只证明交付文件与封存一致，不证明回答或附件真实、不联网核验 URL。模型只写顾问解读，不改脚本判定字段。
- **常见坑**：网页抓取≠AI 回答；别名按子串匹配可能漏/误召回；来源未展示填 none、没记录填 missing、不要猜 URL；n<90 或覆盖率<80% 为探索版、n<30 或<60% 不出指数；analyze 后不要手改 answers.csv/artifacts；对外不说「第三方审计/保证/可采证」。
- **联网边界**：geo_audit.py（唯一 CLI 入口）及 geo_core.py / geo_report.py / evidence_chain.py / deliver_pack.py / check_environment.py 全程离线；只有 site_audit.py 访问目标官网。
- 命令速查与快速开始见 [README.md](README.md)；回归资产见 `tests/fixtures.json`（73 条）、`tests/workbench_core.test.mjs`（15 条）、`assets/workbench_core.js`、`skill-dependencies.json`。
