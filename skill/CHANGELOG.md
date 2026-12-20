# Changelog

本文件记录 `geo-brand-visibility-audit` 技能的版本变更。格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本（MAJOR.MINOR.PATCH）。

> 说明：1.1.0–1.7.0 的历史条目根据 `交付说明.md`、`phase5-evidence/Phase5-发布前检查报告.md`、`geo-delivery-engine/06-沉淀/` 及各版本留档回填，力求准确；当时的逐字措辞以对应版本归档为准。当前版本口径以 `SKILL.md`、`references/qa-checklist.md` 为准。

## [1.8.0] — 2026-12-20

### Added
- `CHANGELOG.md`、`LICENSE.txt`：补齐版本变更记录与商业许可声明。
- `references/cli-and-checks.md`：从 SKILL.md 迁出退出码/错误码、输出目录树、自测回归与附加命令细节。
- 「按场景读」路由表：SKILL.md 入口层给出「想做什么 → 读哪份 reference / 跑哪条命令」。

### Changed
- `SKILL.md` 入口层瘦身：245 行 → ≤120 行，版本历史句迁入 CHANGELOG，行为与命令口径不变。
- CI 证据仓 `geo-ci-evidence/skill/` 从 v1.5.0 同步到 v1.8.0（32 文件），workflow fixtures 由 60 改为 73。
- `tests/trigger-cases.md` 升级到 v2.0：去掉「对应技能 1.1.2」，用例扩到 16–24 条，新增「静态覆盖核对 + 真实宿主盲测待执行」的诚实口径。

### Fixed
- `references/workbench-guide.md`：修正「商城包仍 v1.5.2，未同步到 1.7.0」这一自相矛盾表述（商城包实际已于 1.7.0 同步）。

## [1.7.0] — 2026-12-20

### Changed
- `scripts/geo_audit.py`（4009 行）拆分为三模块：`geo_audit.py`（2917，唯一 CLI 入口）、`geo_report.py`（795，报告渲染）、`geo_core.py`（353，常量/IO/匹配/统计）。经 AST 等价性验证：91 个函数/类逐字一致、常量值一致，零逻辑改动。
- `check` 帮助文本 16 项 → 17 项；QA 分节注释 13 checks → 17 checks；`tests/fixtures.json` 中「QA 13/13」→「QA 17/17」。
- 商城上架包 `luckyweave-geo-compass` 从 v1.5.2 全量重建到 v1.7.0（纳入工作台与脚本拆分），32 文件。

## [1.6.1] — 2026-12-19

### Fixed
- 采样工作台两处输入校验 P0：① 修改回答正文后清除来源确认并把候选退回待核实；② 确认按钮改用 `checkTask` 严格单条校验，杜绝 draft 任务因批量导出跳过而放行空回答/无时区/来源未确认。
- 修复 docstring「13 gate checks」漂移为 17。

### Added
- Chrome / Edge / Firefox / WebKit 四引擎真实浏览器端到端走查证据（0 JS 错误、CSV 十列语义差异 0）。Safari 真机、macOS、Linux、移动端、商城内嵌环境仍未实测，不作宣称。

## [1.6.0] — 2026-12-19

### Added
- 离线采样工作台 `sampling_workbench.html` + `assets/workbench_core.js`（UMD）：逐条录入、来源三态、时间确认、草稿续做、冲突检测、导出状态 JSON。
- `export-workbench` 命令：把工作台状态 JSON 转成标准十列 `answers.csv`，校验失败保留原 CSV。
- `tests/workbench_core.test.mjs`：15 条 Node 内置前端逻辑测试。

## [1.5.3] — 2026-12-18

### Fixed
- 依审查报告修复四个 P0 与现存 bug（见 `geo-brand-visibility-audit-审查报告.md` 与阶段交付留档）。

## [1.5.2] — 2026-12-18

### Changed
- 上架命名定为「GEO 可见度罗盘 / luckyweave-geo-compass」，frontmatter 增加商城专属显示名与简介字段。

## [1.5.1] — 2026-12-18

### Added
- GitHub Actions 真机 CI 矩阵（ubuntu-latest / macos-latest），公开仓 `luckyweave/geo-skill-evidence`。

## [1.5.0] — 2026-12-18

### Added
- 站点体检扩展到 55 项（12 核心 + 16 扩展 + 27 联网抓取 C01–C27，逐跳 SSRF 防护）。
- 新增命令：`trend`（各指标独立噪声带、硬校验可比性）、`content`（52 条规则）、`baseline`、`compare`、`advise`、`qa`。
- 竞品同维度对标 `references/competitive-landscape.md`。

### Changed
- 自动质检门禁 13 → 16 项；回归用例 23 → 64 条。
- 置信度措辞：「中高置信度」→「样本覆盖档位（非统计置信水平）」，标注便利抽样不外推。
- 证据措辞：「第三方审计 / 可采证」→「复核记录与计算过程可复算」。

## [1.2.0] — 2026-12-18

### Added
- 报告增补三节：平台端差异与采样口径、逐问题竞品对位、A4 可打印版 `report.print.html`（`@page` 规则，浏览器打印为 PDF）。

## [1.1.2] — 2026-12-18

### Fixed
- 触发口径与边界措辞修订（该版本为触发评估 v1.0 的评估对象）。

## [1.1.0] — 2026-12-18

### Added
- 首个可上架版本：固定问题集 × 多平台多轮人工采样 × 可追溯证据链 × 独立复核。
- `data/rubric.json` 作为评分口径唯一数据源（GEO-RUBRIC-1.1.0）：七维权重、等级带、置信度阈值、噪声带、覆盖率门槛；指纹写入 metrics.meta 与报告。
- 证据链 `evidence_chain.json`：逐条十字段 sha256 + `chain_digest` + 自描述 `digest_rule`，`verify` 独立重算。
- `pack` 交付包：一页摘要、报告、行动清单、证据链、交付确认单、manifest、固定时间戳 zip。
- 统一退出码 0/1/2/3 与 `E-*` 错误码；23 条 fixtures 回归；13 项自动门禁 + 人工复核。
- 定价与话术 `references/pricing-and-sales.md`、`business-playbook.md`；7 项客户最小必要信息。

[1.8.0]: https://github.com/luckyweave/geo-skill-evidence
[1.7.0]: https://github.com/luckyweave/geo-skill-evidence
[1.6.1]: https://github.com/luckyweave/geo-skill-evidence
