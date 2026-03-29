---
name: generate-pcm-audio
description: 根据需求生成不同类型的 PCM 音频文件（正常/异常/不同格式）
---

# PCM 音频文件生成工作流

本 skill 通过调用独立的 Python 脚本，生成各种类型的 PCM 音频文件，支持正常音频、异常音频、不同格式参数、信号处理和批量生成。

## 脚本位置

`.kiro/skills/scripts/generate_pcm.py`

## 支持的音频类型

| 类型 | `--type` 值 | 说明 |
|------|-------------|------|
| 正弦波 | `sine` | 标准正弦波信号（默认） |
| 白噪声 | `white-noise` | 随机白噪声 |
| 粉红噪声 | `pink-noise` | 1/f 噪声，能量按频率倒数衰减，更接近自然环境噪声 |
| 频率扫描 | `sweep` | 从 20Hz 扫描到 8000Hz |
| 纯静音 | `silence` | 全零静音文件 |
| 模拟语音 | `speech-like` | 多正弦波叠加 + 包络调制 |
| 脉冲 | `impulse` | Dirac 脉冲信号，可通过 `--impulse-count` 控制数量 |
| 方波 | `square` | 指定频率的方波信号（sign(sin()) 实现） |
| 锯齿波 | `sawtooth` | 指定频率的锯齿波信号，线性上升后跳回 |

## 命令行参数

### 基础参数

| 参数 | 命令行选项 | 默认值 | 说明 |
|------|-----------|--------|------|
| 输出路径 | `-o` / `--output` | `output.pcm` | 输出文件路径（批量模式下为输出目录） |
| 采样率 | `-r` / `--sample-rate` | 16000 Hz | 常见值: 8000, 16000, 44100, 48000 |
| 位深度 | `-b` / `--bit-depth` | 16 bit | 可选: 8, 16, 24, 32 |
| 通道数 | `-c` / `--channels` | 1 (mono) | 多通道时各通道生成不同频率 |
| 字节序 | `--byte-order` | little | little-endian 或 big-endian |
| 编码格式 | `--encoding` | signed | signed / unsigned / float |
| 时长 | `-d` / `--duration` | 2.0 秒 | 音频时长 |

### 音频内容参数

| 参数 | 命令行选项 | 默认值 | 说明 |
|------|-----------|--------|------|
| 音频类型 | `--type` | `sine` | 见上方音频类型表 |
| 频率 | `--frequency` | 440 Hz | 正弦波/方波/锯齿波频率 |
| 振幅 | `--amplitude` | 0.8 | 振幅范围 0.0~1.0 |
| 脉冲数量 | `--impulse-count` | 1 | 脉冲信号的脉冲数量，均匀分布在时长内 |

### 问题注入参数（可组合使用）

| 参数 | 命令行选项 | 说明 |
|------|-----------|------|
| 削波 | `--add-clipping` | 注入削波，指定比例（如 0.05 = 5%） |
| 突变 | `--add-glitch` | 注入突变，指定数量 |
| 直流偏移 | `--add-dc-offset` | 注入直流偏移（0.0~1.0） |
| 头部静音 | `--add-leading-silence` | 头部静音时长（秒） |
| 尾部静音 | `--add-trailing-silence` | 尾部静音时长（秒） |
| 对齐错误 | `--add-misalignment` | 末尾添加额外字节数 |

### 信号处理参数（可组合使用）

| 参数 | 命令行选项 | 说明 |
|------|-----------|------|
| 噪声叠加 | `--add-noise` | 叠加白噪声，参数值为目标 SNR (dB)，如 `--add-noise 20` |
| Fade in | `--fade-in` | 淡入时长（秒），从 0 线性增长到 1 |
| Fade out | `--fade-out` | 淡出时长（秒），从 1 线性衰减到 0 |
| 周期性丢包 | `--add-dropout` | 格式: `interval_ms,duration_ms`，如 `--add-dropout 500,20` |
| 工频干扰 | `--add-hum` | 干扰幅度（0.0~1.0），叠加 50Hz 正弦波 |
| 工频频率 | `--hum-freq` | 工频干扰频率，默认 50Hz，可选 50 或 60 |

### 预设模板

| 预设 | `--preset` 值 | 说明 |
|------|--------------|------|
| 正常 | `good` | 440Hz 正弦波，无任何问题 |
| 异常 | `bad` | 包含削波+突变+直流偏移+对齐错误+头尾静音 |
| 静音 | `silent` | 全静音文件 |
| 削波 | `clipped` | 严重削波的音频 |
| 噪声 | `noisy` | 白噪声 |
| 扫频 | `sweep` | 20Hz~8000Hz 频率扫描 |
| 粉红噪声 | `pink` | 粉红噪声，振幅 0.8 |
| 脉冲 | `impulse` | 脉冲信号，5 个脉冲 |
| 丢包 | `dropout` | 正弦波 + 周期性丢包（每 500ms 丢 20ms） |
| 工频干扰 | `hum` | 正弦波 + 50Hz 工频干扰（幅度 0.05） |
| 综合测试 | `full-test` | 正弦波 + 所有问题注入 + fade + 噪声叠加 + 工频干扰 |

预设参数可以被其他命令行参数覆盖。

### 批量生成模式

| 参数 | 命令行选项 | 说明 |
|------|-----------|------|
| 批量生成 | `--batch` | 自动生成所有预设模板的文件（flag，无需值） |

批量模式下：
- `-o` 参数作为输出目录路径（默认当前目录）
- 输出文件名格式：`preset_{preset_name}.pcm`
- 生成完成后打印所有文件的汇总表

## 调用示例

```bash
# 最简用法 — 生成默认正弦波
python .kiro/skills/scripts/generate_pcm.py

# 使用预设模板
python .kiro/skills/scripts/generate_pcm.py -o test.pcm --preset good
python .kiro/skills/scripts/generate_pcm.py -o bad.pcm --preset bad

# 自定义参数
python .kiro/skills/scripts/generate_pcm.py -o sweep.pcm --type sweep -r 44100 -d 5.0

# 注入问题
python .kiro/skills/scripts/generate_pcm.py -o clipped.pcm --type sine --add-clipping 0.1 --add-dc-offset 0.05

# 多通道 24bit
python .kiro/skills/scripts/generate_pcm.py -o stereo.pcm -c 2 -b 24 -r 48000

# 预设 + 覆盖部分参数
python .kiro/skills/scripts/generate_pcm.py -o custom.pcm --preset bad -r 44100 -d 3.0

# 新增信号类型
python .kiro/skills/scripts/generate_pcm.py -o pink.pcm --type pink-noise -d 3.0
python .kiro/skills/scripts/generate_pcm.py -o impulse.pcm --type impulse --impulse-count 10
python .kiro/skills/scripts/generate_pcm.py -o square.pcm --type square --frequency 1000
python .kiro/skills/scripts/generate_pcm.py -o saw.pcm --type sawtooth --frequency 440

# 信号处理
python .kiro/skills/scripts/generate_pcm.py -o noisy_sine.pcm --type sine --add-noise 20
python .kiro/skills/scripts/generate_pcm.py -o faded.pcm --type sine --fade-in 0.5 --fade-out 0.5
python .kiro/skills/scripts/generate_pcm.py -o dropout.pcm --type sine --add-dropout 500,20
python .kiro/skills/scripts/generate_pcm.py -o hum.pcm --type sine --add-hum 0.05 --hum-freq 60

# 综合测试预设
python .kiro/skills/scripts/generate_pcm.py -o full.pcm --preset full-test

# 批量生成所有预设
python .kiro/skills/scripts/generate_pcm.py --batch -o output_dir/
```

## 预设场景说明

- **good**: 标准测试音频，440Hz 正弦波，振幅 0.8，无任何问题注入，适合作为基准参考
- **bad**: 综合异常音频，包含 5% 削波、3 处突变、0.05 直流偏移、0.5 秒头部静音、0.3 秒尾部静音、3 字节对齐错误
- **silent**: 全零静音文件，用于测试静音检测
- **clipped**: 振幅 0.99 + 20% 削波注入，用于测试削波检测
- **noisy**: 白噪声，振幅 0.8，用于测试噪声类音频的处理
- **sweep**: 20Hz~8000Hz 频率扫描，用于测试宽频响应
- **pink**: 粉红噪声，振幅 0.8，更接近自然环境噪声特征
- **impulse**: 5 个均匀分布的 Dirac 脉冲，用于测试脉冲响应
- **dropout**: 440Hz 正弦波 + 每 500ms 丢 20ms 的周期性丢包，模拟蓝牙传输丢包或缓冲区下溢
- **hum**: 440Hz 正弦波 + 50Hz 工频干扰（幅度 0.05），用于测试工频干扰检测
- **full-test**: 综合测试，440Hz 正弦波叠加所有问题注入（削波、突变、直流偏移、头尾静音、对齐错误）+ 信号处理（fade in/out、噪声叠加 20dB SNR、周期性丢包、50Hz 工频干扰）

## 配合 validate-pcm-audio 使用

生成和验证 skill 配合使用，可以快速构建测试闭环：

```bash
# 1. 生成异常音频
python .kiro/skills/scripts/generate_pcm.py -o test_bad.pcm --preset bad

# 2. 验证异常音频
python .kiro/skills/scripts/validate_pcm.py test_bad.pcm

# 3. 生成正常音频作为对照
python .kiro/skills/scripts/generate_pcm.py -o test_good.pcm --preset good

# 4. 验证正常音频
python .kiro/skills/scripts/validate_pcm.py test_good.pcm

# 5. 批量生成所有预设并逐一验证
python .kiro/skills/scripts/generate_pcm.py --batch -o test_output/
```

典型场景：
- 生成各种预设音频，用 validate 逐一检测，验证检测工具的准确性
- 通过问题注入参数精确控制异常类型，测试 validate 对特定问题的检出能力
- 生成不同格式参数（采样率、位深度、通道数）的音频，测试 validate 的格式兼容性
- 使用 `--add-dropout` 模拟蓝牙传输丢包，测试丢包检测能力
- 使用 `--add-hum` 注入工频干扰，测试工频干扰检测能力
- 使用 `--batch` 一键生成所有预设，快速构建完整测试集
