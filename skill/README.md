# geo-brand-visibility-audit

把「品牌在 AI 回答里有没有被看见」做成可复核、可复算、可复测的审计交付物（复核记录与计算过程，不是平台存证）。

零第三方依赖，Python 3.8+ 标准库离线可跑（唯一联网脚本 `site_audit.py` 仅访问用户明确指定的公开官网）。

完整使用流程见 [SKILL.md](SKILL.md)；评分口径见 [methodology.md](references/methodology.md)。

## 界面预览（演示合成数据，非真实采样）

以下截图来自 `demo` 命令生成的合成样例，仅展示报告格式与交付流程，不代表任何真实品牌或真实 AI 回答。

| 审计报告（七维雷达 + 指标卡 + 结论） | 离线采样工作台（逐条录入 + 来源三态 + 草稿续做） |
|---|---|
| ![审计报告](assets/screenshots/01-report.png) | ![采样工作台](assets/screenshots/02-workbench.png) |

管理层一页摘要（交付包 `01-管理层一页摘要.html`，A4 可打印）：

![管理层一页摘要](assets/screenshots/03-executive-summary.png)

> 截图为 2026-12-20 由系统 Chrome 无头渲染本地 demo HTML 生成（PNG，非 GIF：GIF 动态录制在当前环境不可用，静态 PNG 已覆盖三处关键界面）。

## 命令

| 命令 | 用途 |
|---|---|
| `plan` | 由客户档案生成问题集、采样工作表（静态）与采样工作台（交互，v1.6.0） |
| `preview` | plan 后输出归一化确认摘要（品牌/竞品/平台/样本量/已填缺失），确认后再采样（v2.0） |
| `report-issue` | 生成脱敏问题反馈模板（含版本/错误码，不含凭据，v2.0） |
| `export-workbench` | 工作台状态 JSON → 标准十列 answers.csv（带校验报告，失败保留原 CSV，v1.6.0） |
| `validate` | 校验 answers.csv / questions.csv 完整性与覆盖率 |
| `analyze` | 确定性评分、证据链封存、行动清单 |
| `verify` | 独立重算逐条 sha256 与 chain_digest |
| `report` | 生成 report.md / report.html / report.print.html（A4）；`--lang en` 额外生成英文摘要 report.en.md |
| `check` | 17 项交付门禁，全部 PASS 才可交付 |
| `pack` | 导出客户交付包（含 manifest 与 zip） |
| `trend` | 多期趋势对比，按噪声带判定有效变化（v1.3.0） |
| `content` | 离线内容 AI 可读性诊断，52 条规则 → content_report.json/md（v1.4.0） |
| `baseline` | 冻结指标+证据链摘要+输入哈希 → baseline.json（v1.4.0） |
| `compare` | 逐问题竞品对位导出 → competitor_matrix.csv（v1.4.0） |
| `qa` | 一键全量回归：selftest + fixtures + demo + 门禁（v1.3.0） |
| `demo` | 150 条合成样本全流程演示 |
| `selftest` / `fixtures` / `version` | 离线自测 / 73 条回归 / 版本 |

工作台前端逻辑测试：`node --test tests/workbench_core.test.mjs`（Node 内置测试，无 npm 依赖）。用法见 [workbench-guide.md](references/workbench-guide.md)。

`site_audit.py` 独立命令：

| 命令 | 用途 |
|---|---|
| `site_audit.py <url>` | 站点 AI 就绪度体检：12 项核心 + 16 项扩展 + 27 项联网抓取 = 55 项（需联网，仅公开官网；v1.5.0） |
| `site_audit.py --advise <site_audit.json> <out.md>` | 离线生成站点改进行动清单，覆盖核心、扩展与联网抓取检查（v1.5.0） |
| `site_audit.py --selftest` | 离线自测（含 27 项抓取检查、GB18030 解码、SSRF 防护） |

## 快速开始

```bash
# 1. 环境检查
python scripts/check_environment.py

# 2. 演示全流程（空目录）
python scripts/geo_audit.py demo --dir ./demo-out

# 3. 一键全量回归
python scripts/geo_audit.py qa

# 4. 真实客户：填写 templates/ 后
python scripts/geo_audit.py run --dir "<客户目录>"
python scripts/geo_audit.py trend --before "<上期>/metrics.json" --after "<本期>/metrics.json" --dir "<趋势目录>"
python scripts/geo_audit.py content --dir "<客户目录>"
python scripts/geo_audit.py baseline --dir "<客户目录>"
python scripts/geo_audit.py compare --dir "<客户目录>"
```

## 交付物

- `report.md` / `report.html`：屏幕阅读版报告（含七维雷达图、平台端差异、逐问题竞品对位）
- `report.print.html`：A4 打印版，浏览器「打印→另存为 PDF」即得 PDF
- `metrics.json` / `evidence_answers.csv` / `evidence_chain.json` / `verify_result.json`：可复算证据链
- `trend.json` / `trend.md`：多期趋势对比（v1.3.0）
- `content_report.json` / `content_report.md`：52 条内容规则诊断（v1.4.0）
- `baseline.json`：可追溯基线快照（v1.4.0）
- `competitor_matrix.csv`：逐问题竞品对位（v1.4.0）
- `qa_result.json`：17 项门禁结果

## 边界

- 不承诺排名、收录或推荐结果
- 不自动抓取 AI 平台，不编写或交付爬虫 / API 定时采集脚本，不接收账号密码 / API Key、不代登录后台、不读取后台或财务数据
- 强监管行业只做可见度与信源盘点，不出疗效、收益或合规判断
- 趋势对比只在同一问题集、平台、轮次下有可比性；未超噪声带的变化按抽样波动处理

署名：Luckyweave
