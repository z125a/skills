---
name: pcm-selftest
description: PCM音频工具链自动化测试套件
---

# PCM 工具链自动化测试套件

本 skill 通过调用独立的 Python 脚本，串联 生成→检测→对比 三个环节，自动化验证 PCM 音频工具链的正确性。

## 脚本位置

`.kiro/skills/scripts/pcm_selftest.py`

## 依赖关系

本测试套件依赖以下三个脚本（均位于同一目录下）：

| 脚本 | 对应 Skill | 用途 |
|------|-----------|------|
| `generate_pcm.py` | generate-pcm-audio | 生成测试 PCM 文件 |
| `validate_pcm.py` | validate-pcm-audio | 检测 PCM 文件质量 |
| `compare_pcm.py` | compare-pcm-audio | 对比两个 PCM 文件 |

## 命令行参数

| 参数 | 命令行选项 | 默认值 | 说明 |
|------|-----------|--------|------|
| 输出目录 | `-o` / `--output-dir` | `pcm_selftest_output` | 测试文件输出目录 |
| 保留文件 | `--keep-files` | 关闭 | 测试完成后保留生成的文件 |
| 详细输出 | `--verbose` | 关闭 | 显示子进程的详细输出 |
| 输出格式 | `--format` | text | text / json |

## 调用示例

```bash
# 最简用法 — 运行全部测试，完成后自动清理
python .kiro/skills/scripts/pcm_selftest.py

# 保留测试文件以便手动检查
python .kiro/skills/scripts/pcm_selftest.py --keep-files

# 指定输出目录 + 详细模式
python .kiro/skills/scripts/pcm_selftest.py -o test_output/ --verbose

# JSON 格式输出（适合程序化处理）
python .kiro/skills/scripts/pcm_selftest.py --format json

# 保留文件 + 详细 + JSON
python .kiro/skills/scripts/pcm_selftest.py -o test_output/ --keep-files --verbose --format json
```

退出码含义：
- `0` — 所有测试通过
- `1` — 有测试失败

## 测试用例说明

### 阶段 1: 生成测试文件

自动调用 `generate_pcm.py` 生成所有预设模板的 PCM 文件：

| 预设 | 说明 |
|------|------|
| good | 正常 440Hz 正弦波 |
| bad | 包含削波+突变+直流偏移+对齐错误 |
| silent | 全静音文件 |
| clipped | 严重削波音频 |
| noisy | 白噪声 |
| sweep | 频率扫描 |
| pink | 粉红噪声 |
| impulse | 脉冲信号 |
| dropout | 周期性丢包 |
| hum | 工频干扰 |
| full-test | 综合测试（所有问题注入） |

### 阶段 2: 验证检测结果

对每个生成的文件调用 `validate_pcm.py`，验证：

| 预设 | 预期退出码 | 预期检测到的问题 |
|------|-----------|----------------|
| good | 0 | 无 |
| bad | 2 | 削波、突变、直流偏移、对齐错误 |
| silent | 1 | 全静音 |
| clipped | 2 | 削波 |
| noisy | 0 或 2 | 无（随机信号可能触发突变检测） |
| sweep | 0 或 2 | 无（频率快速变化可能触发突变检测） |
| pink | 0 | 无 |
| impulse | 0 或 2 | 无（脉冲特性可能触发突变检测） |
| dropout | 0 | 无（周期性静音为可选检测） |
| hum | 0 | 无（工频干扰为可选检测） |
| full-test | 2 | 削波、突变 |

### 阶段 3: 对比测试

| 测试 | 说明 | 预期结果 |
|------|------|---------|
| compare_identical | 两个相同参数的正弦波文件 | 相似度 = 100 |
| compare_different | good vs bad 文件 | 相似度 < 90 |

## 解读测试报告

### Text 格式

报告包含：
- 测试时间和用例总数
- 通过/失败数量和通过率
- 可视化通过率进度条
- 失败用例的详细错误信息

### JSON 格式

```json
{
  "timestamp": "2024-01-01T12:00:00",
  "summary": {
    "total": 24,
    "passed": 24,
    "failed": 0,
    "pass_rate": 100.0
  },
  "results": [
    {
      "name": "generate_good",
      "description": "生成预设 'good' 的 PCM 文件",
      "passed": true,
      "details": "文件大小: 64000 字节",
      "error": ""
    }
  ]
}
```

## 与其他 Skill 的关系

```
pcm-selftest (本 skill)
  ├── 调用 generate-pcm-audio → 生成测试文件
  ├── 调用 validate-pcm-audio → 检测文件质量
  └── 调用 compare-pcm-audio → 对比文件差异
```

本测试套件是三个工具的集成测试，用于验证：
1. `generate_pcm.py` 能正确生成各种预设的 PCM 文件
2. `validate_pcm.py` 能正确检测出预期的问题
3. `compare_pcm.py` 能正确判断文件的相似度
4. 三个工具之间的数据流转正常

## 注意事项

- 测试使用 subprocess 调用各脚本，每个测试用例独立运行
- 脚本路径通过相对路径自动定位（与 pcm_selftest.py 同目录）
- 一个测试用例失败不影响其他用例的执行
- 默认在临时目录中运行，完成后自动清理
- 使用 `--keep-files` 可保留生成的文件以便手动检查
- 使用 `--verbose` 可查看子进程的详细输出，便于调试
- 每个子进程有 60 秒超时限制
- 对比测试中的"相同文件"使用确定性信号（正弦波），确保结果可重复
