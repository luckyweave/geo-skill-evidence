# CLI 命令、错误码与检查细节

本文件从 SKILL.md 迁出，供需要时查阅。命令口径与 SKILL.md 主流程一致，均为离线执行（除 `site_audit.py` 抓公开官网）。所有命令形如 `python "<技能目录>/scripts/geo_audit.py" <子命令>`，任意 cwd 可用。

## 1. 完整命令清单

| 子命令 | 用途 | 关键参数 |
|---|---|---|
| `plan` | 生成问题集、计划、采样工作表与工作台 | `--dir`；可选 `--questions <问题集.json>` |
| `preview` | plan 后输出归一化确认摘要（品牌/竞品/平台/问题数/样本量/已填缺失），确认后再采样 | `--dir`；可选 `--profile` / `--yes`（仅标记） |
| `report-issue` | 生成脱敏问题反馈模板（含版本/错误码，不含凭据） | 可选 `--code` / `--describe` / `--out` |
| `export-workbench` | 工作台状态 JSON → 标准十列 answers.csv | `--state <状态.json> --out <answers.csv> --dir` |
| `validate` | 校验 answers.csv 与覆盖率 | `--dir` |
| `analyze` | 评分、证据链封存（强制重跑 validate） | `--dir` |
| `verify` | 独立复核证据链 | `--dir` |
| `report` | 生成 report.html / report.md / report.print.html | `--dir`；`--lang en/both` 额外生成 report.en.md（英文摘要） |
| `check` | 17 项交付前门禁 | `--dir` |
| `run` | 串行 validate → analyze → verify → report → check | `--dir` |
| `pack` | 导出客户交付包（前置 verify ok + check 全过） | `--dir --output` |
| `demo` | 生成 150 条合成样本完整样例（标注非真实） | `--dir <空目录>` |
| `selftest` | 脚本内部自测 | — |
| `fixtures` | 临时目录物化 73 条回归用例 | — |
| `qa` | 一键汇总 selftest + fixtures + demo + 门禁 | — |
| `version` | 显示技能与评分口径版本 | — |
| `trend` | 两期趋势对比（硬校验可比性） | `--before <metrics.json> --after <metrics.json> --dir` |
| `content` | 52 条规则文本体检 | `--dir` 或 `--text` / `--csv` |
| `baseline` | 固化指标、证据链摘要与输入哈希 | `--dir` |
| `compare` | 导出 competitor_matrix.csv | `--dir` |

`site_audit.py`（唯一联网脚本，仅抓用户指定的公开官网）：
- 体检：`python "<技能目录>/scripts/site_audit.py" <URL> --max-pages 6 --out <site_audit.json>`
- 离线建议：`python "<技能目录>/scripts/site_audit.py" --advise <site_audit.json> <out.md>`
- 自测：`python "<技能目录>/scripts/site_audit.py" --selftest`

## 2. 退出码

| 退出码 | 含义 | 处置 |
|---|---|---|
| 0 | 成功（verify 表示结构、摘要与逐条哈希全部通过） | 按交付答复要点汇报实际产物 |
| 1 | 输入错误：档案缺失/占位符/字段非法、answers 校验失败、pack 前置未满足 | 按 stderr/stdout 的 `[E-...]` 代码修正输入后重跑 |
| 2 | 门禁或复核失败：verify 哈希不符、check 未全过、自测/回归失败 | 停止交付，按 verify_result.json / qa_result.json 定位并修复 |
| 3 | 运行环境或读写错误：rubric 损坏、IO 失败、未预期异常 | 检查 data/rubric.json、目录写权限与 Python 版本 |

## 3. 常见错误码

| 错误码前缀 | 场景 |
|---|---|
| E-PROFILE-* | 档案缺失、占位符、品牌/品类/域名/竞品/平台/轮次/问题数非法 |
| E-MISSING-FILE / E-QUESTIONS-HEADER / E-ANSWERS-HEADER | 缺文件或缺列 |
| E-DUP-ID / E-DUP-CELL / E-UNKNOWN-Q / E-UNKNOWN-ENGINE / E-ROUND / E-TIME / E-EMPTY-ANSWER / E-CAPTURE | answers.csv 行级校验失败 |
| E-COVERAGE / E-Q-NO-DATA / E-ENGINE-NO-DATA | 覆盖率 < 60% 或问题/平台零样本 |
| E-CHAIN-MISSING / E-CHAIN-STRUCTURE / E-CHAIN-DIGEST / E-CHAIN-MISMATCH | 证据链缺失、结构非法、摘要被改、逐条哈希/附件/未封存行不一致 |
| E-PACK-INPUT / E-PACK-IO | 交付包前置未满足 / 写出失败 |
| QA 检查项 ID（如 EVIDENCE_CHAIN_VERIFIED、RUBRIC_FRESH、ADVISOR_GROUNDED） | check 的失败项，见 qa_result.json |

**错误可自愈（fix 提示）**：所有 E-* 错误输出在屏幕与 `validation_report.json` / `import_report.json` 中都附一条非空 `fix:` 建议（如 `E-TIME … | fix: sampled_at 需带时区偏移，如 2026-12-19T10:00:00+08:00`）。fix 映射表是 `scripts/geo_core.py` 的 `ERROR_FIXES`，按错误码最长前缀匹配；新增错误码请同步补 `fix`。退出码与错误码文本不受影响。

## 4. 输出目录树（完整交付）

```text
<客户目录>/
├── client_profile.json        客户档案（含别名、域名、竞品、平台、计划）
├── questions.csv / plan.json / sampling_worksheet.html（静态打印版）
├── sampling_workbench.html    交互采样工作台（离线单文件，可中断续做）
├── workbench_state.json / import_report.json   工作台状态与导入报告（可选）
├── answers.csv                原始回答记录（输入，十列）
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
├── qa_result.json             17 项门禁结果（全部 PASS 才可交付）
└── 交付/                      pack 导出的客户交付包（见 SKILL.md 第 10 步）
```

- 报告命名：真实客户 `work/<client_id>/<YYYYMMDD>-<round>/`；演示与真实客户文件分开存放。
- `pack` 产出：01-管理层一页摘要.html、02-报告.html、02b-A4 打印版.html、03-行动清单.csv、04-证据链.json、05-交付确认单.md、manifest-sha256.txt、`GEO交付包-<client_id>.zip`；同名文件覆盖，请指向本次专用目录。

## 5. 自测与回归

```bash
python "<技能目录>/scripts/check_environment.py"
python "<技能目录>/scripts/geo_audit.py" selftest
python "<技能目录>/scripts/geo_audit.py" fixtures
python "<技能目录>/scripts/site_audit.py" --selftest
node --test "<技能目录>/tests/workbench_core.test.mjs"
```

- 全部离线；退出码 0 表示通过。
- `fixtures` 在临时目录物化 73 条用例（23 正向 + 50 负向），不改动技能目录。
- `qa` 一键汇总 selftest / fixtures / demo / 门禁；`version` 显示技能与评分口径版本。
- 工作台前端逻辑用 Node 内置测试，无 npm 依赖（Node 18+）。

## 6. 附加命令细节

### trend（多期趋势）
`trend --before <上期>/metrics.json --after <本期>/metrics.json --dir <趋势目录>` 输出 trend.md / trend.json。硬校验问题集（含题目正文与权重指纹）/平台/轮次/口径一致，跨客户或跨品牌拒绝；各比率按自身噪声带判方向，无样本量指标只陈述变化。单期对比不构成「连续两次同向」的有效趋势结论，需三期数据由顾问人工确认后方可对外表述为趋势。

### content（内容诊断）
`content --dir <客户目录>`（或 `--text` / `--csv`）按 52 条规则输出 content_report.json / md；只做文本规则体检，不预测平台引用。

### baseline（基线冻结）
`baseline --dir <客户目录>` 固化指标、证据链摘要与输入文件哈希，供跨期对比。

### compare（竞品对位）
`compare --dir <客户目录>` 导出 competitor_matrix.csv（逐问题我方/竞品并列与 winner）。

### site_audit --advise（站点改进建议）
`--advise <site_audit.json> <out.md>` 离线把站点体检（核心 + 扩展 + 27 项联网抓取）未通过项映射为 P0/P1/P2 行动清单。

### demo（演示样例）
`demo --dir <空目录>` 生成 150 条合成样本的完整样例包（含证据链、复核、顾问解读、17 项 QA 全过），报告显著标注「演示合成数据（非真实采样）」。

### preview（运行前确认环，v1.8.0）
`preview --dir <客户目录>` 在 plan 后、采样/validate 前输出归一化摘要（品牌、竞品、平台、问题数、计划样本量、已填/缺失项）并写 preview.json。脚本非交互、不阻塞 stdin（QA/demo 不受影响）；`--yes` 仅在 preview.json 标记 `user_confirmed`，不代替人工核对。用法：plan → preview → 用户确认无误 → 采样 → validate。`--lang` 不影响本命令。

### report --lang en（英文报告，v1.8.0）
`report --dir <客户目录> --lang en` 在中文三件套之外额外生成 `report.en.md`（英文执行摘要：结论、指标表、维度评分、行动清单、证据链边界），数字全部来自 metrics.json，与中文报告一致；中文报告仍是正式交付物。`--lang both` 同时生成。`run` 默认 zh（不受影响）。

### report-issue（反馈入口，v1.8.0）
`report-issue --code E-TIME --describe "validate 报无时区" --out issue.md` 生成脱敏反馈模板（含技能版本、rubric 指纹、错误码、场景、复现步骤），明确要求提交前删除账号/API Key/客户真名/未公开数据。不带 `--out` 时写 `./issue-report.md`。

### 工作台 E2E 可复跑（可选依赖，v1.8.0）
`tests/e2e/workbench_e2e.cjs` 把浏览器走查升级为可重复脚本，缺 playwright-core 时退出码 2 跳过（不侵入零依赖主流程）。用法与环境变量见 `tests/e2e/README.md`。数字一致性可从单一来源校验：`python scripts/consistency_check.py --dir <技能目录>`（version/rubric/fixtures/gates/node 任一文档漂移即失败）。
