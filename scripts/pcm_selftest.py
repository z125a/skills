#!/usr/bin/env python3
"""
PCM 音频工具链自动化测试套件

串联 生成(generate_pcm.py) → 检测(validate_pcm.py) → 对比(compare_pcm.py) 三个环节，
验证工具链的正确性。

测试内容：
1. 自动生成所有预设模板
2. 逐一检测每个生成的文件
3. 验证检测结果是否符合预期
4. 对比测试（相同文件 / 不同文件）
5. 输出测试报告

用法:
    python pcm_selftest.py
    python pcm_selftest.py -o test_output/ --keep-files --verbose
    python pcm_selftest.py --format json

默认行为: 在临时目录中运行测试，完成后删除生成的文件。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

# 脚本路径自动定位（与 pcm_selftest.py 同目录）
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
GENERATE_SCRIPT = os.path.join(SCRIPT_DIR, "generate_pcm.py")
VALIDATE_SCRIPT = os.path.join(SCRIPT_DIR, "validate_pcm.py")
COMPARE_SCRIPT = os.path.join(SCRIPT_DIR, "compare_pcm.py")


# ─── 预期结果定义 ───────────────────────────────────────────

# 每个预设的预期验证结果
# exit_code: 预期的 validate_pcm.py 退出码
# expect_issues: 预期检测到的问题关键词列表（至少包含其中之一即可）
EXPECTED_RESULTS = {
    "good": {
        "exit_code": 0,
        "expect_issues": [],
        "description": "正常音频，不应有任何问题",
    },
    "bad": {
        "exit_code": 2,
        "expect_issues": ["削波", "突变", "直流偏移", "对齐"],
        "description": "异常音频，应检测到削波、突变、直流偏移、对齐错误",
    },
    "silent": {
        "exit_code": 1,
        "expect_issues": ["静音"],
        "description": "全静音文件，应检测到全静音",
    },
    "clipped": {
        "exit_code": 2,
        "expect_issues": ["削波"],
        "description": "严重削波音频，应检测到削波",
    },
    "noisy": {
        "exit_code": [0, 2],
        "expect_issues": [],
        "description": "白噪声，可能触发突变检测（随机信号特性）",
    },
    "sweep": {
        "exit_code": [0, 2],
        "expect_issues": [],
        "description": "频率扫描，可能触发突变检测（频率快速变化）",
    },
    "pink": {
        "exit_code": 0,
        "expect_issues": [],
        "description": "粉红噪声，不应有严重问题",
    },
    "impulse": {
        "exit_code": [0, 2],
        "expect_issues": [],
        "description": "脉冲信号，可能触发突变检测（脉冲特性）",
    },
    "dropout": {
        "exit_code": 0,
        "expect_issues": [],
        "description": "周期性丢包，可能检测到周期性静音",
    },
    "hum": {
        "exit_code": 0,
        "expect_issues": [],
        "description": "工频干扰，可能检测到工频干扰",
    },
    "full-test": {
        "exit_code": 2,
        "expect_issues": ["削波", "突变"],
        "description": "综合测试，应检测到多种问题",
    },
}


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
            timeout=60,
            env=env,
            encoding="utf-8",
            errors="replace",
        )
        if verbose:
            if result.stdout:
                print(f"    [stdout] {result.stdout[:200]}")
            if result.stderr:
                print(f"    [stderr] {result.stderr[:200]}")
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "命令执行超时 (60s)"
    except Exception as e:
        return -1, "", str(e)


def check_scripts_exist():
    """检查依赖脚本是否存在。"""
    missing = []
    for name, path in [
        ("generate_pcm.py", GENERATE_SCRIPT),
        ("validate_pcm.py", VALIDATE_SCRIPT),
        ("compare_pcm.py", COMPARE_SCRIPT),
    ]:
        if not os.path.exists(path):
            missing.append(name)
    return missing


# ─── 测试用例 ───────────────────────────────────────────────

class TestResult:
    """单个测试用例的结果。"""
    def __init__(self, name, description):
        self.name = name
        self.description = description
        self.passed = False
        self.details = ""
        self.error = ""

    def to_dict(self):
        return {
            "name": self.name,
            "description": self.description,
            "passed": self.passed,
            "details": self.details,
            "error": self.error,
        }


def test_generate_preset(preset_name, output_dir, verbose=False):
    """测试：生成指定预设的 PCM 文件。"""
    result = TestResult(
        f"generate_{preset_name}",
        f"生成预设 '{preset_name}' 的 PCM 文件",
    )
    output_path = os.path.join(output_dir, f"preset_{preset_name}.pcm")
    cmd = [
        sys.executable, GENERATE_SCRIPT,
        "-o", output_path,
        "--preset", preset_name,
    ]

    if verbose:
        print(f"  🔧 生成 {preset_name}...")

    exit_code, stdout, stderr = run_command(cmd, verbose)

    if exit_code == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 0:
        result.passed = True
        result.details = f"文件大小: {os.path.getsize(output_path)} 字节"
    else:
        result.error = f"退出码={exit_code}, stderr={stderr[:200]}"

    return result, output_path


def test_validate_preset(preset_name, pcm_path, verbose=False):
    """测试：验证指定预设的 PCM 文件，检查退出码和检测结果是否符合预期。"""
    expected = EXPECTED_RESULTS.get(preset_name, {"exit_code": 0, "expect_issues": []})
    result = TestResult(
        f"validate_{preset_name}",
        f"验证预设 '{preset_name}': {expected.get('description', '')}",
    )

    if not os.path.exists(pcm_path):
        result.error = f"文件不存在: {pcm_path}"
        return result

    cmd = [
        sys.executable, VALIDATE_SCRIPT,
        pcm_path,
        "--format", "json",
    ]

    if verbose:
        print(f"  🔍 验证 {preset_name}...")

    exit_code, stdout, stderr = run_command(cmd, verbose)

    # 检查退出码
    expected_code = expected["exit_code"]
    if isinstance(expected_code, list):
        code_ok = exit_code in expected_code
    else:
        code_ok = exit_code == expected_code

    # 检查检测到的问题
    issues_ok = True
    detected_issues = []
    if stdout.strip():
        try:
            validate_result = json.loads(stdout)
            detected_issues = validate_result.get("overall", {}).get("issues", [])
        except json.JSONDecodeError:
            pass

    expect_issues = expected.get("expect_issues", [])
    if expect_issues:
        # 至少应该检测到一个预期问题
        issues_text = " ".join(detected_issues)
        found_any = any(kw in issues_text for kw in expect_issues)
        if not found_any:
            issues_ok = False

    if code_ok and issues_ok:
        result.passed = True
        result.details = (
            f"退出码={exit_code} (预期={expected_code}), "
            f"检测到问题: {len(detected_issues)} 个"
        )
    else:
        parts = []
        if not code_ok:
            parts.append(f"退出码={exit_code} (预期={expected_code})")
        if not issues_ok:
            parts.append(
                f"未检测到预期问题 {expect_issues}, "
                f"实际检测到: {detected_issues}"
            )
        result.error = "; ".join(parts)

    return result


def test_compare_identical(output_dir, verbose=False):
    """测试：对比两个相同参数生成的 good 文件，应该完全相同。"""
    result = TestResult(
        "compare_identical",
        "对比两个相同参数的 good 文件，应完全相同（相似度 100）",
    )

    path_a = os.path.join(output_dir, "compare_good_a.pcm")
    path_b = os.path.join(output_dir, "compare_good_b.pcm")

    if verbose:
        print("  🔧 生成对比文件 A...")

    # 生成两个相同参数的 good 文件
    # 注意：正弦波是确定性的，相同参数应产生完全相同的输出
    cmd_a = [
        sys.executable, GENERATE_SCRIPT,
        "-o", path_a,
        "--type", "sine",
        "--frequency", "440",
        "--amplitude", "0.8",
        "-d", "1.0",
    ]
    cmd_b = [
        sys.executable, GENERATE_SCRIPT,
        "-o", path_b,
        "--type", "sine",
        "--frequency", "440",
        "--amplitude", "0.8",
        "-d", "1.0",
    ]

    exit_a, _, stderr_a = run_command(cmd_a, verbose)
    if verbose:
        print("  🔧 生成对比文件 B...")
    exit_b, _, stderr_b = run_command(cmd_b, verbose)

    if exit_a != 0 or exit_b != 0:
        result.error = f"生成文件失败: A={exit_a}, B={exit_b}"
        return result

    # 对比
    if verbose:
        print("  🔬 对比两个文件...")
    cmd_compare = [
        sys.executable, COMPARE_SCRIPT,
        path_a, path_b,
        "--format", "json",
    ]
    exit_code, stdout, stderr = run_command(cmd_compare, verbose)

    if stdout.strip():
        try:
            compare_result = json.loads(stdout)
            score = compare_result.get("similarity", {}).get("score", 0)
            if score == 100:
                result.passed = True
                result.details = f"相似度: {score}/100"
            else:
                result.error = f"相似度={score} (预期=100)"
        except json.JSONDecodeError:
            result.error = f"JSON 解析失败: {stdout[:200]}"
    else:
        result.error = f"无输出, 退出码={exit_code}, stderr={stderr[:200]}"

    return result


def test_compare_different(output_dir, verbose=False):
    """测试：对比 good 和 bad 文件，应有显著差异。"""
    result = TestResult(
        "compare_different",
        "对比 good 和 bad 文件，应有显著差异（相似度 < 90）",
    )

    path_good = os.path.join(output_dir, "preset_good.pcm")
    path_bad = os.path.join(output_dir, "preset_bad.pcm")

    if not os.path.exists(path_good) or not os.path.exists(path_bad):
        result.error = "good 或 bad 预设文件不存在"
        return result

    if verbose:
        print("  🔬 对比 good vs bad...")

    cmd = [
        sys.executable, COMPARE_SCRIPT,
        path_good, path_bad,
        "--format", "json",
    ]
    exit_code, stdout, stderr = run_command(cmd, verbose)

    if stdout.strip():
        try:
            compare_result = json.loads(stdout)
            score = compare_result.get("similarity", {}).get("score", 100)
            if score < 90:
                result.passed = True
                result.details = f"相似度: {score}/100 (差异显著)"
            else:
                result.error = f"相似度={score} (预期 < 90，差异不够显著)"
        except json.JSONDecodeError:
            result.error = f"JSON 解析失败: {stdout[:200]}"
    else:
        result.error = f"无输出, 退出码={exit_code}, stderr={stderr[:200]}"

    return result


# ─── 测试运行器 ─────────────────────────────────────────────

def run_all_tests(output_dir, verbose=False):
    """运行所有测试用例，返回测试结果列表。"""
    all_results = []
    generated_files = {}

    # 阶段 1: 生成所有预设文件
    print()
    print("═" * 55)
    print("  📦 阶段 1: 生成测试文件")
    print("═" * 55)
    print()

    for preset_name in EXPECTED_RESULTS:
        gen_result, pcm_path = test_generate_preset(preset_name, output_dir, verbose)
        all_results.append(gen_result)
        if gen_result.passed:
            generated_files[preset_name] = pcm_path
            icon = "✅"
        else:
            icon = "❌"
        print(f"  {icon} {gen_result.name}: {gen_result.details or gen_result.error}")

    print()

    # 阶段 2: 逐一验证
    print("═" * 55)
    print("  🔍 阶段 2: 验证检测结果")
    print("═" * 55)
    print()

    for preset_name, pcm_path in generated_files.items():
        val_result = test_validate_preset(preset_name, pcm_path, verbose)
        all_results.append(val_result)
        icon = "✅" if val_result.passed else "❌"
        print(f"  {icon} {val_result.name}: {val_result.details or val_result.error}")

    print()

    # 阶段 3: 对比测试
    print("═" * 55)
    print("  🔬 阶段 3: 对比测试")
    print("═" * 55)
    print()

    # 测试 3a: 相同文件对比
    identical_result = test_compare_identical(output_dir, verbose)
    all_results.append(identical_result)
    icon = "✅" if identical_result.passed else "❌"
    print(f"  {icon} {identical_result.name}: {identical_result.details or identical_result.error}")

    # 测试 3b: 不同文件对比
    different_result = test_compare_different(output_dir, verbose)
    all_results.append(different_result)
    icon = "✅" if different_result.passed else "❌"
    print(f"  {icon} {different_result.name}: {different_result.details or different_result.error}")

    print()

    return all_results


# ─── 报告生成 ───────────────────────────────────────────────

def generate_text_report(all_results):
    """生成文本格式的测试报告。"""
    lines = []
    sep = "═" * 55

    total = len(all_results)
    passed = sum(1 for r in all_results if r.passed)
    failed = total - passed
    pass_rate = round(passed / total * 100, 1) if total > 0 else 0

    lines.append(sep)
    lines.append("       PCM 工具链自动化测试报告")
    lines.append(sep)
    lines.append("")
    lines.append(f"  📅 测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"  📊 测试用例: {total} 个")
    lines.append(f"  ✅ 通过: {passed} 个")
    lines.append(f"  ❌ 失败: {failed} 个")

    # 通过率进度条
    bar_len = 30
    filled = int(pass_rate / 100 * bar_len)
    bar = "█" * filled + "░" * (bar_len - filled)
    if pass_rate == 100:
        rate_icon = "🟢"
    elif pass_rate >= 80:
        rate_icon = "🟡"
    else:
        rate_icon = "🔴"
    lines.append(f"  {rate_icon} 通过率: {pass_rate}%")
    lines.append(f"  [{bar}]")
    lines.append("")

    # 失败用例详情
    failed_results = [r for r in all_results if not r.passed]
    if failed_results:
        lines.append("❌ 失败用例详情:")
        for r in failed_results:
            lines.append(f"  ├─ {r.name}")
            lines.append(f"  │  ├─ 描述: {r.description}")
            lines.append(f"  │  └─ 错误: {r.error}")
        lines.append("")

    lines.append(sep)
    return "\n".join(lines)


def generate_json_report(all_results):
    """生成 JSON 格式的测试报告。"""
    total = len(all_results)
    passed = sum(1 for r in all_results if r.passed)
    failed = total - passed

    report = {
        "timestamp": datetime.now().isoformat(),
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "pass_rate": round(passed / total * 100, 1) if total > 0 else 0,
        },
        "results": [r.to_dict() for r in all_results],
    }
    return json.dumps(report, ensure_ascii=False, indent=2)


# ─── 主流程 ─────────────────────────────────────────────────

def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        description="PCM 音频工具链自动化测试套件",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python pcm_selftest.py\n"
               "  python pcm_selftest.py -o test_output/ --keep-files\n"
               "  python pcm_selftest.py --verbose --format json\n",
    )
    parser.add_argument(
        "-o", "--output-dir", default="pcm_selftest_output",
        help="测试文件输出目录，默认 pcm_selftest_output",
    )
    parser.add_argument(
        "--keep-files", action="store_true", default=False,
        help="测试完成后保留生成的文件（默认删除）",
    )
    parser.add_argument(
        "--verbose", action="store_true", default=False,
        help="显示详细输出",
    )
    parser.add_argument(
        "--format", choices=["text", "json"], default="text",
        dest="output_format",
        help="输出格式: text (默认), json",
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    # 检查依赖脚本
    missing = check_scripts_exist()
    if missing:
        print(f"错误: 缺少依赖脚本: {', '.join(missing)}", file=sys.stderr)
        print(f"脚本目录: {SCRIPT_DIR}", file=sys.stderr)
        sys.exit(1)

    # 创建输出目录
    os.makedirs(args.output_dir, exist_ok=True)

    print()
    print("🚀 PCM 工具链自动化测试开始")
    print(f"   输出目录: {os.path.abspath(args.output_dir)}")
    print()

    # 运行所有测试
    all_results = run_all_tests(args.output_dir, args.verbose)

    # 输出报告
    if args.output_format == "json":
        print(generate_json_report(all_results))
    else:
        print(generate_text_report(all_results))

    # 清理文件
    if not args.keep_files:
        try:
            shutil.rmtree(args.output_dir)
            if args.output_format != "json":
                print(f"  🗑️ 已清理测试文件: {args.output_dir}")
                print()
        except Exception as e:
            if args.output_format != "json":
                print(f"  ⚠️ 清理失败: {e}")
                print()
    else:
        if args.output_format != "json":
            print(f"  📁 测试文件保留在: {os.path.abspath(args.output_dir)}")
            print()

    # 退出码: 0=全部通过, 1=有失败
    failed = sum(1 for r in all_results if not r.passed)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
