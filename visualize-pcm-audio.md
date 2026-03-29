---
name: visualize-pcm-audio
description: 生成PCM音频文件的可视化图表（波形图、频谱图、语谱图、能量图）
---

# PCM 音频可视化工作流

本 skill 通过调用独立的 Python 脚本，为 PCM 音频文件生成可视化图表，支持波形图、频谱图、语谱图、能量图及对比模式。

## 脚本位置

`.kiro/skills/scripts/visualize_pcm.py`

## 依赖说明

本工具需要以下 Python 库：
- **matplotlib** — 图表渲染（必需）
- **numpy** — FFT、STFT 等数值计算（必需）

安装：`pip install matplotlib numpy`

## 命令行参数

| 参数 | 命令行选项 | 默认值 | 说明 |
|------|-----------|--------|------|
| 输入文件 | 位置参数 | (必填) | PCM/WAV 文件路径 |
| 输出路径 | `-o` / `--output` | 无（弹出窗口） | 输出图片路径，不指定则弹出交互窗口 |
| 采样率 | `-r` / `--sample-rate` | 16000 Hz | 常见值: 8000, 16000, 44100, 48000 |
| 位深度 | `-b` / `--bit-depth` | 16 bit | 可选: 8, 16, 24, 32 |
| 通道数 | `-c` / `--channels` | 1 (mono) | 多通道自动混缩为 mono |
| 字节序 | `--byte-order` | little | little-endian 或 big-endian |
| 编码格式 | `--encoding` | signed | signed / unsigned / float |
| 图表类型 | `--plot` | all | waveform / spectrum / spectrogram / energy / all |
| 对比文件 | `--compare` | 无 | 第二个文件路径，启用对比模式 |
| WAV 自动识别 | `--auto-detect` / `--no-auto-detect` | 开启 | 自动检测 WAV 头部 |
| DPI | `--dpi` | 150 | 输出图片分辨率 |
| 图表尺寸 | `--figsize` | "12,8" | 图表尺寸（英寸），格式 "宽,高" |
| 自定义标题 | `--title` | 文件名 | 自定义图表标题 |

## 图表类型说明

| 类型 | `--plot` 值 | 说明 |
|------|------------|------|
| 波形图 | `waveform` | 时域波形，横轴为时间（秒），纵轴为振幅 |
| 频谱图 | `spectrum` | FFT 功率谱密度（dB），横轴为频率（Hz） |
| 语谱图 | `spectrogram` | STFT 时频分析，Hanning 窗 + 50% 重叠，颜色表示功率 |
| 帧能量图 | `energy` | 20ms 帧级别 RMS 能量（dB），颜色映射柱状图 |
| 全部 | `all` | 以上 4 种图表在 2×2 网格中同时展示 |
| 对比模式 | `--compare` | 两个文件的波形 + 频谱上下并排对比 |

## 调用示例

```bash
# 全部图表（默认），保存为图片
python .kiro/skills/scripts/visualize_pcm.py audio.pcm -o output.png

# 单独绘制波形图
python .kiro/skills/scripts/visualize_pcm.py audio.pcm --plot waveform -o waveform.png

# 单独绘制语谱图
python .kiro/skills/scripts/visualize_pcm.py audio.pcm --plot spectrogram -o spec.png

# 对比两个文件
python .kiro/skills/scripts/visualize_pcm.py a.pcm --compare b.pcm -o compare.png

# 弹出交互窗口（不指定 -o）
python .kiro/skills/scripts/visualize_pcm.py audio.pcm --plot waveform

# WAV 文件（自动识别头部）
python .kiro/skills/scripts/visualize_pcm.py audio.wav -o output.png

# 自定义参数
python .kiro/skills/scripts/visualize_pcm.py audio.pcm -r 44100 -b 24 -c 2 -o output.png

# 高分辨率大图
python .kiro/skills/scripts/visualize_pcm.py audio.pcm --dpi 300 --figsize "16,10" -o hires.png

# 自定义标题
python .kiro/skills/scripts/visualize_pcm.py audio.pcm --title "测试音频分析" -o output.png
```

## 典型使用场景

### 快速查看音频内容
```bash
python .kiro/skills/scripts/visualize_pcm.py audio.pcm -o overview.png
```

### 诊断音频问题
```bash
# 先验证，再可视化定位问题
python .kiro/skills/scripts/validate_pcm.py audio.pcm
python .kiro/skills/scripts/visualize_pcm.py audio.pcm --plot energy -o energy.png
```

### 生成 → 可视化闭环
```bash
# 生成测试音频并可视化
python .kiro/skills/scripts/generate_pcm.py -o test.pcm --preset sweep
python .kiro/skills/scripts/visualize_pcm.py test.pcm -o sweep_visual.png
```

### 处理前后对比
```bash
python .kiro/skills/scripts/visualize_pcm.py original.pcm --compare processed.pcm -o diff.png
```

## 注意事项

- 中文标签依赖系统字体，脚本会自动尝试 SimHei、Microsoft YaHei 等字体，找不到时中文可能显示为方块
- 不指定 `-o` 时弹出 matplotlib 交互窗口，需要图形界面环境（如 X11）
- 语谱图使用 512 点 Hanning 窗 + 50% 重叠，适合大多数语音/音频场景
- 帧能量图使用 20ms 帧长，与语音处理常用帧长一致
- 数据通过 `pcm_common.read_pcm_data` 读取，与其他 PCM skill 行为一致
