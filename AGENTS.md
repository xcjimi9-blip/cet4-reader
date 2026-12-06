# AGENTS.md — CET-4 Reader 协作与工程规范

本文件供 **Antigravity** 与 **Codex** 共同遵循。所有修改须在本地分支或独立 Git Worktree 中完成，经测试通过后再由主工作区审查合并。

## 1. 项目概览与核心文件
Windows 离线四级仔细阅读桌面应用（Python 3.12 + Tkinter + Pillow 4× 超采样渲染 + Argos 离线翻译）。

- `app.py`：主入口、窗口导航、设置页、训练/考试与批注调度
- `core.py`：版本号（`VERSION`）、答题状态 `Attempt`、SQLite 持久化 `Records`
- `ui.py` / `ui_raster.py`：浅/深色语义色表、弹簧动画、`Card`、`Button`、`SegmentedControl`、`Slider`、`Switch`、`AlertDialog`、`Scrollbar`、`SplitPane`、超采样渲染
- `study_text.py`：阅读文本区、行内译文插槽、荧光标记与滚动动画
- `option_rows.py`：A–D 选项行、零延迟点击与双击查词回滚、交卷后复盘标记
- `records_view.py`：错题本与单词本双栏视图、搜索过滤与遮挡自测
- `ink.py` / `ink_geometry.py`：透明手写批注层与橡皮擦几何切割
- `win_accessibility.py`：Windows UI Automation 无障碍名称与焦点同步
- `offline.py`：Argos 离线翻译工作线程
- `make_bank.py` / `bank.json`：题库生成脚本与静态题库数据
- `build_windows.py`：PyInstaller 单文件 EXE 打包脚本（产物输出至 `dist/v{VERSION}/`）
- `tests/`：`test_core.py`（核心逻辑）与 `test_reader_ui.py`（Windows Tk 界面回归测试）

## 2. 运行与测试命令（PowerShell）
主仓库已配置 `.venv`（Python 3.12）。**在独立 Worktree 中无需重复建虚拟环境，直接复用主仓库的 Python 解释器即可：**

```powershell
# 主仓库内运行全部测试
.venv\Scripts\python.exe -m unittest discover -s tests -v

# 独立 Worktree 内运行全部测试（复用主仓库 .venv）
..\CET4阅读器\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**强制要求**：每次提交前必须跑通全部 `tests/` 用例（当前共 35 项），并在汇报中说明实际跑过的命令与结果。

## 3. 代码与提交规范
- 全程使用简体中文沟通、写注释与文档（代码标识符和专有名词除外）。
- 遵循**最小改动原则**：只改当前任务涉及的文件，不顺手格式化或重写无关代码。
- **依赖冻结**：未经明确要求，不升级 `requirements-build.txt` 版本，不引入重型第三方库。
- **界面色彩**：新增或修改 UI 控件必须通过 `ui.BG` / `ui.WHITE` / `ui.INK` 等动态语义色令牌读取颜色，禁止硬编码浅色 hex 破坏深色模式适配。
- **数据保护**：不要直接手工修改 `bank.json` 原始题库语料，题库结构校验应通过测试或 `make_bank.py` 进行。

## 4. Antigravity + Codex 并行协作红线
1. **Worktree 物理隔离**：Codex 始终在独立分支与独立目录（如 `git worktree add -b feat/<任务名> "..\CET4阅读器-<任务名>" main`）内开发，不直接在 `D:\Gemini 项目\CET4阅读器`（`main`）修改代码。
2. **文件所有权互斥**：同一时间，**同一个文件只允许一个 Agent 修改**。`app.py` 和 `ui.py` 改动面广，尽量由 Antigravity 统筹或在无并发时单独分配给一方，避免大面积合并冲突。
3. **禁止越权 Git 操作**：任何 Agent **不得自行执行 `git push`、`git push --force`、`git reset --hard` 或删除主分支**；推送远端与发布打包由用户确认后执行。
4. **交接格式**：Codex 完成任务并本地 commit 后，简要列出修改文件、测试命令与结果，交由 Antigravity 在主仓库审查 diff、复跑测试并合并。

## 5. 后续可选协作任务（整合自原 CODEX_NOTE.md）
- **题库完整性回归测试**：在 `tests/` 中新增对 `bank.json` 的静态校验（篇目 ID 唯一、每套两篇每篇五题、答案有效、依据句索引不越界）。
- **Windows CI 自动回归**：新增 GitHub Actions（`windows-latest` + Python 3.12）自动执行 `unittest discover -s tests -v`。
- **拆分翻译调度模块**：将 `app.py` 中 `Reader` 的翻译队列推进与过期 token 判定抽离为纯逻辑模块，便于无 Tk 单元测试覆盖。
