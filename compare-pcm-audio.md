---
name: compare-pcm-audio
description: 对比两个PCM音频文件的差异
---

# PCM 音频文件对比分析工作流

本 skill 通过调用独立的 Python 脚本，对比两个 PCM 音频文件的差异，用于评估音频处理前后的质量变化。

## 脚本位置

`.kiro/skills/scripts/compare_pcm.py`

## 工作流步骤

### 1. 收集参数

在执行对比前，确认以下 PCM 参数。两个文件应使用相同的 PCM 参数：
1. 如果是 WAV 文件，脚本会自动从头部解析参数（`--auto-detect` 默认开启）
2. 尝试从文件名推断参数
3. 主动询问用户
4. 使用默认值并在报告中注明

| 参数 | 命令行选项 | 默认值 | 说明 |
|------|-----------|--------|------|
| 文件 A | 位置参数 1 | (必填) | 第一个 PCM/WAV 文件路径 |
| 文件 B | 位置参数 2 | (必填) | 第二个 PCM/WAV 文件路径 |
| 采样率 | `-r` / `--sample-rate` | 16000 Hz | 常见值: 8000, 16000, 22050, 44100, 48000 |
| 位深度 | `-b` / `--bit-depth` | 16 bit | 可选: 8, 16, 24, 32 |
| 通道数 | `-c` / `--channels` | 1 (mono) | 1=单声道, 2=立体声 |
| 字节序 | `--byte-order` | little | little-endian 或 big-endian |
| 编码格式 | `--encoding` | signed | signed / unsigned / float |
| 输出格式 | `--format` | text | text / json |
| WAV 自动识别 | `--auto-detect` / `--no-auto-detect` | 开启 | 自动检测 WAV 头部 |

### 2. 调用脚本

```bash
# 最简用法
python .kiro/skills/scripts/compare_pcm.py file_a.pcm file_b.pcm

# 指定参数
python .kiro/skills/scripts/compare_pcm.py a.pcm b.pcm -r 44100 -b 24 -c 2

# WAV 文件（自动识别头部）
python .kiro/skills/scripts/compare_pcm.py a.wav b.wav

# JSON 输出
python .kiro/skills/scripts/compare_pcm.py a.pcm b.pcm --format json

# 关闭 WAV 自动识别
python .kiro/skills/scripts/compare_pcm.py a.wav b.wav --no-auto-detect -r 44100
```

退出码含义：
- `0` — 两个文件完全相同（相似度 100）
- `1` — 两个文件存在差异

### 3. 解读报告

脚本输出结构化对比报告，包含以下部分：

#### 📁 文件信息
两个文件的路径、格式类型、分析时间。

#### 🎵 PCM 参数
本次对比使用的采样率、位深度、通道数、字节序、编码格式。

#### 📏 基本参数对比
- **数据大小**: 两个文件的音频数据字节数是否一致
- **时长**: 两个文件的计算时长是否一致

#### 🔬 逐采样差值分析
- **差值 RMS (dB)**: 差值信号的均方根值，越低越相似
- **差值峰值 (dB)**: 差值信号的最大绝对值
- **最大差异位置**: 差异最大的采样点的时间戳和两个文件的值
- **完全相同采样比例**: 逐采样完全一致的百分比

#### 📊 相关性分析
- **皮尔逊相关系数**: 越接近 1 越相似，0 表示无关，-1 表示完全反相
- **互相关峰值位置**: 检测两个信号之间的时间偏移（毫秒）

#### 📈 频谱差异（需要 numpy）
- **频谱差异 RMS**: 两个文件功率谱密度差异的 RMS（dB）
- **最大差异频率**: 差异最大的频率点
- **频段差异**: 低频/中频/高频各频段的差异

#### 📊 统计对比
- **RMS 差异**: 两个文件 RMS 的差值（dB）
- **峰值差异**: 两个文件峰值的差值（dB）
- **直流偏移差异**: 两个文件直流偏移的差异百分比

#### 🏆 相似度评分
- **综合评分 (0~100)**: 100 = 完全相同，0 = 完全不同
- **评分明细**: 采样一致性(30%)、相关性(30%)、频谱相似(20%)、统计相似(20%)
- **可视化进度条**: 直观展示相似度

评分参考：
| 评分范围 | 含义 | 典型场景 |
|---------|------|---------|
| 100 | 完全相同 | 同一文件的副本 |
| 90~99 | 极高相似 | 轻微的量化噪声差异 |
| 70~89 | 较为相似 | 轻度处理（如轻微增益调整） |
| 50~69 | 中等差异 | 明显的音频处理（如压缩、滤波） |
| 0~49 | 差异显著 | 不同内容或严重失真 |

### 4. JSON 输出结构

使用 `--format json` 时，输出结构化 JSON：

```json
{
  "file_a": "a.pcm",
  "file_b": "b.pcm",
  "params": {"sample_rate": 16000, "bit_depth": 16, ...},
  "basics": {"data_size_match": true, "duration_match": true, ...},
  "samples": {"diff_rms_db": -96.33, "identical_ratio": 100.0, ...},
  "correlation": {"pearson_correlation": 1.0, "cross_corr_lag_ms": 0.0, ...},
  "spectrum": {"spectrum_diff_rms_db": 0.0, ...},
  "statistics": {"rms_diff_db": 0.0, "peak_diff_db": 0.0, ...},
  "similarity": {"score": 100.0, "details": {...}}
}
```

## 典型使用场景

### 处理前后对比
```bash
# 对比原始音频和处理后的音频
python .kiro/skills/scripts/compare_pcm.py original.pcm processed.pcm
```

### 不同编码器对比
```bash
# 对比两个编码器的输出
python .kiro/skills/scripts/compare_pcm.py encoder_a_output.pcm encoder_b_output.pcm
```

### 传输前后对比
```bash
# 对比传输前后的音频，检测传输损失
python .kiro/skills/scripts/compare_pcm.py before_transfer.pcm after_transfer.pcm
```

### 配合 generate-pcm-audio 使用
```bash
# 生成两个相同参数的文件进行对比
python .kiro/skills/scripts/generate_pcm.py -o a.pcm --preset good
python .kiro/skills/scripts/generate_pcm.py -o b.pcm --preset good
python .kiro/skills/scripts/compare_pcm.py a.pcm b.pcm

# 对比正常和异常音频
python .kiro/skills/scripts/generate_pcm.py -o good.pcm --preset good
python .kiro/skills/scripts/generate_pcm.py -o bad.pcm --preset bad
python .kiro/skills/scripts/compare_pcm.py good.pcm bad.pcm
```

## 注意事项

- 脚本优先使用 numpy，不可用时自动回退到纯 Python 实现（频谱分析除外）
- 频谱差异分析仅在 numpy 可用时执行
- 互相关分析限制搜索范围为 ±100ms，避免大文件性能问题
- 两个文件长度不同时，按较短的文件长度进行对比
- WAV 文件自动识别默认开启，参数以文件 A 的 WAV 头部为准
- 相似度评分为综合指标，具体分析应结合各项详细数据判断
- 报告输出后，主动询问用户是否需要进一步分析或处理
