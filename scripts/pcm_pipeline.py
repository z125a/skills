#!/usr/bin/env python3
"""
PCM 音频工具链流水线编排脚本

将 5 个独立工具（generate / validate / compare / visualize / selftest）
串联为完整的工作流，支持条件分支和自动化报告。

工作流：
  diagnose    — 音频质量诊断（检测 + 针对性可视化）
  codec-eval  — 编解码器评估（验证 + 对比 + 可视化）
  test-suite  — 测试音频构建（批量生成 + 验证 + 对比 + 可视化）
  regression  — 回归测试（selftest + 失败项诊断）

用法:
    python pcm_pipeline.py diagnose file1.pcm file2.pcm
    python pcm_pipeline.py codec-eval --reference orig.pcm --processed out.pcm
    python pcm_pipeline.py test-suite -o test_output/
    python pcm_pipeline.py regression

退出码: 0 = 全部正常, 1 = 发现问题, 2 = 工具执行错误
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime


# ─── 脚本路径自动定位 ───────────────────────────────────────

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VALIDATE_SCRIPT = os.path.join(SCRIPT_DIR, "validate_pcm.py")
COMPARE_SCRIPT = os.path.join(SCRIPT_DIR, "compare_pcm.py")
VISUALIZE_SCRIPT = os.path.join(SCRIPT_DIR, "visualize_pcm.py")
GENERATE_SCRIPT = os.path.join(SCRIPT_DIR, "generate_pcm.py")
SELFTEST_SCRIPT = os.path.join(SCRIPT_DIR, "pcm_selftest.py")


# ─── matplotlib 可用性检测 ──────────────────────────────────

def check_matplotlib():
    """检测 matplotlib 是否可用，不可用时返回 False。"""
    try:
        import matplotlib  # noqa: F401
        return True
    except ImportError:
        return False

HAS_MATPLOTLIB = check_matplotlib()


# ─── 工具函数 ───────────────────────────────────────────────

def run_command(cmd, verbose=False):
    """
    运行子进程命令，返回 (exit_code, stdout, stderr)。
    设置 PYTHONIOENCODING=utf-8 以避免 Windows 下 GBK 编码问题。
    """
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            encoding="utf-8",
            errors="replace",
        )
        if verbose:
            if result.stdout:
                print(f"    [stdout] {result.stdout[:300]}")
            if result.stderr:
                print(f"    [stderr] {result.stderr[:300]}")
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "命令执行超时 (120s)"
    except Exception as e:
        return -1, "", str(e)


def check_scripts_exist(scripts):
    """检查依赖脚本是否存在，返回缺失列表。"""
    missing = []
    for name, path in scripts:
        if not os.path.exists(path):
            missing.append(name)
    return missing


def make_output_dir(base_dir, workflow_name):
    """在 base_dir 下创建带时间戳的子目录，返回路径。"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    subdir = os.path.join(base_dir, f"{workflow_name}_{timestamp}")
    os.makedirs(subdir, exist_ok=True)
    return subdir


def parse_json_output(stdout):
    """尝试解析 JSON 输出，失败返回 None。"""
    try:
        return json.loads(stdout.strip())
    except (json.JSONDecodeError, ValueError):
        return None


def write_summary(output_dir, lines):
    """将摘要写入 summary.txt。"""
    path = os.path.join(output_dir, "summary.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def save_json(output_dir, filename, data):
    """将 JSON 数据保存到文件。"""
    path = os.path.join(output_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def pcm_params_args(args):
    """从公共参数构建 PCM 参数命令行片段。"""
    return [
        "-r", str(args.sample_rate),
        "-b", str(args.bit_depth),
        "-c", str(args.channels),
    ]


# ─── 可视化辅助 ─────────────────────────────────────────────

def run_visualize(pcm_file, plot_type, output_png, args, verbose=False):
    """
    调用 visualize_pcm.py 生成图表。
    matplotlib 不可用时跳过并返回提示信息。
    """
    if not HAS_MATPLOTLIB:
        return False, "matplotlib 不可用，跳过可视化"

    cmd = [
        sys.executable, VISUALIZE_SCRIPT,
        pcm_file,
        "--plot", plot_type,
        "-o", output_png,
    ] + pcm_params_args(args)

    exit_code, stdout, stderr = run_command(cmd, verbose)
    if exit_code == 0:
        return True, output_png
    else:
        return False, f"可视化失败 (exit={exit_code}): {stderr[:200]}"


def run_visualize_compare(file_a, file_b, output_png, args, verbose=False):
    """调用 visualize_pcm.py 对比模式。"""
    if not HAS_MATPLOTLIB:
        return False, "matplotlib 不可用，跳过可视化"

    cmd = [
        sys.executable, VISUALIZE_SCRIPT,
        file_a,
        "--compare", file_b,
        "-o", output_png,
    ] + pcm_params_args(args)

    exit_code, stdout, stderr = run_command(cmd, verbose)
    if exit_code == 0:
        return True, output_png
    else:
        return False, f"对比可视化失败 (exit={exit_code}): {stderr[:200]}"


# ─── 诊断逻辑：根据问题决定可视化类型 ──────────────────────

def decide_visualizations(issues):
    """
    根据检测到的问题列表，决定需要生成哪些可视化图表。

    决策逻辑：
    - 削波 / 突变 → waveform（波形图可直观看到削波和突变）
    - 工频干扰 / 频谱空洞 → spectrum + spectrogram
    - 能量突变 / 周期性静音 → energy
    - 高 THD → spectrum
    - 无特定问题 → all（概览）

    返回去重后的 plot 类型列表。
    """
    if not issues:
        return ["all"]

    issues_text = " ".join(issues)
    plots = set()

    # 削波或突变 → 波形图
    clipping_keywords = ["削波", "clipping", "突变", "glitch"]
    if any(kw in issues_text for kw in clipping_keywords):
        plots.add("waveform")

    # 频谱相关问题 → 频谱图 + 语谱图
    spectrum_keywords = ["工频", "power_line", "频谱空洞", "spectral_hole", "带宽"]
    if any(kw in issues_text for kw in spectrum_keywords):
        plots.add("spectrum")
        plots.add("spectrogram")

    # 能量相关问题 → 能量图
    energy_keywords = ["能量突变", "energy_jump", "周期性静音", "periodic_silence"]
    if any(kw in issues_text for kw in energy_keywords):
        plots.add("energy")

    # 高 THD → 频谱图
    thd_keywords = ["THD", "谐波失真"]
    if any(kw in issues_text for kw in thd_keywords):
        plots.add("spectrum")

    # 如果没有匹配到任何特定规则，生成全部
    if not plots:
        return ["all"]

    return sorted(plots)


# ─── 工作流: diagnose ───────────────────────────────────────

def workflow_diagnose(args):
    """
    音频质量诊断工作流。

    步骤：
    1. 对每个输入文件运行 validate_pcm.py --format json
    2. 解析 JSON 结果，提取问题列表
    3. 根据问题类型自动运行针对性可视化
    4. 生成汇总报告
    """
    files = args.files
    if not files:
        print("❌ 错误: 请指定至少一个 PCM/WAV 文件")
        return 2

    # 检查依赖
    required = [("validate_pcm.py", VALIDATE_SCRIPT)]
    if HAS_MATPLOTLIB:
        required.append(("visualize_pcm.py", VISUALIZE_SCRIPT))
    missing = check_scripts_exist(required)
    if missing:
        print(f"❌ 错误: 缺少依赖脚本: {', '.join(missing)}")
        return 2

    # 检查输入文件
    for f in files:
        if not os.path.exists(f):
            print(f"❌ 错误: 文件不存在: {f}")
            return 2

    output_dir = make_output_dir(args.output_dir, "diagnose")
    print()
    print("═" * 55)
    print("  🩺 音频质量诊断工作流")
    print("═" * 55)
    print()
    print(f"  📂 输出目录: {output_dir}")
    print(f"  📄 待诊断文件: {len(files)} 个")
    print()

    summary_lines = [
        "═" * 55,
        "  PCM 音频质量诊断报告",
        "═" * 55,
        "",
        f"  📅 时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"  📄 文件数: {len(files)}",
        "",
    ]

    has_issues = False
    tool_errors = False

    for idx, filepath in enumerate(files, 1):
        basename = os.path.basename(filepath)
        print(f"  ─── 文件 {idx}/{len(files)}: {basename} ───")
        print()

        # 步骤 1: 验证
        print(f"    🔍 运行检测...")
        cmd = [
            sys.executable, VALIDATE_SCRIPT,
            filepath,
            "--format", "json",
        ] + pcm_params_args(args)

        exit_code, stdout, stderr = run_command(cmd, args.verbose)
        validate_result = parse_json_output(stdout)

        if validate_result is None:
            print(f"    ⚠️ 检测输出解析失败 (exit={exit_code})")
            summary_lines.append(f"  ├─ {basename}: 检测失败 (exit={exit_code})")
            tool_errors = True
            continue

        # 保存 JSON 结果
        json_file = save_json(output_dir, f"{basename}_validate.json", validate_result)
        print(f"    📄 检测结果: {os.path.basename(json_file)}")

        # 步骤 2: 提取问题
        issues = validate_result.get("overall", {}).get("issues", [])
        severity = validate_result.get("overall", {}).get("severity", "info")

        if issues:
            has_issues = True
            print(f"    ⚠️ 发现 {len(issues)} 个问题 (严重度: {severity})")
            for issue in issues[:5]:
                print(f"       • {issue}")
        else:
            print(f"    ✅ 未发现问题")

        summary_lines.append(f"  ├─ {basename}")
        summary_lines.append(f"  │  ├─ 严重度: {severity}")
        if issues:
            summary_lines.append(f"  │  ├─ 问题数: {len(issues)}")
            for issue in issues:
                summary_lines.append(f"  │  │  • {issue}")
        else:
            summary_lines.append(f"  │  ├─ 状态: 正常")

        # 步骤 3: 针对性可视化
        plot_types = decide_visualizations(issues)
        print(f"    📊 可视化: {', '.join(plot_types)}")

        generated_plots = []
        for plot_type in plot_types:
            png_name = f"{basename}_{plot_type}.png"
            png_path = os.path.join(output_dir, png_name)
            ok, msg = run_visualize(filepath, plot_type, png_path, args, args.verbose)
            if ok:
                generated_plots.append(png_name)
                print(f"       ✅ {png_name}")
            else:
                print(f"       ⚠️ {msg}")

        if generated_plots:
            summary_lines.append(f"  │  └─ 图表: {', '.join(generated_plots)}")
        else:
            summary_lines.append(f"  │  └─ 图表: 无 (matplotlib 不可用)")

        summary_lines.append(f"  │")
        print()

    # 步骤 4: 生成汇总
    summary_lines.append("")
    summary_lines.append("═" * 55)
    summary_path = write_summary(output_dir, summary_lines)

    print("═" * 55)
    print(f"  📋 诊断完成")
    print(f"  📂 报告目录: {output_dir}")
    print(f"  📄 汇总报告: {os.path.basename(summary_path)}")
    print("═" * 55)
    print()

    if tool_errors:
        return 2
    return 1 if has_issues else 0


# ─── 工作流: codec-eval ─────────────────────────────────────

def workflow_codec_eval(args):
    """
    编解码器评估工作流。

    步骤：
    1. 验证参考文件和处理后文件
    2. 对比两个文件
    3. 对比可视化
    4. 生成评估报告
    """
    if not args.reference or not args.processed:
        print("❌ 错误: 需要 --reference 和 --processed 参数")
        return 2

    for label, fp in [("参考文件", args.reference), ("处理后文件", args.processed)]:
        if not os.path.exists(fp):
            print(f"❌ 错误: {label}不存在: {fp}")
            return 2

    # 检查依赖
    required = [
        ("validate_pcm.py", VALIDATE_SCRIPT),
        ("compare_pcm.py", COMPARE_SCRIPT),
    ]
    if HAS_MATPLOTLIB:
        required.append(("visualize_pcm.py", VISUALIZE_SCRIPT))
    missing = check_scripts_exist(required)
    if missing:
        print(f"❌ 错误: 缺少依赖脚本: {', '.join(missing)}")
        return 2

    output_dir = make_output_dir(args.output_dir, "codec_eval")
    ref_name = os.path.basename(args.reference)
    proc_name = os.path.basename(args.processed)

    print()
    print("═" * 55)
    print("  🔬 编解码器评估工作流")
    print("═" * 55)
    print()
    print(f"  📂 输出目录: {output_dir}")
    print(f"  📄 参考文件: {ref_name}")
    print(f"  📄 处理后文件: {proc_name}")
    print()

    summary_lines = [
        "═" * 55,
        "  编解码器评估报告",
        "═" * 55,
        "",
        f"  📅 时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"  📄 参考文件: {ref_name}",
        f"  📄 处理后文件: {proc_name}",
        "",
    ]

    tool_errors = False

    # 步骤 1: 验证两个文件
    print("  ─── 步骤 1: 文件验证 ───")
    print()

    for label, filepath, tag in [
        ("参考文件", args.reference, "reference"),
        ("处理后文件", args.processed, "processed"),
    ]:
        print(f"    🔍 验证{label}...")
        cmd = [
            sys.executable, VALIDATE_SCRIPT,
            filepath,
            "--format", "json",
        ] + pcm_params_args(args)

        exit_code, stdout, stderr = run_command(cmd, args.verbose)
        validate_result = parse_json_output(stdout)

        if validate_result:
            json_file = save_json(output_dir, f"{tag}_validate.json", validate_result)
            issues = validate_result.get("overall", {}).get("issues", [])
            severity = validate_result.get("overall", {}).get("severity", "info")
            if issues:
                print(f"    ⚠️ {label}: {len(issues)} 个问题 (严重度: {severity})")
            else:
                print(f"    ✅ {label}: 正常")
            summary_lines.append(f"  ├─ {label}: {severity}, {len(issues)} 个问题")
        else:
            print(f"    ⚠️ {label}: 检测输出解析失败")
            summary_lines.append(f"  ├─ {label}: 检测失败")
            tool_errors = True

    print()

    # 步骤 2: 对比分析
    print("  ─── 步骤 2: 对比分析 ───")
    print()
    print(f"    🔬 对比 {ref_name} vs {proc_name}...")

    cmd = [
        sys.executable, COMPARE_SCRIPT,
        args.reference, args.processed,
        "--format", "json",
    ] + pcm_params_args(args)

    exit_code, stdout, stderr = run_command(cmd, args.verbose)
    compare_result = parse_json_output(stdout)

    similarity_score = None
    if compare_result:
        json_file = save_json(output_dir, "compare_result.json", compare_result)
        similarity_score = compare_result.get("similarity", {}).get("score")
        pearson = compare_result.get("correlation", {}).get("pearson_correlation")
        diff_rms_db = compare_result.get("samples", {}).get("diff_rms_db")

        print(f"    📊 相似度评分: {similarity_score}/100")
        if pearson is not None:
            print(f"    📊 皮尔逊相关系数: {pearson}")
        if diff_rms_db is not None:
            print(f"    📊 差值 RMS: {diff_rms_db} dB")

        summary_lines.append("")
        summary_lines.append("  对比结果:")
        summary_lines.append(f"    ├─ 相似度: {similarity_score}/100")
        if pearson is not None:
            summary_lines.append(f"    ├─ 相关系数: {pearson}")
        if diff_rms_db is not None:
            summary_lines.append(f"    └─ 差值 RMS: {diff_rms_db} dB")

        # 频段差异
        band_diffs = compare_result.get("spectrum", {}).get("band_diffs", [])
        if band_diffs:
            summary_lines.append("")
            summary_lines.append("  频段差异:")
            for bd in band_diffs:
                summary_lines.append(f"    ├─ {bd['band']}: {bd['diff_rms_db']} dB")
    else:
        print(f"    ⚠️ 对比输出解析失败 (exit={exit_code})")
        summary_lines.append("  对比: 失败")
        tool_errors = True

    print()

    # 步骤 3: 对比可视化
    print("  ─── 步骤 3: 对比可视化 ───")
    print()

    compare_png = os.path.join(output_dir, "comparison.png")
    ok, msg = run_visualize_compare(
        args.reference, args.processed, compare_png, args, args.verbose
    )
    if ok:
        print(f"    ✅ 对比图: comparison.png")
        summary_lines.append("")
        summary_lines.append("  图表: comparison.png")
    else:
        print(f"    ⚠️ {msg}")
        summary_lines.append("")
        summary_lines.append(f"  图表: 无 ({msg})")

    print()

    # 步骤 4: 生成报告
    summary_lines.append("")
    summary_lines.append("═" * 55)
    summary_path = write_summary(output_dir, summary_lines)

    print("═" * 55)
    print(f"  📋 评估完成")
    print(f"  📂 报告目录: {output_dir}")
    print(f"  📄 汇总报告: {os.path.basename(summary_path)}")
    if similarity_score is not None:
        print(f"  🏆 相似度: {similarity_score}/100")
    print("═" * 55)
    print()

    if tool_errors:
        return 2
    # 相似度 < 100 表示有差异
    return 0 if similarity_score == 100 else 1


# ─── 工作流: test-suite ─────────────────────────────────────

def workflow_test_suite(args):
    """
    测试音频构建工作流。

    步骤：
    1. 批量生成所有预设文件
    2. 逐一验证每个生成的文件
    3. 对比 good vs bad 作为基准
    4. 可视化关键文件（good, bad, sweep）
    5. 生成测试套件报告
    """
    # 检查依赖
    required = [
        ("generate_pcm.py", GENERATE_SCRIPT),
        ("validate_pcm.py", VALIDATE_SCRIPT),
        ("compare_pcm.py", COMPARE_SCRIPT),
    ]
    if HAS_MATPLOTLIB:
        required.append(("visualize_pcm.py", VISUALIZE_SCRIPT))
    missing = check_scripts_exist(required)
    if missing:
        print(f"❌ 错误: 缺少依赖脚本: {', '.join(missing)}")
        return 2

    output_dir = make_output_dir(args.output_dir, "test_suite")
    pcm_dir = os.path.join(output_dir, "pcm_files")
    os.makedirs(pcm_dir, exist_ok=True)

    print()
    print("═" * 55)
    print("  🧪 测试音频构建工作流")
    print("═" * 55)
    print()
    print(f"  📂 输出目录: {output_dir}")
    print()

    summary_lines = [
        "═" * 55,
        "  测试音频构建报告",
        "═" * 55,
        "",
        f"  📅 时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]

    tool_errors = False

    # 步骤 1: 批量生成
    print("  ─── 步骤 1: 批量生成预设文件 ───")
    print()

    cmd = [
        sys.executable, GENERATE_SCRIPT,
        "--batch",
        "-o", pcm_dir,
    ]
    exit_code, stdout, stderr = run_command(cmd, args.verbose)

    if exit_code == 0:
        # 列出生成的文件
        generated = [f for f in os.listdir(pcm_dir) if f.endswith(".pcm")]
        print(f"    ✅ 生成 {len(generated)} 个文件")
        summary_lines.append(f"  生成文件: {len(generated)} 个")
        for gf in sorted(generated):
            size = os.path.getsize(os.path.join(pcm_dir, gf))
            print(f"       📄 {gf} ({size} 字节)")
    else:
        print(f"    ❌ 批量生成失败 (exit={exit_code})")
        if stderr:
            print(f"       {stderr[:200]}")
        summary_lines.append("  生成: 失败")
        tool_errors = True

    print()

    # 步骤 2: 逐一验证
    print("  ─── 步骤 2: 逐一验证 ───")
    print()

    generated_files = sorted(
        [f for f in os.listdir(pcm_dir) if f.endswith(".pcm")]
    )
    validate_results = {}

    for gf in generated_files:
        filepath = os.path.join(pcm_dir, gf)
        cmd = [
            sys.executable, VALIDATE_SCRIPT,
            filepath,
            "--format", "json",
        ] + pcm_params_args(args)

        exit_code, stdout, stderr = run_command(cmd, args.verbose)
        result = parse_json_output(stdout)

        if result:
            validate_results[gf] = result
            issues = result.get("overall", {}).get("issues", [])
            severity = result.get("overall", {}).get("severity", "info")
            icon = "✅" if not issues else "⚠️"
            print(f"    {icon} {gf}: {severity}, {len(issues)} 个问题")
            save_json(output_dir, f"{gf}_validate.json", result)
        else:
            print(f"    ❌ {gf}: 验证输出解析失败")
            tool_errors = True

    summary_lines.append(f"  验证文件: {len(validate_results)}/{len(generated_files)}")
    print()

    # 步骤 3: 对比 good vs bad
    print("  ─── 步骤 3: 基准对比 (good vs bad) ───")
    print()

    good_file = os.path.join(pcm_dir, "preset_good.pcm")
    bad_file = os.path.join(pcm_dir, "preset_bad.pcm")

    if os.path.exists(good_file) and os.path.exists(bad_file):
        cmd = [
            sys.executable, COMPARE_SCRIPT,
            good_file, bad_file,
            "--format", "json",
        ] + pcm_params_args(args)

        exit_code, stdout, stderr = run_command(cmd, args.verbose)
        compare_result = parse_json_output(stdout)

        if compare_result:
            save_json(output_dir, "good_vs_bad_compare.json", compare_result)
            score = compare_result.get("similarity", {}).get("score")
            print(f"    📊 good vs bad 相似度: {score}/100")
            summary_lines.append(f"  基准对比 (good vs bad): 相似度 {score}/100")
        else:
            print(f"    ⚠️ 对比输出解析失败")
            tool_errors = True
    else:
        print(f"    ⚠️ good 或 bad 预设文件不存在，跳过对比")
        summary_lines.append("  基准对比: 跳过 (文件缺失)")

    print()

    # 步骤 4: 可视化关键文件
    print("  ─── 步骤 4: 关键文件可视化 ───")
    print()

    key_presets = ["preset_good.pcm", "preset_bad.pcm", "preset_sweep.pcm"]
    for preset_file in key_presets:
        filepath = os.path.join(pcm_dir, preset_file)
        if not os.path.exists(filepath):
            print(f"    ⚠️ {preset_file} 不存在，跳过")
            continue

        png_name = f"{preset_file}_all.png"
        png_path = os.path.join(output_dir, png_name)
        ok, msg = run_visualize(filepath, "all", png_path, args, args.verbose)
        if ok:
            print(f"    ✅ {png_name}")
        else:
            print(f"    ⚠️ {preset_file}: {msg}")

    print()

    # 步骤 5: 生成报告
    summary_lines.append("")
    summary_lines.append("═" * 55)
    summary_path = write_summary(output_dir, summary_lines)

    print("═" * 55)
    print(f"  📋 测试套件构建完成")
    print(f"  📂 报告目录: {output_dir}")
    print(f"  📄 汇总报告: {os.path.basename(summary_path)}")
    print(f"  📄 PCM 文件: {pcm_dir}")
    print("═" * 55)
    print()

    return 2 if tool_errors else 0


# ─── 工作流: regression ─────────────────────────────────────

def workflow_regression(args):
    """
    回归测试工作流。

    步骤：
    1. 运行 pcm_selftest.py
    2. 如果有测试失败，对失败项运行 validate + visualize
    3. 生成回归测试报告
    """
    # 检查依赖
    required = [
        ("pcm_selftest.py", SELFTEST_SCRIPT),
        ("validate_pcm.py", VALIDATE_SCRIPT),
    ]
    if HAS_MATPLOTLIB:
        required.append(("visualize_pcm.py", VISUALIZE_SCRIPT))
    missing = check_scripts_exist(required)
    if missing:
        print(f"❌ 错误: 缺少依赖脚本: {', '.join(missing)}")
        return 2

    output_dir = make_output_dir(args.output_dir, "regression")
    selftest_dir = os.path.join(output_dir, "selftest_files")

    print()
    print("═" * 55)
    print("  🔄 回归测试工作流")
    print("═" * 55)
    print()
    print(f"  📂 输出目录: {output_dir}")
    print()

    summary_lines = [
        "═" * 55,
        "  回归测试报告",
        "═" * 55,
        "",
        f"  📅 时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]

    # 步骤 1: 运行 selftest
    print("  ─── 步骤 1: 运行全量测试 ───")
    print()

    cmd = [
        sys.executable, SELFTEST_SCRIPT,
        "-o", selftest_dir,
        "--keep-files",
        "--format", "json",
    ]
    exit_code, stdout, stderr = run_command(cmd, args.verbose)
    selftest_result = parse_json_output(stdout)

    if selftest_result is None:
        print(f"    ❌ selftest 输出解析失败 (exit={exit_code})")
        if stderr:
            print(f"       {stderr[:300]}")
        summary_lines.append("  selftest: 输出解析失败")
        summary_lines.append("")
        summary_lines.append("═" * 55)
        write_summary(output_dir, summary_lines)
        return 2

    save_json(output_dir, "selftest_result.json", selftest_result)

    test_summary = selftest_result.get("summary", {})
    total = test_summary.get("total", 0)
    passed = test_summary.get("passed", 0)
    failed = test_summary.get("failed", 0)
    pass_rate = test_summary.get("pass_rate", 0)

    print(f"    📊 测试用例: {total} 个")
    print(f"    ✅ 通过: {passed} 个")
    print(f"    ❌ 失败: {failed} 个")
    print(f"    📈 通过率: {pass_rate}%")

    summary_lines.append(f"  selftest 结果:")
    summary_lines.append(f"    ├─ 总计: {total}")
    summary_lines.append(f"    ├─ 通过: {passed}")
    summary_lines.append(f"    ├─ 失败: {failed}")
    summary_lines.append(f"    └─ 通过率: {pass_rate}%")

    print()

    # 步骤 2: 对失败项进行诊断
    failed_tests = [
        r for r in selftest_result.get("results", [])
        if not r.get("passed", True)
    ]

    if failed_tests:
        print("  ─── 步骤 2: 失败项诊断 ───")
        print()

        summary_lines.append("")
        summary_lines.append("  失败项诊断:")

        for ft in failed_tests:
            test_name = ft.get("name", "unknown")
            test_error = ft.get("error", "")
            print(f"    🔍 诊断: {test_name}")
            print(f"       错误: {test_error[:200]}")

            summary_lines.append(f"    ├─ {test_name}")
            summary_lines.append(f"    │  └─ 错误: {test_error[:200]}")

            # 尝试找到对应的 PCM 文件进行可视化
            # selftest 生成的文件命名为 preset_<name>.pcm
            # 从 test_name 中提取预设名（如 validate_bad → bad）
            preset_name = None
            for prefix in ["validate_", "generate_"]:
                if test_name.startswith(prefix):
                    preset_name = test_name[len(prefix):]
                    break

            if preset_name:
                pcm_file = os.path.join(selftest_dir, f"preset_{preset_name}.pcm")
                if os.path.exists(pcm_file):
                    # 运行 validate
                    cmd = [
                        sys.executable, VALIDATE_SCRIPT,
                        pcm_file,
                        "--format", "json",
                    ] + pcm_params_args(args)
                    v_exit, v_stdout, v_stderr = run_command(cmd, args.verbose)
                    v_result = parse_json_output(v_stdout)
                    if v_result:
                        save_json(output_dir, f"fail_{preset_name}_validate.json", v_result)
                        issues = v_result.get("overall", {}).get("issues", [])
                        print(f"       📄 验证结果: {len(issues)} 个问题")

                    # 运行可视化
                    png_path = os.path.join(output_dir, f"fail_{preset_name}_all.png")
                    ok, msg = run_visualize(pcm_file, "all", png_path, args, args.verbose)
                    if ok:
                        print(f"       📊 诊断图: fail_{preset_name}_all.png")
                    else:
                        print(f"       ⚠️ {msg}")
                else:
                    print(f"       ⚠️ 未找到对应 PCM 文件: {pcm_file}")

            print()
    else:
        print("  ✅ 所有测试通过，无需诊断")
        print()

    # 步骤 3: 生成报告
    summary_lines.append("")
    summary_lines.append("═" * 55)
    summary_path = write_summary(output_dir, summary_lines)

    print("═" * 55)
    if failed == 0:
        print(f"  ✅ 回归测试全部通过")
    else:
        print(f"  ❌ 回归测试有 {failed} 个失败")
    print(f"  📂 报告目录: {output_dir}")
    print(f"  📄 汇总报告: {os.path.basename(summary_path)}")
    print("═" * 55)
    print()

    return 0 if failed == 0 else 1


# ─── 参数解析 ───────────────────────────────────────────────

def build_parser():
    """构建命令行参数解析器（subparsers 模式）。"""
    parser = argparse.ArgumentParser(
        description="PCM 音频工具链流水线编排",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "工作流:\n"
            "  diagnose      音频质量诊断\n"
            "  codec-eval    编解码器评估\n"
            "  test-suite    测试音频构建\n"
            "  regression    回归测试\n"
            "\n"
            "示例:\n"
            "  python pcm_pipeline.py diagnose file1.pcm file2.pcm\n"
            "  python pcm_pipeline.py codec-eval --reference orig.pcm --processed out.pcm\n"
            "  python pcm_pipeline.py test-suite -o test_output/\n"
            "  python pcm_pipeline.py regression\n"
        ),
    )

    # 公共参数
    parser.add_argument(
        "-o", "--output-dir", default="pcm_pipeline_output",
        help="输出目录 (default: pcm_pipeline_output)",
    )
    parser.add_argument(
        "-r", "--sample-rate", type=int, default=16000,
        help="采样率 (default: 16000)",
    )
    parser.add_argument(
        "-b", "--bit-depth", type=int, default=16, choices=[8, 16, 24, 32],
        help="位深度 (default: 16)",
    )
    parser.add_argument(
        "-c", "--channels", type=int, default=1,
        help="通道数 (default: 1)",
    )
    parser.add_argument(
        "--verbose", action="store_true", default=False,
        help="详细输出",
    )

    subparsers = parser.add_subparsers(dest="workflow", help="工作流选择")

    # diagnose 子命令
    p_diagnose = subparsers.add_parser(
        "diagnose",
        help="音频质量诊断",
        description="对 PCM/WAV 文件进行质量诊断，自动检测问题并生成针对性可视化。",
    )
    p_diagnose.add_argument(
        "files", nargs="+",
        help="一个或多个 PCM/WAV 文件",
    )

    # codec-eval 子命令
    p_codec = subparsers.add_parser(
        "codec-eval",
        help="编解码器评估",
        description="对比参考文件和处理后文件，评估编解码器质量。",
    )
    p_codec.add_argument(
        "--reference", required=True, metavar="FILE",
        help="参考文件（原始）",
    )
    p_codec.add_argument(
        "--processed", required=True, metavar="FILE",
        help="处理后文件",
    )

    # test-suite 子命令
    subparsers.add_parser(
        "test-suite",
        help="测试音频构建",
        description="批量生成所有预设测试音频，逐一验证，对比基准，可视化关键文件。",
    )

    # regression 子命令
    subparsers.add_parser(
        "regression",
        help="回归测试",
        description="运行全量 selftest，对失败项自动诊断并生成可视化。",
    )

    return parser


# ─── 主入口 ─────────────────────────────────────────────────

def main():
    parser = build_parser()
    args = parser.parse_args()

    if not args.workflow:
        parser.print_help()
        sys.exit(0)

    # 确保输出根目录存在
    os.makedirs(args.output_dir, exist_ok=True)

    # matplotlib 可用性提示
    if not HAS_MATPLOTLIB:
        print()
        print("  ⚠️ matplotlib 不可用，可视化步骤将被跳过")
        print("     安装: pip install matplotlib")
        print()

    # 分发到对应工作流
    workflow_map = {
        "diagnose": workflow_diagnose,
        "codec-eval": workflow_codec_eval,
        "test-suite": workflow_test_suite,
        "regression": workflow_regression,
    }

    handler = workflow_map.get(args.workflow)
    if handler:
        exit_code = handler(args)
        sys.exit(exit_code)
    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()
