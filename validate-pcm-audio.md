---
name: validate-pcm-audio
description: 检测PCM音频文件是否正常的工作流
---

# PCM 音频文件验证工作流

本 skill 通过调用独立的 Python 脚本，全面检测 PCM 音频文件的完整性和质量。

主要功能包括：
- 文件完整性检查（静音、削波、突变、数据对齐）
- 音频统计分析（RMS、峰值、信噪比、直流偏移）
- 频谱分析（主要频率、有效带宽、工频干扰、频谱空洞）
- THD 谐波失真分析（基频检测、THD%、THD+N）
- A 加权分析（IEC 61672 标准，dBA 电平）
- 帧级别分析（能量突变、周期性静音）
- 格式检测（字节序、位深度、通道数）

## 脚本位置

`.kiro/skills/scripts/validate_pcm.py`

## 工作流步骤

### 1. 收集参数

在执行检测前，确认以下 PCM 参数。如果用户未提供，按优先级处理：
1. 尝试从文件名推断（如 `audio_16k_16bit_mono.pcm`）
2. 如果是 WAV 文件，脚本会自动从头部解析参数（`--auto-detect` 默认开启）
3. 主动询问用户
4. 使用默认值并在报告中注明

| 参数 | 命令行选项 | 默认值 | 说明 |
|------|-----------|--------|------|
| 采样率 | `-r` / `--sample-rate` | 16000 Hz | 常见值: 8000, 16000, 22050, 44100, 48000 |
| 位深度 | `-b` / `--bit-depth` | 16 bit | 可选: 8, 16, 24, 32 |
| 通道数 | `-c` / `--channels` | 1 (mono) | 1=单声道, 2=立体声 |
| 字节序 | `--byte-order` | little | little-endian 或 big-endian |
| 编码格式 | `--encoding` | signed | signed / unsigned / float |
| 输出格式 | `--format` | text | text / json / csv |
| WAV 自动识别 | `--auto-detect` / `--no-auto-detect` | 开启 | 自动检测 WAV 头部并提取参数 |
| 仅摘要 | `--summary-only` | 关闭 | 批量模式下只输出每个文件的一行摘要 |

### 2. 调用脚本

```bash
# 最简用法（全部使用默认参数）
python .kiro/skills/scripts/validate_pcm.py <file.pcm>

# 指定参数
python .kiro/skills/scripts/validate_pcm.py <file.pcm> -r 44100 -b 24 -c 2

# 完整参数
python .kiro/skills/scripts/validate_pcm.py <file.pcm> -r 48000 -b 16 -c 2 --byte-order little --encoding signed

# WAV 文件（自动识别头部，无需手动指定参数）
python .kiro/skills/scripts/validate_pcm.py audio.wav

# 关闭 WAV 自动识别（强制按裸 PCM 处理）
python .kiro/skills/scripts/validate_pcm.py audio.wav --no-auto-detect -r 44100 -b 16 -c 2

# JSON 输出（适合程序化处理）
python .kiro/skills/scripts/validate_pcm.py <file.pcm> --format json

# CSV 输出（适合批量汇总到表格）
python .kiro/skills/scripts/validate_pcm.py <file.pcm> --format csv

# 批量检测
python .kiro/skills/scripts/validate_pcm.py *.pcm
python .kiro/skills/scripts/validate_pcm.py file1.pcm file2.pcm file3.pcm

# 批量检测 + 仅摘要
python .kiro/skills/scripts/validate_pcm.py *.pcm --summary-only

# 批量检测 + JSON 输出（输出 JSON 数组）
python .kiro/skills/scripts/validate_pcm.py *.pcm --format json
```

退出码含义：
- `0` — 正常，未发现问题
- `1` — 严重异常（文件不存在、大小为 0、全静音等）
- `2` — 有警告（削波、突变、格式疑似配置错误等）
- 批量模式下返回所有文件中最严重的退出码

### 3. 解读报告

脚本输出结构化报告，包含以下部分：

#### 📁 文件信息
文件路径、大小、检测时间。如果是 WAV 文件会标注"自动识别为 WAV 文件，已跳过头部"。

#### 🎵 PCM 参数
本次检测使用的采样率、位深度、通道数、字节序、编码格式。WAV 文件会标注参数来源于头部自动解析。

#### ⏱ 时长信息
- **计算时长**: 根据文件大小和 PCM 参数推算
- **数据对齐**: 文件大小是否能被 `(位深度/8) × 通道数` 整除。不整除说明数据可能被截断

#### � 音频统计
- **RMS (dB)**: 均方根值，反映整体响度。语音通常在 -30 ~ -10 dB
- **峰值 (dB)**: 最大采样值。接近 0 dB 说明接近满量程
- **峰值因数 (dB)**: 峰值与 RMS 之比，反映动态范围。语音通常 10~20 dB
- **直流偏移 (%)**: 采样均值偏离零点的程度。超过 1% 需关注
- **零交叉率 (Hz)**: 信号过零频率，可辅助判断采样率是否合理
- **信噪比 SNR (dB)**: 基于信号段和静音段的 RMS 比值估算。语音通常 > 20 dB 为可接受，> 40 dB 为优秀。如果没有静音段，会用最低能量帧估算底噪

#### 🔍 完整性检查
- **全静音**: 所有采样值是否为 0
- **头部/尾部静音**: 开头和结尾的连续静音时长
- **削波**: 采样值频繁触及最大/最小值的比例。超过 0.1% 视为有削波
- **突变**: 相邻采样跳变超过 80% 动态范围的次数

#### 📈 频谱分析（需要 numpy）
- **主要频率分量**: 前 5 个能量最高的频率及其幅度 (dB)
- **有效带宽 (-3dB)**: 信号能量集中的频率范围
- **工频干扰**: 检测 50Hz/60Hz 附近（±5Hz）是否有高于底噪 20dB 的峰值。如有，建议使用陷波滤波器去除
- **频谱空洞**: 连续 200Hz 以上的频段能量异常低，可能是编解码或传输丢失

#### 🎼 谐波失真 (THD)（需要 numpy）
- **基频**: 自动检测的基频频率 (Hz) 和幅度 (dB)
- **THD**: 总谐波失真百分比 (%) 和 dB 值。超过 1% 视为较高
- **THD+N**: 总谐波失真加噪声，反映信号中所有非基频成分的总量
- **谐波分量**: 2~10 次谐波的频率 (Hz) 和幅度 (dB)

> 注意: 仅对有明确基频的信号有效（如正弦波），噪声类信号（白噪声、粉红噪声等）会自动跳过

#### 🔊 A 加权分析（需要 numpy）
- **A 加权 RMS (dBA)**: 按人耳灵敏度加权后的 RMS 电平，更接近人耳感知的响度
- **未加权 RMS (dB)**: 原始 RMS 电平
- **A 加权修正 (dB)**: 加权前后的差值，反映频率分布对感知响度的影响

> 注意: 基于 IEC 61672 标准，低频和高频信号会被衰减

#### 🔬 帧级别分析
- **帧参数**: 帧长度（默认 20ms）和总帧数
- **活跃帧比例**: 有信号的帧占总帧数的比例。纯语音通常 40%~80%
- **帧能量范围**: 所有帧的 RMS 最小值、最大值和均值
- **能量突变**: 相邻帧能量差超过 20dB 的位置，可能是拼接不连续或采集异常
- **周期性静音**: 静音帧以固定间隔出现，可能是缓冲区溢出或网络丢包

#### ⚙️ 格式检测
- **字节序**: 分别以 LE/BE 解析并比较 RMS，异常高的一方可能是错误的字节序
- **位深度**: 16bit 数据若所有值都在 8bit 范围内，可能实际是 8bit
- **通道**: 多通道数据若各通道完全相同，可能实际是单声道

#### 📋 综合评估
汇总所有问题和建议。状态分为 ✅ 正常 / ⚠️ 有警告 / ❌ 异常。

### 4. JSON 输出结构

使用 `--format json` 时，输出结构化 JSON，包含所有检测结果：

```json
{
  "file": "test.pcm",
  "params": {"sample_rate": 16000, "bit_depth": 16, ...},
  "basics": {"file_size_bytes": 73601, "duration_seconds": 2.3, ...},
  "integrity": {"is_all_silence": false, "has_clipping": true, ...},
  "statistics": {"rms_db": -8.24, "peak_db": 0.0, "snr_db": 35.2, ...},
  "spectrum": {"dominant_frequencies": [...], "has_power_line_noise": false, ...},
  "thd": {"fundamental_hz": 440.0, "fundamental_db": -3.01, "thd_percent": 0.05, "thd_db": -66.02, "thd_n_percent": 0.08, "harmonics": [...]},
  "a_weight": {"rms_dba": -10.5, "rms_db_unweighted": -8.24, "a_weight_correction_db": -2.26},
  "snr": {"snr_db": 35.2, "signal_rms": 0.38, "noise_rms": 0.006, ...},
  "frames": {"total_frames": 115, "active_ratio": 0.65, ...},
  "format_issues": {...},
  "overall": {"status": "warning", "issues": [...], "suggestions": [...]}
}
```

批量模式下 JSON 输出为数组，每个元素对应一个文件。

## 注意事项

- 脚本优先使用 numpy，不可用时自动回退到纯 Python 实现（频谱分析和格式检测部分除外）
- 频谱分析（FFT）仅在 numpy 可用时执行，不可用时自动跳过
- THD 分析和 A 加权分析仅在 numpy 可用时执行
- THD 分析对噪声类信号（白噪声、粉红噪声等）可能无法检测到明确基频，会自动跳过
- 帧级别分析在 numpy 不可用时使用纯 Python 实现，功能完整但大文件性能较慢
- 大文件（>100MB）自动启用分块读取，避免内存溢出
- 24bit PCM 通过手动字节拼接处理，numpy 不直接支持该位深度
- WAV 文件自动识别默认开启，会解析 RIFF/WAVE 头部获取参数并跳过到 data chunk
- WAV 自动识别会根据实际 data chunk 位置确定偏移，不硬编码 44 字节
- 如需强制按裸 PCM 处理 WAV 文件，使用 `--no-auto-detect`
- 批量模式下每个文件独立检测，退出码取最严重的
- `--summary-only` 仅在 text 格式下生效，JSON/CSV 格式始终输出完整数据
- 报告输出后，主动询问用户是否需要进一步分析或处理
