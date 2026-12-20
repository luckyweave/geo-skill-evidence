# 采样工作台 E2E 走查（可复跑，可选依赖）

G-T09：把阶段 3 的四引擎浏览器走查升级为可重复脚本。用与阶段 3 相同的选择器和断言，参数化工作台路径与浏览器引擎，可随时对任意生成的 `sampling_workbench.html` 重跑。

**这是可选依赖，不侵入零依赖主流程**：主流程 `qa`/`selftest`/`fixtures` 不需要浏览器或 Node 依赖；本脚本缺失 `playwright-core` 时以退出码 2 跳过（SKIP），不影响交付。

## 运行

```bash
# 1. 先生成一个采样工作台（需客户档案）
python scripts/geo_audit.py plan --dir "<客户目录>"

# 2. 跑 E2E（chromium + 系统 Chrome；需 playwright-core）
WB_HTML="<客户目录>/sampling_workbench.html" \
WB_EXECUTABLE="C:/Program Files/Google/Chrome/Application/chrome.exe" \
node tests/e2e/workbench_e2e.cjs
```

若 `playwright-core` 未装到 node_modules，用 `WB_PW` 指向已有副本（如 `WB_PW=../stage3-evidence/scripts/node_modules/playwright-core`）。缺失依赖时脚本以退出码 2 跳过，不影响主流程。

环境变量：

| 变量 | 说明 | 默认 |
|---|---|---|
| `WB_HTML` | `sampling_workbench.html` 路径（必填） | 空（缺失则 SKIP 并提示） |
| `WB_ENGINE` | `chromium` / `firefox` / `webkit` | `chromium` |
| `WB_EXECUTABLE` | 浏览器可执行文件路径（系统浏览器） | Playwright 捆绑浏览器 |
| `WB_PW` | `playwright-core` 包路径（Node 解析不到时用） | Node 默认解析 |
| `WB_OUT` | 日志输出目录 | `tests/e2e/e2e-out/` |

退出码：0 全过 / 1 失败（有 `e2e-<engine>.json` 日志）/ 2 可选依赖或参数缺失（SKIP）。

## 覆盖的走查点

- 工作台加载、任务列表非空、0 JS 错误
- 中文 / emoji / 换行 / 前后空格 原文录入
- 来源三态：none / missing（captured 需候选 URL，见阶段 3 完整脚本）
- `+08:00` 与 `Z` 两种时区
- 确认按钮写入状态（task 状态变为 confirmed）
- **P0 回归**：编辑回答正文后，来源确认自动退回 `unconfirmed`

完整四引擎走查（含 captured 候选 URL、手工补录、关闭恢复、损坏 JSON、双窗口冲突、CSV 十列语义比对）见阶段 3 原始脚本 `stage3-evidence/scripts/wb_walkthrough_multi.cjs` 与证据 `stage3-evidence/logs/browser_walkthrough*.json`。本脚本是精简可复跑版，用于日常回归，不替代阶段 3 的完整证据。

## 说明

- 本脚本只操作浏览器 UI，**不评分、不导入 answers.csv**，不联网。
- 截图/GIF：README 的三张界面截图由同一浏览器渲染本地 demo HTML 生成（PNG）；GIF 动态录制在当前环境不可用，未制作。
