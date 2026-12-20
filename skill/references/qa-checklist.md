# 质量验收标准与出厂 QA 清单（QA Checklist）

两类验收：**技能交付验收**（这份技能包本身是否可用、可复现）与**每份客户报告出厂验收**（这一单能不能交给客户）。任何一项不过，不交付。

## 1. 技能级验收（每次发版前）

| 编号 | 验收项 | 通过判据 | 验证方式 |
|---|---|---|---|
| SK-01 | 结构与命名 | 通过校验器（workbuddy + marketplace），0 error / 0 warning | validate_skill.py |
| SK-02 | 环境检查 | check_environment.py 返回 status=ready 且 exit 0 | 解压后从其他目录以绝对路径执行 |
| SK-03 | 脚本自测 | geo_audit.py selftest、site_audit.py --selftest 均 exit 0；site_audit 自测须覆盖核心 12 + 扩展 16 + 联网抓取 27 项、GB18030 解码、SSRF 重定向防护 | 安装解压后执行 |
| SK-04 | 回归用例 | geo_audit.py fixtures 73/73 通过（23 正向 + 50 负向逐条命中错误码，含 trend 四类可比性硬校验与 v1.6.0 工作台导入 6 例）；前端另跑 node --test tests/workbench_core.test.mjs（15 条） | 同上；临时目录物化，不改技能目录 |
| SK-05 | 演示全流程 | demo 生成 150 条样例，verify ok、QA 全部通过、交付包可导出 | geo_audit.py demo --dir <空目录> |
| SK-06 | 幂等与可复现 | 同输入重跑 report / pack，报告、证据链、verify_result、zip 与 manifest 逐字节一致 | selftest 与 fixtures 覆盖；可手工比对哈希 |
| SK-07 | 口径可追溯 | metrics.meta 与报告含 rubric_version + rubric_sha256；改 data/rubric.json 后旧 metrics 被 check 拦下 | fixtures `bad-16-rubric-stale` |
| SK-08 | 证据链可复核 | 改 answers 文本/附件/digest/结构分别触发 E-CHAIN-MISMATCH / missing / E-CHAIN-DIGEST / E-CHAIN-STRUCTURE | selftest 与 fixtures bad-08..10 |
| SK-09 | 无外部依赖 | 仅 Python 3.8+ 标准库；geo_audit / evidence_chain / deliver_pack / check_environment 不联网 | 断网或只读环境运行 |
| SK-10 | 不夸大能力 | 文档与 SKILL.md 不宣称自动抓取、不保证效果；演示数据显著标注；证据链边界写明 | 人工审阅 + QA 报告 |
| SK-11 | 数据真实性 | 不含真实客户数据、密钥、硬编码内网地址或真实个人路径 | 校验器扫描 + 人工复核 |
| SK-12 | 打包干净 | zip 无 .DS_Store / __MACOSX / __pycache__ 等杂质 | package_skill.py 自检 |
| SK-13 | 错误可自愈 | 高频 E-* 错误（E-TIME / E-COVERAGE / E-DUP-ID / E-DUP-CELL / E-UNKNOWN-Q / E-UNKNOWN-ENGINE / E-ROUND / E-EMPTY-ANSWER / E-CAPTURE / E-PROFILE-* / E-CHAIN-* / E-PACK-* / E-WB-* 等）每条带非空 `fix` 建议；validation_report.json / import_report.json 每条 error/warning 有 fix 字段；退出码与错误码文本不变 | selftest `fix_for`/`attach_fixes` 断言；负向 fixtures 命中错误码时输出含 `fix:`。fix 映射表见 `scripts/geo_core.py` ERROR_FIXES，命令速查见 `references/cli-and-checks.md` |

## 2. 单份报告出厂 QA（`check` 命令 + 人工复核）

先运行（verify 必须在 analyze 之后、交付之前执行；analyze 会清除旧的 verify_result.json）：

```bash
python "<技能目录>/scripts/geo_audit.py" verify --dir "<客户目录>"
python "<技能目录>/scripts/geo_audit.py" check --dir "<客户目录>"
```

自动门禁（qa_result.json 必须 ok=true，共 17 项）：

1. FILES_PRESENT：report.html、report.md、report.print.html（v1.2.0 起，A4 打印版，含 `@page`）、metrics.json、validation_report.json、action_plan.csv、evidence_answers.csv、question_matrix.csv、evidence_chain.json、verify_result.json 等齐全。
2. REPORT_SIZE：报告篇幅达标。
3. REQUIRED_DISCLAIMER_TERMS：抽样 / 置信 / 不承诺 / 免责声明 / 证据都在。
4. NO_ABSOLUTE_PROMISES：无「霸屏、保证排名/推荐/收录/被推荐/见效、稳居第一、排名第一、100% 被引用、零风险、躺赚」等用语。
5. EVIDENCE_ROWS：evidence_answers.csv 行数 = 有效样本数。
6. ACTION_PLAN：行动清单非空、优先级仅 P0/P1/P2。
7. ACTION_IN_REPORT：全部行动（含 action_code）出现在报告中。
8. METRICS_CONSISTENT：提及率、覆盖率算术与指数重算一致，报告包含指数数值。
9. DEMO_LABELED / NOT_MISLABELED_AS_REAL：演示数据有「演示合成数据」标注；非演示数据未被误标为演示。
10. INPUT_FRESH（v1.5.3 起）：metrics.meta.answers_sha256 与当前 answers.csv 的 sha256 一致；若 analyze 之后改动过回答，现有 metrics/报告/证据链均为旧结果，必须重新 run 才能交付。
11. EVIDENCE_CHAIN_VERIFIED：verify_result.ok=true、digest.ok=true、摘要与当前 evidence_chain.json 一致、chain_digest 复算一致、条目数 = 有效样本数、报告载明证据链指纹。
12. RUBRIC_FRESH：metrics.meta 的 rubric_version / rubric_sha256 与当前 data/rubric.json 一致，报告载明口径版本。
13. ADVISOR_GROUNDED（有 advisor_notes.md 时）：无承诺用语；其中百分比 / 指数可在 metrics.json 复算（95% 置信水平与 CI 边界允许）。
14. ADVISOR_BINDING（有 advisor_notes.md 时）：至少引用 1 个本期 action_plan.csv 的 action_code，且不得出现不在本期清单的编号。
15. PRINT_LAYOUT：report.print.html 含 `@page`、`size:A4` 与 `break-inside` 打印规则（v1.3.0 起）。
16. PRINT_SECTIONS：打印版含「平台端差异」与「逐问题竞品对位」两个新增章节（v1.3.0 起）。
17. RADAR_CHART：HTML 与打印版内联七维雷达图 SVG（零外链），图例权重与维度同名（v1.3.0 起）。

人工复核（逐项打勾后才可发送客户）：

- [ ] **样本门槛**：L1 明示「探索版/低覆盖档位」；L2 样本覆盖档位为中或中高（非统计置信水平）；覆盖率 ≥ 90%（60%–90% 必须在报告中说明缺口且不得对外称正式结论；< 60% validate 已拒绝）。正式 L2/复测每条回答绑定截图、关键摘要当日外发客户留存。
- [ ] **数据一致性**：抽查 3 条 evidence_answers.csv，原始回答、提及上下文、引用域名与报告一致；无重复 answer_id、无缺轮次平台。
- [ ] **证据链现场核对**：确认 answers.csv、artifacts/ 在 analyze 之后未被手工改动；verify_result.ok=true；报告“证据链与可复核性”章节有 chain_digest 与复核结论；向客户说明证据链只证明文件一致、不证明平台回答真实。
- [ ] **别名误判**：抽查提及样本的 mention_context，确认品牌/竞品同名词没有明显误召回；误召回需修正别名后重新 analyze（证据链随之重建）。
- [ ] **结论克制**：结论与数据方向一致；不把低样本平台写成确定性结论；不把相关写成因果；不用单条回答下结论。
- [ ] **顾问解读**：只引用报告内数字；引用的行动编号能在 action_plan.csv 找到；无新增案例或客户名；演示数据保留演示标注。
- [ ] **合规**：无排名/收录/推荐承诺；无「第一」「最」等绝对化用语；强监管行业未给效果或合规结论；负面基调为模型标注且已声明。
- [ ] **信源公平**：只分析被引用的公开域名，不暗示付费买榜；不泄露竞品未公开信息。
- [ ] **隐私**：artifacts/ 截图与回答原文中若含个人信息、头像、手机号已打码；未附带客户账号或密钥。
- [ ] **交付包**：`pack` 已导出；打开 01-管理层一页摘要.html 检查打印版式；05-交付确认单.md 信息正确；manifest-sha256.txt 行数与交付文件一致；演示样例与真实客户文件不混放。
- [ ] **v1.2.0 三件套**：`report.print.html` 存在且含 `@page{size:A4}`；浏览器打开后「打印→另存为 PDF」分页正常、中文不乱码；报告含「平台端差异」与「逐问题竞品对位」两节，逐竞品列未出现 `—`（若出现，检查 evidence_answers.csv 是否完整）。

## 3. 客户验收标准（写进交付确认单或交付邮件）

客户在收到交付包后 5 个工作日内，可提出**事实性或计算性错误**的修改；以下视为验收通过：交付物与约定清单一致；报告与 05-交付确认单包含样本量、置信区间、证据链指纹与免责声明；解读会完成（如含）；没有将未采样平台或未提供数据写成结论。

**不属于免费修改范围**：要求改结论、要求删除真实负面基调、要求增加「保证排名/收录」的承诺、要求超出约定采样量的补充平台、要求把探索版报告写成正式置信结论、要求修改封存后的证据链或重新生成指纹。可另行报价加测或改约。

## 4. 复测验收

- 复测必须同问题集（questions.csv 逐行一致）、同平台集合、同轮次；否则只能叫「新一期审计」，不能做前后对比。
- 变化判断按 methodology.md §5：超噪声带 + 方向一致 + 两次同向 = 有效；否则为待观察/不可判。
- 复测报告必须同时呈现两期指标、各自置信区间与差异来源说明（同期模型更新、平台改版等），并各自附证据链指纹。

## 5. 归档

每单交付后归档目录：客户档案、questions/plan、answers 原文、artifacts/、tone_labels、validation_report、metrics、evidence_chain、verify_result、report、action_plan、qa_result、交付目录（含 manifest 与 zip）、授权记录、案例卡（如有）。至少保存 12 个月，便于复测与争议核对；归档后可用 `verify --dir <归档目录>` 复核是否被改动。
