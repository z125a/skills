---
name: pcm-audio-workflow
description: PCM 音频工具链工作流编排 — 串联检测、生成、对比、可视化完成完整音频分析任务
inclusion: manual
---

# PCM 音频工具链工作流编排

## 概述

这是一个编排层，将 5 个独立的 PCM 音频工具串联为完整的工作流。
编排脚本 `pcm_pipeline.py` 本身不做任何音频处理，仅通过 subprocess 调用底层工具，
根据中间结果的 JSON 输出进行条件分支，自动决定下一步操作。

### 工具关系图

```
pcm_pipeline.py (编排层)
  ├── diagnose 工作流
  │   ├── validate_pcm.py → 检测问题
  │   └── visualize_pcm.py → 针对性可视化
  ├── codec-eval 工作流
  │   ├── validate_pcm.py → 检测两个文件
  │   ├── compare_pcm.py → 对比分析
  │   └── visualize_pcm.py → 对比可视化
  ├── test-suite 工作流
  │   ├── generate_pcm.py → 批量生成
  │   ├── validate_pcm.py → 逐一验证
  │   ├── compare_pcm.py → 基准对比
  │   └── visualize_pcm.py → 关键文件可视化
  └── regression 工作流
      ├── pcm_selftest.py → 全量测试
      ├── validate_pcm.py → 失败项诊断
      └── visualize_pcm.py → 失败项可视化
```

### 底层工具一览

| 工具 | 功能 | JSON 输出 |
|------|------|-----------|
| `validate_pcm.py` | 文件完整性 + 音频质量检测 | `--format json` |
| `compare_pcm.py` | 两个文件对比分析 + 相似度评分 | `--format json` |
| `generate_pcm.py` | 生成各类测试音频 | 无 JSON（文件输出） |
| `visualize_pcm.py` | 波形/频谱/语谱/能量图 | 无 JSON（PNG 输出） |
| `pcm_selftest.py` | 工具链自动化测试 | `--format json` |

所有 6 个 `.py` 文件位于同一目录 `.kiro/skills/scripts/`。

---

## 工作流详解

### 1. diagnose — 音频质量诊断

**适用场景：**
- 收到一个或多个 PCM/WAV 文件，需要快速了解音频质量
- 排查音频采集、传输、存储过程中的问题
- 生成质量报告用于问题定位

**输入/输出：**
- 输入：一个或多个 PCM/WAV 文件路径
- 输出：报告目录，包含 JSON 检测结果 + PNG 图表 + summary.txt

**执行步骤：**

```
1. 对每个文件运行 validate_pcm.py --format json
   │
2. 解析 JSON，提取 overall.issues 和 overall.severity
   │
3. 根据问题类型决定可视化 ← 条件分支（见下方决策逻辑）
   │
4. 运行 visualize_pcm.py 生成对应图表
   │
5. 汇总所有结果，生成 summary.txt
```

**命令示例：**

```bash
# 诊断单个文件
python pcm_pipeline.py diagnose audio.pcm

# 诊断多个文件，指定参数
python pcm_pipeline.py diagnose file1.pcm file2.wav -r 44100 -b 24

# 指定输出目录，详细模式
python pcm_pipeline.py diagnose *.pcm -o reports/ --verbose
```

---

### 2. codec-eval — 编解码器评估

**适用场景：**
- 评估音频编解码器（如 Opus, AAC, G.711）的质量损失
- 对比处理前后的音频差异
- 生成编解码器质量评估报告

**输入/输出：**
- 输入：`--reference`（原始文件）+ `--processed`（处理后文件）
- 输出：报告目录，包含验证结果 + 对比结果 + 对比图 + summary.txt

**执行步骤：**

```
1. validate_pcm.py 验证参考文件
   │
2. validate_pcm.py 验证处理后文件
   │
3. compare_pcm.py 对比两个文件 → 相似度评分、频段差异
   │
4. visualize_pcm.py --compare 生成对比图
   │
5. 汇总结果，生成 summary.txt
```

**命令示例：**

```bash
# 基本用法
python pcm_pipeline.py codec-eval --reference original.pcm --processed encoded.pcm

# 指定格式参数
python pcm_pipeline.py codec-eval --reference orig.wav --processed out.wav -r 48000 -b 24 -c 2

# 指定输出目录
python pcm_pipeline.py codec-eval --reference a.pcm --processed b.pcm -o eval_report/
```

---

### 3. test-suite — 测试音频构建

**适用场景：**
- 为音频处理模块准备完整的测试数据集
- 需要覆盖正常、异常、边界等多种场景的测试音频
- 建立测试基准线

**输入/输出：**
- 输入：`--output-dir`（输出目录）
- 输出：PCM 文件 + 验证结果 + 对比结果 + 关键文件图表 + summary.txt

**执行步骤：**

```
1. generate_pcm.py --batch → 批量生成所有预设文件
   │
2. 对每个生成的文件运行 validate_pcm.py --format json
   │
3. compare_pcm.py 对比 good vs bad → 建立基准差异
   │
4. visualize_pcm.py 可视化关键文件（good, bad, sweep）
   │
5. 汇总结果，生成 summary.txt
```

**命令示例：**

```bash
# 基本用法
python pcm_pipeline.py test-suite

# 指定输出目录
python pcm_pipeline.py test-suite -o test_data/

# 详细模式
python pcm_pipeline.py test-suite -o test_data/ --verbose
```

---

### 4. regression — 回归测试

**适用场景：**
- 修改工具链代码后验证功能是否正常
- CI/CD 流水线中的自动化回归测试
- 快速确认工具链整体健康状态

**输入/输出：**
- 输入：无额外参数
- 输出：selftest 结果 + 失败项诊断图表 + summary.txt

**执行步骤：**

```
1. pcm_selftest.py --format json --keep-files → 全量测试
   │
2. 解析 JSON 结果，检查是否有失败项
   │
   ├── 全部通过 → 生成通过报告
   │
   └── 有失败 → 对每个失败项：
       ├── 提取预设名（如 validate_bad → bad）
       ├── validate_pcm.py 诊断对应 PCM 文件
       └── visualize_pcm.py 生成诊断图表
   │
3. 汇总结果，生成 summary.txt
```

**命令示例：**

```bash
# 基本用法
python pcm_pipeline.py regression

# 指定输出目录
python pcm_pipeline.py regression -o regression_reports/

# 详细模式
python pcm_pipeline.py regression --verbose
```

---

## 条件分支决策逻辑

diagnose 工作流的核心是根据 `validate_pcm.py` 检测到的问题类型，
自动选择最有诊断价值的可视化图表：

| 检测到的问题 | 触发的可视化 | 原因 |
|-------------|-------------|------|
| 削波 (clipping) | waveform | 波形图可直观看到削波平顶 |
| 突变 (glitch) | waveform | 波形图可看到异常跳变 |
| 工频干扰 (power line noise) | spectrum + spectrogram | 频谱图可看到 50/60Hz 尖峰 |
| 频谱空洞 (spectral holes) | spectrum + spectrogram | 频谱图可看到异常低能量频段 |
| 能量突变 (energy jumps) | energy | 帧能量图可看到突然的能量变化 |
| 周期性静音 (periodic silence) | energy | 帧能量图可看到周期性低能量 |
| 高 THD (harmonic distortion) | spectrum | 频谱图可看到谐波分量 |
| 无特定问题 | all (全部 4 种) | 提供完整概览 |

关键词匹配在 `decide_visualizations()` 函数中实现，
同时支持中文和英文关键词以兼容不同版本的 validate 输出。

---

## 公共参数

所有工作流共享以下参数：

```
-o, --output-dir    输出目录 (default: pcm_pipeline_output)
-r, --sample-rate   采样率 (default: 16000)
-b, --bit-depth     位深度 (default: 16)
-c, --channels      通道数 (default: 1)
--verbose           详细输出
```

---

## 退出码

| 退出码 | 含义 |
|--------|------|
| 0 | 全部正常（无问题 / 测试全部通过 / 完全相同） |
| 1 | 发现问题（有质量问题 / 有差异 / 有测试失败） |
| 2 | 工具执行错误（脚本缺失 / 输出解析失败 / 参数错误） |

---

## matplotlib 依赖

可视化步骤依赖 matplotlib。如果未安装：
- 所有可视化步骤会被优雅跳过
- 报告中会注明 "matplotlib 不可用"
- 其他步骤（检测、对比、生成）不受影响

安装：`pip install matplotlib numpy`

---

## 扩展自定义工作流

要添加新的工作流，按以下步骤操作：

1. 在 `pcm_pipeline.py` 中添加 `workflow_xxx(args)` 函数
2. 在 `build_parser()` 中添加对应的 subparser
3. 在 `main()` 的 `workflow_map` 中注册
4. 函数返回退出码：0 = 正常, 1 = 有问题, 2 = 错误

工作流函数模板：

```python
def workflow_xxx(args):
    """自定义工作流。"""
    output_dir = make_output_dir(args.output_dir, "xxx")
    summary_lines = [...]

    # 调用底层工具
    cmd = [sys.executable, VALIDATE_SCRIPT, ...]
    exit_code, stdout, stderr = run_command(cmd, args.verbose)
    result = parse_json_output(stdout)

    # 条件分支
    if result and result.get("some_condition"):
        # 执行额外步骤
        pass

    # 生成报告
    write_summary(output_dir, summary_lines)
    return 0
```

关键原则：
- 只做编排，不做音频处理
- 通过 subprocess 调用底层工具
- 解析 JSON 输出进行条件判断
- 每个工作流创建独立的带时间戳子目录
- 最终生成 summary.txt 汇总
