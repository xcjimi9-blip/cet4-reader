# 第三方材料与分发说明

## 英译中模型

本程序使用 Argos Open Tech 打包的 Argos Translate 英译中 1.9 模型 `translate-en_zh-1_9.argosmodel`。模型源自 Jörg Tiedemann 和 Santhosh Thottingal 的 OPUS-MT。上游包的 README 将原始 OPUS-MT 模型标为 CC BY 4.0。Argos 维护者另说明 `.argosmodel` 二进制适用 Argos 的 MIT/CC0 许可。随包保留 OPUS-MT 的 CC BY 4.0 署名及许可信息。程序内置原包的模型权重、配置、词表和分词模型，应用端采用 PySBD 分句。原包的 Stanza 文件未被纳入。

- [Argos 官方模型索引](https://github.com/argosopentech/argospm-index)和[英译中 1.9 原包](https://argos-net.com/v1/translate-en_zh-1_9.argosmodel)
- [Argos 维护者对模型许可的说明](https://github.com/argosopentech/argos-translate/issues/533)
- [OPUS-MT 项目](https://github.com/Helsinki-NLP/Opus-MT)与 [OPUS-MT 论文](https://aclanthology.org/2020.eamt-1.61/)
- [CC BY 4.0 许可全文](https://creativecommons.org/licenses/by/4.0/legalcode)
- 原包 SHA-256 为 `433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab`。

## 运行组件

| 组件 | 许可或上游文件 |
| --- | --- |
| CTranslate2 4.9.1 | [MIT](https://github.com/OpenNMT/CTranslate2/blob/v4.9.1/LICENSE) |
| SentencePiece 0.2.3 | [Apache-2.0](https://github.com/google/sentencepiece/blob/v0.2.3/LICENSE) |
| PySBD 0.3.4 | MIT，见随包许可 |
| NumPy 2.5.5 | BSD-3-Clause 等，见随包许可及轮子组件声明 |
| Pillow 13.0.0 | [HPND](https://github.com/python-pillow/Pillow/blob/13.0.0/LICENSE)，见随包许可及轮子组件声明 |
| PyYAML 6.0.4 | MIT，见随包许可 |
| CPython 3.12 与 Tcl/Tk 8.6 | 见随包许可和 [Tcl 许可](https://github.com/tcltk/tcl/blob/core-8-6-15/license.terms) |
| PyInstaller 6.22.3 | GPL 与打包例外，见随包许可 |
| Intel OpenMP、Microsoft C/C++ 运行库 | CTranslate2、SentencePiece 等 Windows wheel 及 Python 的二进制依赖。公开发布前需核对构建实际使用的 DLL 版本及再分发条款。参见 [Intel OpenMP 运行库](https://www.intel.com/content/www/us/en/docs/dpcpp-cpp-compiler/developer-guide-reference/2026-0/openmp-support-libraries.html)与 [Microsoft Visual C++ 分发说明](https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files)。 |

## 题库与应用源码

`bank.json` 来自本地真题及其中文译文导出包，包含五套共十篇、50 道题、译文和词库。现有资料未附这些材料的公开再分发授权。公开分发前应核实原文、试题、译文和词库各自的来源及授权，或采用可分发的替代题库。源导出包另有个人练习数据，现有打包脚本只使用 `bank.json`。参见 [中国教育考试网 CET 页面](https://cet.neea.edu.cn/)及[国家版权局《著作权法》](https://www.ncac.gov.cn/xxfb/flfg/flfg_532/202103/t20210309_50530.html)。

GitHub 的现有提交及 v0.1.0 Release 已包含相关题库。发布前的复核同时涉及历史版本。项目源码许可需要由权利人确定。
