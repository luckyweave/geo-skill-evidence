# 环境配置指南

本技能只有一个必需依赖：Python 3.8 及以上。不需要账号、Token、API Key 或任何第三方 pip 包；全部脚本仅用 Python 标准库。

## Python 运行时（依赖 id：python-runtime）

- 用途：所有确定性脚本的运行环境（plan / validate / analyze / verify / report / check / pack / demo / fixtures / site_audit 自测）。
- 支持版本：Python 3.8+；Windows / macOS / Linux。
- 官方主页：https://www.python.org/
- 官方文档：https://docs.python.org/3/
- 下载地址：https://www.python.org/downloads/
- 登录网址：不需要。
- Token / Key / OAuth 入口：不需要。
- 权限与 scope：无账号权限要求。仅需对客户工作目录的读写权限。
- 配置步骤：
  1. 终端执行 `python --version`；Windows 若找不到命令，改试 `py -3 --version`。
  2. 若命令不存在或版本低于 3.8，打开官方下载页选择对应系统与架构的 3.8 及以上版本。
  3. Windows 安装时勾选 Add python.exe to PATH 并保留 py 启动器；macOS 与 Linux 用官方安装包或系统包管理器安装。
  4. 不要安装任何 pip 包；本技能不使用第三方库。
  5. 重新打开终端，执行 `python --version`（或 `py -3 --version`）确认版本号。
- 凭据存储：不适用，无凭据。
- 验证方式：执行 `python "<技能目录>/scripts/check_environment.py"`，返回 `status: ready` 且退出码 0 即为就绪。
- 过期、权限、额度处理：不适用。若脚本报退出码 3，检查客户目录写权限与 `data/rubric.json` 是否完好。
- 轮换与撤销：不适用。
- 核验日期：2026-12-18。

## 环境检查

每次进入主流程前运行：

```bash
python --version
python "<技能目录>/scripts/check_environment.py"
```

检查器只读，不联网、不写文件、不回显任何凭据。输出 `status` 四种状态的处理方式：

| 状态 | 含义 | 下一步 |
|---|---|---|
| ready | Python 版本与必需文件齐全 | 直接进入主流程，不展示安装教程 |
| needs_setup | 缺少必需文件或评分口径文件非法 | 只展示缺失项，按上方步骤处理后重检 |
| unavailable | Python 版本低于 3.8 | 按官方指引升级后重检，不生成任何报告 |
| （退出码 2） | 检查器本身异常 | 按 stderr 的 `[E-ENV-CHECK]` 信息排查运行环境 |

## 可选联网能力（依赖 id：public-network）

`site_audit.py` 是唯一联网脚本，访问用户在命令中明确指定的公开官网及其 robots.txt、sitemap.xml、llms.txt 和站内链接。它只抓取公开页面，不登录、不读取 Cookie、不访问私网或本地地址。官方标准库文档：https://docs.python.org/3/library/urllib.request.html 。用户未提供网址或网络受限时跳过该步，报告标注「站点就绪度未执行」，不影响主审计流程。

其余脚本（`geo_audit.py` 命令入口、`geo_core.py` 核心库、`geo_report.py` 报告渲染、`evidence_chain.py`、`deliver_pack.py`、`check_environment.py`）全程离线。`geo_audit.py` 是唯一 CLI 入口，内部拆为三个模块，调用方式不变。

## 跨平台路径与 cwd（macOS / Linux / Windows）

- **任意 cwd 可运行**：脚本用 `Path(__file__).resolve().parent` 定位同包资源（`data/rubric.json`、`tests/fixtures.json`），不依赖当前工作目录。可用绝对路径从任意目录调用，例如 macOS/Linux：
  ```bash
  python "$HOME/skills/geo-brand-visibility-audit/scripts/geo_audit.py" run --dir "$HOME/clients/acme/20261218-R1"
  ```
- **含空格路径必须加引号**：所有 `--dir` / `--output` / `--before` / `--after` / `--advise` 的路径参数，在 macOS/Linux（bash/zsh）下若含空格会被拆成多个参数。一律用双引号包裹，例如 `--dir "$HOME/客户 项目/2026"`。Windows PowerShell / CMD 同样用双引号。
- **路径分隔符**：命令示例统一用正斜杠 `/`。Windows 下 Python 同时接受 `/` 与 `\`；macOS/Linux 只接受 `/`。不要照抄 Windows 反斜杠路径到 macOS/Linux。
- **文件名大小写**：Linux 文件系统大小写敏感，产物文件名以脚本常量为准（`report.print.html`、`metrics.json`、`evidence_chain.json` 等），不要手工改成大写或首字母大写；复制命令时保留原样。
- **中文文件名与 zip**：交付包文件名含中文，zip 内已设置 UTF-8 flag（bit 11），macOS/Linux/Windows 解压均不乱码；终端 locale 为 ASCII 也不影响脚本运行（所有输出文件固定 UTF-8，读取用 utf-8-sig 兼容 BOM）。
- **只读/受限目录**：不要在技能安装目录内写客户数据；`--dir` 指向客户可写目录。`pack` 需要目标目录写权限，否则退出码 3。
- **验证跨平台**：macOS/Linux 安装后执行 `python "<技能目录>/scripts/geo_audit.py" qa`、`python "<技能目录>/scripts/site_audit.py" --selftest`、`python "<技能目录>/scripts/check_environment.py"`，三者全过即为就绪。

## 本地采样工作台（v1.6.0）

`plan` 会在客户目录生成 `sampling_workbench.html`（离线单文件，任务快照内嵌，不读取相邻文件），用浏览器打开即可逐条录入。工作台不联网、不调用任何 AI 平台；采样仍在公开界面人工完成。浏览器文件写入能力因浏览器和启动方式而异：不支持时用「下载状态备份 + 导入状态恢复」；保存由用户触发，写入成功才显示「已保存」，下载成功不等于原目录已更新。

- **Node 可选**：前端逻辑测试需 Node 14+（`node --test tests/workbench_core.test.mjs`），仅开发/验收用，交付运行不需要 Node。无 Node 时跳过该项，不影响 Python 主流程。
- **浏览器兼容（阶段 3 已实测，2026-12-19）**：系统 Chrome 159、系统 Edge 159、Playwright Firefox 132、Playwright WebKit 18.2 四引擎通过同一套 8 条走查（0 JS 错误、CSV 十列差异 0、状态指纹一致）。四引擎实测了逐条录入、中文/逗号/双引号/换行/emoji/前后空格、来源三态、候选逐条确认、保存与缓存恢复、损坏 JSON/错客户/无时区时间拒绝、双窗口冲突。证据见 `../stage3-evidence/logs/browser_walkthrough*.json`。
- **仍未实测、不宣称支持**：Safari 真浏览器（仅 macOS；WebKit 内核实测 ≠ Safari 实测）、macOS、Linux（WSL 被安全策略禁用）、移动端真机、商城内嵌运行环境。Firefox/WebKit 为 Playwright 打包版，非系统原版浏览器。权限撤销、中文路径下载在 headless 下降级路径实测，真实图形界面的文件选择器行为未逐项验证。
- 完整用法见 [workbench-guide.md](workbench-guide.md)。
