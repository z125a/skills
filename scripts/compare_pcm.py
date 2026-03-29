#!/usr/bin/env python3
"""
PCM 音频文件对比分析工具

对比两个 PCM 文件的差异，用于评估音频处理前后的质量变化。
分析维度包括：
- 基本参数对比（文件大小、时长）
- 逐采样差值分析（差值 RMS、峰值、最大差异位置）
- 相关性分析（皮尔逊相关系数、互相关峰值）
- 频谱差异（频谱对比、差异最大频段）
- 统计对比（RMS、峰值、直流偏移差异百分比）
- 综合相似度评分（0~100）

用法:
    python compare_pcm.py file_a.pcm file_b.pcm [options]
    python compare_pcm.py a.wav b.wav
    python compare_pcm.py a.pcm b.pcm -r 44100 -b 24 -c 2 --format json

默认参数: 16000 Hz, 16 bit, 1 通道, little-endian, signed integer
"""

import argparse
import json
import math
import os
import struct
import sys
from datetime import datetime

from pcm_common import HAS_NUMPY, detect_wav_header, read_pcm_data

if HAS_NUMPY:
    import numpy as np


# ─── 对比分析模块 ───────────────────────────────────────────

def compare_basics(filepath_a, filepath_b, sample_rate, bit_depth, channels,
                   data_offset_a=0, data_size_a=None,
                   data_offset_b=0, data_size_b=None):
    """基本参数对比：文件大小、时长。"""
    results = {}
    bytes_per_sample = bit_depth // 8
    block_align = bytes_per_sample * channels

    size_a = os.path.getsize(filepath_a)
    size_b = os.path.getsize(filepath_b)
    data_a = data_size_a if data_size_a else (size_a - data_offset_a)
    data_b = data_size_b if data_size_b else (size_b - data_offset_b)

    results["file_size_a"] = size_a
    results["file_size_b"] = size_b
    results["file_size_match"] = size_a == size_b

    results["data_size_a"] = data_a
    results["data_size_b"] = data_b
    results["data_size_match"] = data_a == data_b

    duration_a = data_a / (sample_rate * block_align) if block_align > 0 else 0
    duration_b = data_b / (sample_rate * block_align) if block_align > 0 else 0
    results["duration_a"] = round(duration_a, 4)
    results["duration_b"] = round(duration_b, 4)
    results["duration_match"] = abs(duration_a - duration_b) < 0.0001
    results["duration_diff"] = round(abs(duration_a - duration_b), 4)

    return results


def compare_samples(mono_a, mono_b, sample_rate, bit_depth):
    """逐采样差值分析。"""
    results = {}
    max_val = 2 ** (bit_depth - 1)

    # 对齐长度
    min_len = min(len(mono_a), len(mono_b))
    results["samples_a"] = len(mono_a)
    results["samples_b"] = len(mono_b)
    results["samples_compared"] = min_len

    if min_len == 0:
        results["error"] = "无有效采样数据可对比"
        return results

    if HAS_NUMPY:
        a = np.array(mono_a[:min_len], dtype=np.float64)
        b = np.array(mono_b[:min_len], dtype=np.float64)
        diff = a - b

        # 差值 RMS
        diff_rms = float(np.sqrt(np.mean(diff ** 2)))
        results["diff_rms"] = round(diff_rms, 6)
        results["diff_rms_db"] = round(20 * math.log10(diff_rms / max_val + 1e-20), 2)

        # 差值峰值
        diff_peak = float(np.max(np.abs(diff)))
        results["diff_peak"] = round(diff_peak, 6)
        results["diff_peak_db"] = round(20 * math.log10(diff_peak / max_val + 1e-20), 2)

        # 最大差异位置
        max_diff_idx = int(np.argmax(np.abs(diff)))
        results["max_diff_index"] = max_diff_idx
        results["max_diff_time"] = round(max_diff_idx / sample_rate, 4)
        results["max_diff_value_a"] = round(float(a[max_diff_idx]), 2)
        results["max_diff_value_b"] = round(float(b[max_diff_idx]), 2)

        # 完全相同的采样比例
        identical = int(np.sum(diff == 0))
        results["identical_samples"] = identical
        results["identical_ratio"] = round(identical / min_len * 100, 4)
    else:
        a = mono_a[:min_len]
        b = mono_b[:min_len]
        diff = [a[i] - b[i] for i in range(min_len)]

        diff_sq_sum = sum(d ** 2 for d in diff)
        diff_rms = math.sqrt(diff_sq_sum / min_len)
        results["diff_rms"] = round(diff_rms, 6)
        results["diff_rms_db"] = round(20 * math.log10(diff_rms / max_val + 1e-20), 2)

        diff_peak = max(abs(d) for d in diff)
        results["diff_peak"] = round(diff_peak, 6)
        results["diff_peak_db"] = round(20 * math.log10(diff_peak / max_val + 1e-20), 2)

        max_diff_idx = max(range(min_len), key=lambda i: abs(diff[i]))
        results["max_diff_index"] = max_diff_idx
        results["max_diff_time"] = round(max_diff_idx / sample_rate, 4)
        results["max_diff_value_a"] = round(float(a[max_diff_idx]), 2)
        results["max_diff_value_b"] = round(float(b[max_diff_idx]), 2)

        identical = sum(1 for d in diff if d == 0)
        results["identical_samples"] = identical
        results["identical_ratio"] = round(identical / min_len * 100, 4)

    return results


def compare_correlation(mono_a, mono_b, sample_rate):
    """相关性分析：皮尔逊相关系数、互相关峰值。"""
    results = {}
    min_len = min(len(mono_a), len(mono_b))

    if min_len < 2:
        results["error"] = "数据太短，无法计算相关性"
        return results

    if HAS_NUMPY:
        a = np.array(mono_a[:min_len], dtype=np.float64)
        b = np.array(mono_b[:min_len], dtype=np.float64)

        # 皮尔逊相关系数
        a_mean = np.mean(a)
        b_mean = np.mean(b)
        a_centered = a - a_mean
        b_centered = b - b_mean
        numerator = float(np.sum(a_centered * b_centered))
        denom_a = float(np.sqrt(np.sum(a_centered ** 2)))
        denom_b = float(np.sqrt(np.sum(b_centered ** 2)))
        if denom_a > 1e-10 and denom_b > 1e-10:
            pearson = numerator / (denom_a * denom_b)
        else:
            pearson = 0.0
        results["pearson_correlation"] = round(pearson, 6)

        # 互相关峰值位置（检测时间偏移）
        # 限制搜索范围为 ±100ms 以提高性能
        max_lag_samples = min(int(0.1 * sample_rate), min_len // 2)
        if max_lag_samples > 0 and min_len > 100:
            # 使用 FFT 加速互相关计算
            n_fft = 1 << (2 * min_len - 1).bit_length()  # 下一个 2 的幂
            # 限制 FFT 大小以避免内存问题
            if n_fft > 2 ** 22:  # ~4M 点
                # 降采样后计算
                downsample = max(1, min_len // (2 ** 20))
                a_ds = a[::downsample]
                b_ds = b[::downsample]
                effective_sr = sample_rate / downsample
                max_lag_ds = max(1, max_lag_samples // downsample)
                corr = np.correlate(
                    a_ds[max(0, len(a_ds) // 2 - max_lag_ds):len(a_ds) // 2 + max_lag_ds],
                    b_ds[max(0, len(b_ds) // 2 - max_lag_ds):len(b_ds) // 2 + max_lag_ds],
                    mode="full"
                )
                peak_idx = int(np.argmax(corr))
                lag = peak_idx - (len(corr) // 2)
                results["cross_corr_lag_samples"] = lag * downsample
                results["cross_corr_lag_ms"] = round(lag * downsample / sample_rate * 1000, 4)
            else:
                # 截取中间段计算互相关
                center = min_len // 2
                seg_a = a[max(0, center - max_lag_samples):center + max_lag_samples]
                seg_b = b[max(0, center - max_lag_samples):center + max_lag_samples]
                corr = np.correlate(seg_a, seg_b, mode="full")
                peak_idx = int(np.argmax(corr))
                lag = peak_idx - (len(corr) // 2)
                results["cross_corr_lag_samples"] = lag
                results["cross_corr_lag_ms"] = round(lag / sample_rate * 1000, 4)

            results["has_time_offset"] = abs(results.get("cross_corr_lag_samples", 0)) > 1
        else:
            results["cross_corr_lag_samples"] = 0
            results["cross_corr_lag_ms"] = 0.0
            results["has_time_offset"] = False
    else:
        # 纯 Python 皮尔逊相关系数
        a = mono_a[:min_len]
        b = mono_b[:min_len]
        n = min_len
        a_mean = sum(a) / n
        b_mean = sum(b) / n
        num = sum((a[i] - a_mean) * (b[i] - b_mean) for i in range(n))
        den_a = math.sqrt(sum((a[i] - a_mean) ** 2 for i in range(n)))
        den_b = math.sqrt(sum((b[i] - b_mean) ** 2 for i in range(n)))
        if den_a > 1e-10 and den_b > 1e-10:
            pearson = num / (den_a * den_b)
        else:
            pearson = 0.0
        results["pearson_correlation"] = round(pearson, 6)
        results["cross_corr_lag_samples"] = 0
        results["cross_corr_lag_ms"] = 0.0
        results["has_time_offset"] = False
        results["note"] = "互相关分析需要 numpy"

    return results


def compare_spectrum(mono_a, mono_b, sample_rate, bit_depth):
    """频谱差异分析。"""
    if not HAS_NUMPY:
        return {"note": "频谱分析需要 numpy"}

    results = {}
    max_val = 2 ** (bit_depth - 1)
    min_len = min(len(mono_a), len(mono_b))

    if min_len < 64:
        results["note"] = "数据太短，无法进行频谱分析"
        return results

    a = np.array(mono_a[:min_len], dtype=np.float64) / max_val
    b = np.array(mono_b[:min_len], dtype=np.float64) / max_val

    # 应用汉宁窗
    window = np.hanning(min_len)
    a_windowed = a * window
    b_windowed = b * window

    # FFT
    fft_a = np.fft.rfft(a_windowed)
    fft_b = np.fft.rfft(b_windowed)
    freqs = np.fft.rfftfreq(min_len, d=1.0 / sample_rate)

    # 功率谱密度
    psd_a = np.abs(fft_a) ** 2 / min_len
    psd_b = np.abs(fft_b) ** 2 / min_len
    psd_a_db = 10 * np.log10(psd_a + 1e-20)
    psd_b_db = 10 * np.log10(psd_b + 1e-20)

    # 频谱差异
    psd_diff = psd_a_db - psd_b_db
    if len(psd_diff) > 1:
        psd_diff_no_dc = psd_diff[1:]
        freqs_no_dc = freqs[1:]

        # 频谱差异 RMS
        spec_diff_rms = float(np.sqrt(np.mean(psd_diff_no_dc ** 2)))
        results["spectrum_diff_rms_db"] = round(spec_diff_rms, 2)

        # 差异最大的频率
        max_diff_idx = int(np.argmax(np.abs(psd_diff_no_dc)))
        results["max_spectrum_diff_freq"] = round(float(freqs_no_dc[max_diff_idx]), 2)
        results["max_spectrum_diff_db"] = round(float(psd_diff_no_dc[max_diff_idx]), 2)

        # 按频段统计差异（低频 0-300Hz, 中频 300-3000Hz, 高频 3000Hz+）
        bands = [
            ("低频 (0-300Hz)", 0, 300),
            ("中频 (300-3kHz)", 300, 3000),
            ("高频 (3kHz+)", 3000, sample_rate / 2),
        ]
        band_diffs = []
        for name, f_low, f_high in bands:
            mask = (freqs_no_dc >= f_low) & (freqs_no_dc < f_high)
            if np.any(mask):
                band_rms = float(np.sqrt(np.mean(psd_diff_no_dc[mask] ** 2)))
                band_diffs.append({
                    "band": name,
                    "diff_rms_db": round(band_rms, 2),
                })
        results["band_diffs"] = band_diffs
    else:
        results["spectrum_diff_rms_db"] = 0.0
        results["max_spectrum_diff_freq"] = 0.0
        results["max_spectrum_diff_db"] = 0.0
        results["band_diffs"] = []

    return results


def compare_statistics(mono_a, mono_b, bit_depth, sample_rate):
    """统计对比：RMS、峰值、直流偏移。"""
    results = {}
    max_val = 2 ** (bit_depth - 1)

    def _calc_stats(mono):
        """计算单个信号的统计量。"""
        if HAS_NUMPY:
            arr = np.array(mono, dtype=np.float64) / max_val
            rms = float(np.sqrt(np.mean(arr ** 2)))
            peak = float(np.max(np.abs(arr)))
            dc = float(np.mean(arr))
        else:
            n = len(mono)
            float_data = [v / max_val for v in mono]
            rms = math.sqrt(sum(v ** 2 for v in float_data) / max(n, 1))
            peak = max(abs(v) for v in float_data) if float_data else 0
            dc = sum(float_data) / max(n, 1)
        return {
            "rms": round(rms, 6),
            "rms_db": round(20 * math.log10(rms + 1e-10), 2),
            "peak": round(peak, 6),
            "peak_db": round(20 * math.log10(peak + 1e-10), 2),
            "dc_offset": round(dc, 6),
            "dc_offset_percent": round(abs(dc) * 100, 4),
        }

    stats_a = _calc_stats(mono_a)
    stats_b = _calc_stats(mono_b)

    results["file_a"] = stats_a
    results["file_b"] = stats_b

    # 差异百分比
    def _pct_diff(va, vb):
        avg = (abs(va) + abs(vb)) / 2
        if avg < 1e-10:
            return 0.0 if abs(va - vb) < 1e-10 else 100.0
        return round(abs(va - vb) / avg * 100, 2)

    results["rms_diff_db"] = round(abs(stats_a["rms_db"] - stats_b["rms_db"]), 2)
    results["peak_diff_db"] = round(abs(stats_a["peak_db"] - stats_b["peak_db"]), 2)
    results["dc_diff_percent"] = _pct_diff(stats_a["dc_offset"], stats_b["dc_offset"])

    return results


def calculate_similarity_score(basics, samples, correlation, spectrum, statistics):
    """
    综合相似度评分 (0~100)。
    100 = 完全相同，0 = 完全不同。

    评分权重：
    - 采样相同比例: 30%
    - 皮尔逊相关系数: 30%
    - 频谱差异: 20%
    - 统计差异: 20%
    """
    scores = {}

    # 1. 采样相同比例 (0~30)
    identical_ratio = samples.get("identical_ratio", 0) / 100.0
    scores["sample_identity"] = round(identical_ratio * 30, 2)

    # 2. 皮尔逊相关系数 (0~30)
    pearson = correlation.get("pearson_correlation", 0)
    # 映射: 1.0 → 30, 0.0 → 0, -1.0 → 0
    corr_score = max(0, pearson) * 30
    scores["correlation"] = round(corr_score, 2)

    # 3. 频谱差异 (0~20)
    spec_diff_rms = spectrum.get("spectrum_diff_rms_db", 100)
    # 映射: 0dB → 20, 10dB → 10, 20dB+ → 0
    spec_score = max(0, 20 - spec_diff_rms)
    scores["spectrum"] = round(min(20, spec_score), 2)

    # 4. 统计差异 (0~20)
    rms_diff = statistics.get("rms_diff_db", 100)
    peak_diff = statistics.get("peak_diff_db", 100)
    # 映射: 0dB → 10, 5dB → 5, 10dB+ → 0
    rms_score = max(0, 10 - rms_diff)
    peak_score = max(0, 10 - peak_diff)
    scores["statistics"] = round(min(20, rms_score + peak_score), 2)

    total = sum(scores.values())
    total = max(0, min(100, total))

    # 特殊情况：完全相同
    if samples.get("identical_ratio", 0) == 100.0:
        total = 100.0

    return round(total, 1), scores


# ─── 报告生成 ───────────────────────────────────────────────

def generate_report(filepath_a, filepath_b, basics, samples, correlation,
                    spectrum, statistics, similarity, score_details,
                    wav_info_a=None, wav_info_b=None, params=None):
    """生成结构化对比报告。"""
    lines = []
    sep = "═" * 55

    lines.append("")
    lines.append(sep)
    lines.append("       PCM 音频文件对比分析报告")
    lines.append(sep)
    lines.append("")

    # 📁 文件信息
    lines.append("📁 文件信息")
    lines.append(f"  ├─ 文件 A: {filepath_a}")
    if wav_info_a:
        lines.append(f"  │  └─ WAV 格式 (自动识别)")
    lines.append(f"  ├─ 文件 B: {filepath_b}")
    if wav_info_b:
        lines.append(f"  │  └─ WAV 格式 (自动识别)")
    lines.append(f"  └─ 分析时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    # 🎵 PCM 参数
    if params:
        ch_label = "mono" if params["channels"] == 1 else f"{params['channels']}ch"
        lines.append("🎵 PCM 参数")
        lines.append(f"  ├─ 采样率: {params['sample_rate']} Hz")
        lines.append(f"  ├─ 位深度: {params['bit_depth']} bit")
        lines.append(f"  ├─ 通道数: {params['channels']} ({ch_label})")
        lines.append(f"  ├─ 字节序: {params['byte_order']}-endian")
        lines.append(f"  └─ 编码: {params['encoding']}")
        lines.append("")

    # 📏 基本参数对比
    size_match = "✅ 一致" if basics["data_size_match"] else "⚠️ 不一致"
    dur_match = "✅ 一致" if basics["duration_match"] else "⚠️ 不一致"
    lines.append("📏 基本参数对比")
    lines.append(f"  ├─ 数据大小: {size_match}")
    lines.append(f"  │  ├─ A: {basics['data_size_a']} 字节")
    lines.append(f"  │  └─ B: {basics['data_size_b']} 字节")
    lines.append(f"  └─ 时长: {dur_match}")
    lines.append(f"     ├─ A: {basics['duration_a']} 秒")
    lines.append(f"     └─ B: {basics['duration_b']} 秒")
    if not basics["duration_match"]:
        lines.append(f"     └─ 差异: {basics['duration_diff']} 秒")
    lines.append("")

    # 🔬 逐采样差值分析
    if "error" not in samples:
        lines.append("🔬 逐采样差值分析")
        lines.append(f"  ├─ 对比采样数: {samples['samples_compared']}")
        lines.append(f"  ├─ 差值 RMS: {samples['diff_rms_db']} dB")
        lines.append(f"  ├─ 差值峰值: {samples['diff_peak_db']} dB")
        lines.append(f"  ├─ 最大差异位置: {samples['max_diff_time']} 秒 (采样 #{samples['max_diff_index']})")
        lines.append(f"  │  ├─ A 值: {samples['max_diff_value_a']}")
        lines.append(f"  │  └─ B 值: {samples['max_diff_value_b']}")
        lines.append(f"  └─ 完全相同采样: {samples['identical_ratio']}%")
        lines.append("")

    # 📊 相关性分析
    lines.append("📊 相关性分析")
    pearson = correlation.get("pearson_correlation", 0)
    if pearson > 0.99:
        corr_label = "极高相似"
    elif pearson > 0.95:
        corr_label = "高度相似"
    elif pearson > 0.8:
        corr_label = "较为相似"
    elif pearson > 0.5:
        corr_label = "中等相似"
    else:
        corr_label = "差异较大"
    lines.append(f"  ├─ 皮尔逊相关系数: {pearson} ({corr_label})")
    lag_ms = correlation.get("cross_corr_lag_ms", 0)
    if correlation.get("has_time_offset"):
        lines.append(f"  └─ ⚠️ 时间偏移: {lag_ms} ms ({correlation.get('cross_corr_lag_samples', 0)} 采样)")
    else:
        lines.append(f"  └─ 时间偏移: 无 ({lag_ms} ms)")
    if correlation.get("note"):
        lines.append(f"     └─ {correlation['note']}")
    lines.append("")

    # 📈 频谱差异
    if spectrum.get("note"):
        lines.append("📈 频谱差异")
        lines.append(f"  └─ {spectrum['note']}")
        lines.append("")
    elif "spectrum_diff_rms_db" in spectrum:
        lines.append("📈 频谱差异")
        lines.append(f"  ├─ 频谱差异 RMS: {spectrum['spectrum_diff_rms_db']} dB")
        lines.append(f"  ├─ 最大差异频率: {spectrum['max_spectrum_diff_freq']} Hz "
                     f"({spectrum['max_spectrum_diff_db']} dB)")
        if spectrum.get("band_diffs"):
            lines.append("  └─ 频段差异:")
            band_diffs = spectrum["band_diffs"]
            for i, bd in enumerate(band_diffs):
                prefix = "     └─" if i == len(band_diffs) - 1 else "     ├─"
                lines.append(f"  {prefix} {bd['band']}: {bd['diff_rms_db']} dB")
        lines.append("")

    # 📊 统计对比
    sa = statistics.get("file_a", {})
    sb = statistics.get("file_b", {})
    lines.append("📊 统计对比")
    lines.append(f"  ├─ RMS:  A={sa.get('rms_db', 'N/A')} dB  B={sb.get('rms_db', 'N/A')} dB  "
                 f"(差 {statistics.get('rms_diff_db', 'N/A')} dB)")
    lines.append(f"  ├─ 峰值: A={sa.get('peak_db', 'N/A')} dB  B={sb.get('peak_db', 'N/A')} dB  "
                 f"(差 {statistics.get('peak_diff_db', 'N/A')} dB)")
    lines.append(f"  └─ 直流偏移: A={sa.get('dc_offset_percent', 'N/A')}%  "
                 f"B={sb.get('dc_offset_percent', 'N/A')}%  "
                 f"(差 {statistics.get('dc_diff_percent', 'N/A')}%)")
    lines.append("")

    # 🏆 相似度评分
    lines.append("🏆 相似度评分")
    if similarity == 100:
        sim_icon = "🟢"
        sim_label = "完全相同"
    elif similarity >= 90:
        sim_icon = "🟢"
        sim_label = "极高相似"
    elif similarity >= 70:
        sim_icon = "🟡"
        sim_label = "较为相似"
    elif similarity >= 50:
        sim_icon = "🟠"
        sim_label = "中等差异"
    else:
        sim_icon = "🔴"
        sim_label = "差异显著"

    bar_len = 30
    filled = int(similarity / 100 * bar_len)
    bar = "█" * filled + "░" * (bar_len - filled)
    lines.append(f"  {sim_icon} {similarity}/100 ({sim_label})")
    lines.append(f"  [{bar}]")
    lines.append("")
    lines.append("  评分明细:")
    lines.append(f"    ├─ 采样一致性 (30%): {score_details.get('sample_identity', 0)}")
    lines.append(f"    ├─ 相关性 (30%):     {score_details.get('correlation', 0)}")
    lines.append(f"    ├─ 频谱相似 (20%):   {score_details.get('spectrum', 0)}")
    lines.append(f"    └─ 统计相似 (20%):   {score_details.get('statistics', 0)}")
    lines.append("")
    lines.append(sep)

    return "\n".join(lines)


# ─── 主流程 ─────────────────────────────────────────────────

def build_result_dict(filepath_a, filepath_b, params, basics, samples,
                      correlation, spectrum, statistics, similarity, score_details,
                      wav_info_a=None, wav_info_b=None):
    """构建结构化结果字典，用于 JSON 输出。"""
    return {
        "file_a": filepath_a,
        "file_b": filepath_b,
        "params": params,
        "basics": basics,
        "samples": samples,
        "correlation": correlation,
        "spectrum": spectrum,
        "statistics": statistics,
        "similarity": {
            "score": similarity,
            "details": score_details,
        },
        "wav_info_a": wav_info_a,
        "wav_info_b": wav_info_b,
    }


def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        description="PCM 音频文件对比分析工具 — 对比两个 PCM 文件的差异",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python compare_pcm.py a.pcm b.pcm\n"
               "  python compare_pcm.py a.pcm b.pcm -r 44100 -b 24 -c 2\n"
               "  python compare_pcm.py a.wav b.wav\n"
               "  python compare_pcm.py a.pcm b.pcm --format json\n",
    )
    parser.add_argument("file_a", help="第一个 PCM/WAV 文件路径")
    parser.add_argument("file_b", help="第二个 PCM/WAV 文件路径")
    parser.add_argument(
        "-r", "--sample-rate", type=int, default=16000,
        help="采样率 (Hz)，默认 16000",
    )
    parser.add_argument(
        "-b", "--bit-depth", type=int, default=16, choices=[8, 16, 24, 32],
        help="位深度 (bit)，默认 16",
    )
    parser.add_argument(
        "-c", "--channels", type=int, default=1,
        help="通道数，默认 1 (mono)",
    )
    parser.add_argument(
        "--byte-order", choices=["little", "big"], default="little",
        help="字节序，默认 little-endian",
    )
    parser.add_argument(
        "--encoding", choices=["signed", "unsigned", "float"], default="signed",
        help="编码格式，默认 signed integer",
    )
    parser.add_argument(
        "--format", choices=["text", "json"], default="text",
        dest="output_format",
        help="输出格式: text (默认), json",
    )
    parser.add_argument(
        "--auto-detect", action="store_true", default=True,
        dest="auto_detect",
        help="自动检测 WAV 文件头部 (默认开启)",
    )
    parser.add_argument(
        "--no-auto-detect", action="store_false", dest="auto_detect",
        help="关闭 WAV 文件自动识别",
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    # 检查文件存在性
    for fp in [args.file_a, args.file_b]:
        if not os.path.exists(fp):
            print(f"错误: 文件不存在: {fp}", file=sys.stderr)
            sys.exit(1)
        if os.path.getsize(fp) == 0:
            print(f"错误: 文件大小为 0: {fp}", file=sys.stderr)
            sys.exit(1)

    sample_rate = args.sample_rate
    bit_depth = args.bit_depth
    channels = args.channels
    byte_order = args.byte_order
    encoding = args.encoding

    data_offset_a = 0
    data_size_a = None
    data_offset_b = 0
    data_size_b = None
    wav_info_a = None
    wav_info_b = None

    # WAV 自动识别
    if args.auto_detect:
        is_wav_a, detected_a = detect_wav_header(args.file_a)
        if is_wav_a and detected_a.get("data_offset"):
            wav_info_a = detected_a
            sample_rate = detected_a.get("sample_rate", sample_rate)
            bit_depth = detected_a.get("bit_depth", bit_depth)
            channels = detected_a.get("channels", channels)
            byte_order = "little"
            if detected_a.get("encoding"):
                encoding = detected_a["encoding"]
            data_offset_a = detected_a["data_offset"]
            data_size_a = detected_a.get("data_size")

        is_wav_b, detected_b = detect_wav_header(args.file_b)
        if is_wav_b and detected_b.get("data_offset"):
            wav_info_b = detected_b
            # 文件 B 使用自己的偏移，但参数以 A 为准（或 B 自己的）
            data_offset_b = detected_b["data_offset"]
            data_size_b = detected_b.get("data_size")

    params = {
        "sample_rate": sample_rate,
        "bit_depth": bit_depth,
        "channels": channels,
        "byte_order": byte_order,
        "encoding": encoding,
    }

    # 读取音频数据
    try:
        data_a, mono_a = read_pcm_data(
            args.file_a, bit_depth, channels, byte_order, encoding,
            data_offset=data_offset_a, data_size=data_size_a,
        )
    except Exception as e:
        print(f"错误: 读取文件 A 失败: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        data_b, mono_b = read_pcm_data(
            args.file_b, bit_depth, channels, byte_order, encoding,
            data_offset=data_offset_b, data_size=data_size_b,
        )
    except Exception as e:
        print(f"错误: 读取文件 B 失败: {e}", file=sys.stderr)
        sys.exit(1)

    # 执行各项对比分析
    basics = compare_basics(
        args.file_a, args.file_b, sample_rate, bit_depth, channels,
        data_offset_a, data_size_a, data_offset_b, data_size_b,
    )
    samples = compare_samples(mono_a, mono_b, sample_rate, bit_depth)
    correlation = compare_correlation(mono_a, mono_b, sample_rate)
    spectrum = compare_spectrum(mono_a, mono_b, sample_rate, bit_depth)
    statistics = compare_statistics(mono_a, mono_b, bit_depth, sample_rate)

    # 计算相似度评分
    similarity, score_details = calculate_similarity_score(
        basics, samples, correlation, spectrum, statistics,
    )

    # 输出结果
    if args.output_format == "json":
        result = build_result_dict(
            args.file_a, args.file_b, params, basics, samples,
            correlation, spectrum, statistics, similarity, score_details,
            wav_info_a, wav_info_b,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        report = generate_report(
            args.file_a, args.file_b, basics, samples, correlation,
            spectrum, statistics, similarity, score_details,
            wav_info_a, wav_info_b, params,
        )
        print(report)

    # 退出码: 0=完全相同, 1=有差异
    sys.exit(0 if similarity == 100 else 1)


if __name__ == "__main__":
    main()
