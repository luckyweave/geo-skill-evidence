# GEO Skill — 外部验证证据仓（署名 Luckyweave）

本仓目的：为 `geo-brand-visibility-audit` v1.8.0 提供**第三方可复核**的外部证据，补齐「真实 Linux/macOS/Windows 实测」这项此前只能本地模拟的缺口。

## 目录

- `skill/` — 被测 skill 源码（v1.8.0，author=Luckyweave；与源目录 diff -rq 一致）
- `.github/workflows/os-matrix.yml` — 真实 OS 矩阵 CI
- `real-client-pilot.md` — 真实付费客户试跑执行包
- `pilot-SIMULATED-NOT-REAL/` — 合成演练产物（**非真实证据，禁止对外引用**）
- `skill/references/competitive-landscape.md` — 公开资料口径的同维度竞品对标

## CI 矩阵

| runner | Python | 验证项 |
|---|---|---|
| ubuntu-latest | 3.11 / 3.13 | 环境检查、geo_audit selftest、site_audit selftest（27 项抓取）、73 fixtures、全量 QA、数字一致性、POSIX 任意 cwd + 中文目录、ASCII locale、打包断言、解压复跑 |
| macos-latest | 3.13 | 同上（不含 ASCII locale） |
| windows-latest | 3.13 | 同上（不含 ASCII locale；POSIX 步骤走 Git Bash） |

> Python 3.8/3.9 已 EOL，`setup-python@v5` 在新 runner 上不再提供其构建；最低验证版本为 3.11。macOS/Windows 各只需一个版本证明跨平台（3.13），3.11 由 Linux 覆盖——排除 `macos-latest/py3.11` 与 `windows-latest/py3.11` 以避免新账号 runner 长时间排队。3.8 语法兼容性由静态检查覆盖。

五个 job 并行，`fail-fast: false`；每个 job 上传 `evidence-*` artifact，含 `environment.txt`（OS/Python/commit/runID）与 `version.txt`。数字一致性由 `skill/scripts/consistency_check.py` 从单一来源（geo_core.VERSION / rubric / fixtures / node test）导出并校验文档锚定数字，故意改错任一数字即 CI 失败。

## 复核方式

1. 打开 Actions → 最新一次 `GEO Skill - Real OS Matrix` run。
2. 核对四个 job 全绿；展开任一 job 的 `6. POSIX path` 步骤应见 `POSIX+UTF8 path: OK`。
3. 下载任一 `evidence-*` artifact，核对 `environment.txt` 中 runner 类型与 Python 版本。
4. 本地复算：下载 `skill/`，执行 `python scripts/geo_audit.py qa` 与 `python scripts/site_audit.py --selftest`。

## 边界

- CI 证明的是**脚本在真实 Linux/macOS 上可跑、自测全过**，不证明 AI 平台回答真实、不证明客户效果。
- 竞品对标全部来自公开文档，未登录任何平台实测；不得据此宣称「超过某厂商」。
- 真实付费客户试跑尚未完成；`real-client-pilot.md` 是可直接执行的方案，不是已完成证据。
