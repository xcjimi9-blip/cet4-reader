# CET-4 仔细阅读 · Windows

双击 Windows x64 版 `CET4Reader.exe` 启动。当前源码版本为 2.4，题库包含 2026 年 6 月第 1 至 3 套、2025 年 12 月第 1 至 2 套，共 10 篇仔细阅读、50 题。[已发布版本](https://github.com/xcjimi9-blip/cet4-reader/releases)

- 训练按篇正计时，可逐题查看答案和解析。选中一个单词后点「翻译」会自动查词并加入单词本。标题、正文、题干和 A–D 选项均可选中翻译。
- 单词优先查本地词库，完整句子、标题、题干和选项优先显示题库译文。其他英文选区由随程序打包的 Argos 英译中模型处理。翻译全程在本机运行，首次调用模型需要加载时间。
- 两栏均可选中文字后右键添加荧光标记。右键单击已标记的文字可取消。训练标记随文章保存，考试标记只在当次考试和阅卷页面保留。
- 点「批注」打开浮动工具条，可用工具条左端的抓手移动它。红笔、黑笔均有细、中、粗三档，圆点预览随笔宽和颜色变化。按住中键可拖动当前栏，滚轮也可用。点「退出批注」、按 `Esc` 或切篇会退出批注模式。
- 工具条的「橡皮」有小、中、大三档。选「局部擦除」可擦掉扫过的笔迹，选「整笔擦除」会删除接触到的整条笔迹，包括先前局部擦除后剩余的片段。荧光标记仍通过右键取消。
- 「撤销」按文章撤销上一步画线或一次完整擦除。训练笔迹与擦除结果按文章保存。考试批注在本次考试与阅卷期间可见，离开后清除。
- 考试每套两篇十题。倒计时 25 分钟，时间到按当前作答自动交卷。交卷后开放翻译、查词、解析和定位原文。
- 单击整行选项可作答，拖动英文可选中文字。翻译有结果时展开，可随时收起。错题本和单词本在左侧选择记录，右侧查看作答、解析或原文语境。记录较多时可在列表下方翻页。
- 单词本、错题本、训练荧光标记和手写批注保存在 `%LOCALAPPDATA%\CET4Reader\study.sqlite3`。错题记录在交卷时写入，保存失败可留在阅卷页点击「重试保存」。

## 本地构建

使用 Windows x64、Python 3.12（含 Tk）和 [Argos 英译中 1.9 官方模型包](https://argos-net.com/v1/translate-en_zh-1_9.argosmodel)。构建脚本校验模型包的 SHA-256，并将模型和许可材料嵌入单文件 EXE。

```powershell
uv venv .venv --python 3.12
uv pip sync --python .venv/Scripts/python.exe requirements-build.txt
.venv/Scripts/python.exe build_windows.py <模型包路径>
```

构建产物位于 `dist/v2.4/CET4Reader.exe`。构建脚本同时准备源码运行所需的 `models/`。从源码调试时可运行 `.venv/Scripts/python.exe app.py --data-dir <测试记录目录>`，界面回归测试可运行 `.venv/Scripts/python.exe -m unittest discover -s tests -v`。

`make_bank.py` 使用原导出 ZIP 和译文 ZIP 重建 `bank.json`。逐题解析和依据句在该脚本里维护。公开分发前请参见 [第三方材料与分发说明](THIRD_PARTY.md)。
