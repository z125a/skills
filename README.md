# 🎵 PCM 音频工具链 (PCM Audio Toolkit)

一套完整的 PCM 音频文件检测、生成、对比、可视化工具链。

## ✨ 功能概览

| 工具 | 说明 |
|------|------|
| **validate** | 全面检测 PCM 文件质量（静音/削波/突变/频谱/THD/A加权/SNR/帧分析） |
| **generate** | 生成各类测试音频（9种信号类型、11种预设、问题注入、信号处理） |
| **compare** | 对比两个音频文件（逐采样/相关性/频谱/相似度评分） |
| **visualize** | 可视化图表（波形/频谱/语谱图/能量图/对比模式） |
| **selftest** | 自动化测试套件（24个测试用例） |
| **pipeline** | 工作流编排（音频诊断/编解码器评估/测试构建/回归测试） |
| **common** | 共享模块（WAV 解析、PCM 读取） |

## 📁 目录结构

```
├── scripts/                 # Python CLI 工具（独立可用）
│   ├── pcm_common.py        # 共享模块
│   ├── validate_pcm.py      # 音频检测
│   ├── generate_pcm.py      # 音频生成
│   ├── compare_pcm.py       # 音频对比
│   ├── visualize_pcm.py     # 音频可视化
│   ├── pcm_selftest.py      # 自动化测试
│   └── pcm_pipeline.py      # 工作流编排
├── docs/                    # AI Agent 工作流文档
│   ├── validate-pcm-audio.md
│   ├── generate-pcm-audio.md
│   ├── compare-pcm-audio.md
│   ├── visualize-pcm-audio.md
│   ├── pcm-selftest.md
│   └── pcm-audio-workflow.md
└── README.md
```

## 🚀 快速开始

**检测音频质量：**
```bash
python scripts/validate_pcm.py audio.pcm -r 16000 -b 16 -c 1
python scripts/validate_pcm.py audio.wav   # WAV 文件自动识别参数
```

**生成测试音频：**
```bash
python scripts/generate_pcm.py -o test.pcm --preset good
python scripts/generate_pcm.py -o tone.pcm --type sine --frequency 1000 -d 3
```

**对比两个音频：**
```bash
python scripts/compare_pcm.py original.pcm processed.pcm -r 16000 -b 16
```

**可视化分析：**
```bash
python scripts/visualize_pcm.py audio.pcm --plot waveform -o waveform.png
python scripts/visualize_pcm.py audio.pcm --plot spectrogram -o spec.png
```

**运行自动化测试：**
```bash
python scripts/pcm_selftest.py
```

所有脚本均支持 `--help` 查看完整参数说明。

## 🔄 工作流编排

除了单独使用各工具，还可以通过 `pcm_pipeline.py` 将多个工具串联为完整的工作流：

**音频质量诊断** — 自动检测问题并生成针对性可视化：
```bash
python scripts/pcm_pipeline.py diagnose audio.pcm -o reports/
```

**编解码器评估** — 对比原始和处理后的音频：
```bash
python scripts/pcm_pipeline.py codec-eval --reference orig.pcm --processed encoded.pcm
```

**测试音频构建** — 批量生成 + 验证 + 对比 + 可视化：
```bash
python scripts/pcm_pipeline.py test-suite -o test_data/
```

**回归测试** — 全量 selftest + 失败项自动诊断：
```bash
python scripts/pcm_pipeline.py regression
```

工作流会根据中间结果自动决定下一步操作（如检测到削波自动生成波形图，检测到频谱异常自动生成语谱图）。

## 📦 依赖

- Python 3.6+
- numpy（推荐，部分功能可纯 Python 回退）
- matplotlib（仅 visualize 需要）

```bash
pip install numpy matplotlib
```

## 🔧 两种使用方式

### 直接使用（任何环境）

Clone 后直接运行，无需任何额外配置：

```bash
cd scripts
python validate_pcm.py --help
python generate_pcm.py --help
```

所有脚本都是独立 CLI 工具，自带 argparse 参数解析，不依赖任何 IDE 或 AI 环境。

### AI Agent 集成

`docs/` 目录下的 `.md` 文件是 AI Agent 工作流指南，描述了每个工具的参数、用法、输出格式和典型场景，AI 可以据此自动调用。

适用于多种 AI 编程助手环境：

- **Kiro**: 复制到 `.kiro/skills/` 和 `.kiro/skills/scripts/`
- **Cursor**: 作为 Rules 或 Docs 引用
- **Windsurf**: 作为 Rules 引用
- **GitHub Copilot**: 作为 workspace instructions
- 其他支持自定义指令的 AI 助手均可使用

## 🎛️ 支持格式

| 参数 | 支持范围 |
|------|----------|
| 采样率 | 8000 / 16000 / 22050 / 44100 / 48000 Hz |
| 位深度 | 8 / 16 / 24 / 32 bit |
| 通道 | 单声道 / 立体声 / 多通道 |
| 编码 | signed / unsigned / float |
| 字节序 | little-endian / big-endian |
| WAV | 自动识别文件头参数 |

## 📄 License

MIT
