# CET-4 仔细阅读 · Windows 简版

打开 `dist/CET4Reader.exe`。这是 Windows x64 便携版。题库包含 2026 年 6 月第 1、2 套的四篇仔细阅读，共 20 题。

- 训练按篇正计时，可逐题查看答案和解析。在任意一栏选中英文后，可翻译选区或查单词。训练查词会记录单词、释义和出处。
- 考试按套进行，每套两篇十题。倒计时 25 分钟，到点自动交卷。交卷后可翻译、查词、看解析和定位原文。
- 题库首页可以关闭联网翻译。离线时，正文使用逐句中译，标题、题干和选项使用预存译文。离线查词使用内置单词表。
- 错题本与单词本保存在 `%LOCALAPPDATA%\CET4Reader\study.sqlite3`。当前作答随窗口退出结束。点交卷后才写入错题。

联网翻译默认使用 MyMemory，点击翻译或查词时向服务发送选中的英文。服务限额或网络不可用时会显示离线结果。可通过 `CET4_TRANSLATOR_KEY` 和 `CET4_TRANSLATOR_REGION` 环境变量改用 Azure Translator。

开发时运行 `python app.py`。用 PyInstaller 打包的命令如下。

```powershell
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name CET4Reader --add-data "bank.json;." app.py
```

`make_bank.py` 使用原导出 ZIP 和译文 ZIP 重建 `bank.json`。逐题解析和依据句在该脚本里维护。
