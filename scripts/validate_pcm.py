#!/usr/bin/env python3
"""
PCM 音频文件验证工具

全面检测 PCM 音频文件的完整性和质量，包括：
- 文件基础校验（大小、对齐、时长）
- 音频数据完整性检查（静音、削波、突变）
- 音频统计信息分析（RMS、峰值、直流偏移等）
- 常见格式问题检测（字节序、位深度）
- 频谱分析（FFT、主频、工频干扰、有效带宽）
- SNR 估算（信噪比）
- 帧级别分析（能量突变、周期性静音、活跃帧比例）
- WAV 文件自动识别与头部跳过
- JSON / CSV 输出格式
- 批量检测支持

用法:
    python validate_pcm.py <file.pcm> [options]
    python validate_pcm.py *.pcm --format json
    python validate_pcm.py file1.pcm file2.pcm --summary-only

默认参数: 16000 Hz, 16 bit, 1 通道, little-endian, signed integer
"""

import argparse
import glob
import json
import os
import sys
import struct
import math
from datetime import datetime

from pcm_common import HAS_NUMPY, detect_wav_header, read_pcm_data

if HAS_NUMPY:
    import numpy as np


# ─── 检测模块 ───────────────────────────────────────────────

def check_file_basics(filepath, sample_rate, bit_depth, channels, data_offset=0, data_size=None):
    """文件基础校验：存在性、大小、对齐、时长。"""
    results = {}

    if not os.path.exists(filepath):
        return {"error": f"文件不存在: {filepath}"}

    file_size = os.path.getsize(filepath)
    actual_data_size = data_size if data_size else (file_size - data_offset)

    results["file_size_bytes"] = file_size
    results["data_size_bytes"] = actual_data_size
    if file_size < 1024 * 1024:
        results["file_size_readable"] = f"{file_size / 1024:.2f} KB"
    else:
        results["file_size_readable"] = f"{file_size / (1024 * 1024):.2f} MB"

    if file_size == 0:
        results["error"] = "文件大小为 0 字节"
        return results

    if actual_data_size <= 0:
        results["error"] = "音频数据大小为 0 字节"
        return results

    bytes_per_sample = bit_depth // 8
    block_align = bytes_per_sample * channels

    remainder = actual_data_size % block_align
    results["alignment_ok"] = remainder == 0
    if not results["alignment_ok"]:
        results["alignment_warning"] = (
            f"数据大小 {actual_data_size} 不能被 block_align({block_align}) 整除，"
            f"余 {remainder} 字节，数据可能被截断"
        )

    duration = actual_data_size / (sample_rate * block_align)
    results["duration_seconds"] = round(duration, 4)
    minutes = int(duration // 60)
    secs = duration % 60
    results["duration_readable"] = f"{minutes}分{secs:.2f}秒"
    results["duration_reasonable"] = 0.01 <= duration <= 86400

    return results


def check_audio_integrity(mono, sample_rate, bit_depth):
    """音频数据完整性检查：静音、削波、突变。"""
    results = {}
    max_val = 2 ** (bit_depth - 1) - 1
    min_val = -(2 ** (bit_depth - 1))

    if HAS_NUMPY:
        mono_arr = mono if isinstance(mono, np.ndarray) else np.array(mono)

        # 全静音检测
        results["is_all_silence"] = bool(np.all(mono_arr == 0))

        silence_threshold = max_val * 0.001  # -60dB
        is_silent = np.abs(mono_arr) < silence_threshold

        # 头部静音
        leading = 0
        for v in is_silent:
            if v:
                leading += 1
            else:
                break
        results["leading_silence_seconds"] = round(leading / sample_rate, 4)

        # 尾部静音
        trailing = 0
        for v in reversed(is_silent):
            if v:
                trailing += 1
            else:
                break
        results["trailing_silence_seconds"] = round(trailing / sample_rate, 4)

        # 削波检测
        clip_count = int(np.sum((mono_arr >= max_val) | (mono_arr <= min_val)))
        results["clipping_samples"] = clip_count
        results["clipping_ratio"] = (
            round(clip_count / len(mono_arr) * 100, 4) if len(mono_arr) > 0 else 0
        )
        results["has_clipping"] = results["clipping_ratio"] > 0.1

        # 突变检测
        diff = np.diff(mono_arr)
        glitch_threshold = max_val * 0.8
        glitch_count = int(np.sum(np.abs(diff) > glitch_threshold))
        results["glitch_count"] = glitch_count
        results["has_glitches"] = glitch_count > 0
    else:
        # 纯 Python 回退
        results["is_all_silence"] = all(v == 0 for v in mono)
        silence_threshold = max_val * 0.001
        leading = 0
        for v in mono:
            if abs(v) < silence_threshold:
                leading += 1
            else:
                break
        results["leading_silence_seconds"] = round(leading / sample_rate, 4)
        trailing = 0
        for v in reversed(mono):
            if abs(v) < silence_threshold:
                trailing += 1
            else:
                break
        results["trailing_silence_seconds"] = round(trailing / sample_rate, 4)
        clip_count = sum(1 for v in mono if v >= max_val or v <= min_val)
        results["clipping_samples"] = clip_count
        results["clipping_ratio"] = (
            round(clip_count / len(mono) * 100, 4) if len(mono) > 0 else 0
        )
        results["has_clipping"] = results["clipping_ratio"] > 0.1
        glitch_threshold = max_val * 0.8
        glitch_count = 0
        for i in range(1, len(mono)):
            if abs(mono[i] - mono[i - 1]) > glitch_threshold:
                glitch_count += 1
        results["glitch_count"] = glitch_count
        results["has_glitches"] = glitch_count > 0

    return results


def analyze_audio_statistics(mono, bit_depth, sample_rate):
    """音频统计信息分析：RMS、峰值、峰值因数、直流偏移、零交叉率。"""
    max_val = 2 ** (bit_depth - 1)
    results = {}

    if HAS_NUMPY:
        float_data = np.array(mono, dtype=np.float64) / max_val

        rms = float(np.sqrt(np.mean(float_data ** 2)))
        results["rms"] = round(rms, 6)
        results["rms_db"] = round(20 * math.log10(rms + 1e-10), 2)

        peak = float(np.max(np.abs(float_data)))
        results["peak"] = round(peak, 6)
        results["peak_db"] = round(20 * math.log10(peak + 1e-10), 2)

        crest_factor = peak / (rms + 1e-10)
        results["crest_factor"] = round(crest_factor, 2)
        results["crest_factor_db"] = round(20 * math.log10(crest_factor + 1e-10), 2)

        dc_offset = float(np.mean(float_data))
        results["dc_offset"] = round(dc_offset, 6)
        results["dc_offset_percent"] = round(abs(dc_offset) * 100, 4)
        results["has_dc_offset"] = abs(dc_offset) > 0.01

        zero_crossings = int(np.sum(np.diff(np.sign(float_data)) != 0))
        zcr = zero_crossings / len(float_data) * sample_rate
        results["zero_crossing_rate"] = round(zcr, 2)
    else:
        float_data = [v / max_val for v in mono]
        n = len(float_data)

        rms = math.sqrt(sum(v ** 2 for v in float_data) / max(n, 1))
        results["rms"] = round(rms, 6)
        results["rms_db"] = round(20 * math.log10(rms + 1e-10), 2)

        peak = max(abs(v) for v in float_data) if float_data else 0
        results["peak"] = round(peak, 6)
        results["peak_db"] = round(20 * math.log10(peak + 1e-10), 2)

        crest_factor = peak / (rms + 1e-10)
        results["crest_factor"] = round(crest_factor, 2)
        results["crest_factor_db"] = round(20 * math.log10(crest_factor + 1e-10), 2)

        dc_offset = sum(float_data) / max(n, 1)
        results["dc_offset"] = round(dc_offset, 6)
        results["dc_offset_percent"] = round(abs(dc_offset) * 100, 4)
        results["has_dc_offset"] = abs(dc_offset) > 0.01

        zero_crossings = 0
        for i in range(1, n):
            if (float_data[i] >= 0) != (float_data[i - 1] >= 0):
                zero_crossings += 1
        zcr = zero_crossings / max(n, 1) * sample_rate
        results["zero_crossing_rate"] = round(zcr, 2)

    return results


def analyze_spectrum(mono, sample_rate, bit_depth):
    """
    频谱分析模块：FFT、主频、工频干扰检测、有效带宽、频谱空洞。
    需要 numpy，不可用时返回空结果。
    """
    if not HAS_NUMPY:
        return {}

    results = {}
    max_val = 2 ** (bit_depth - 1)
    float_data = np.array(mono, dtype=np.float64) / max_val

    n = len(float_data)
    if n < 64:
        results["note"] = "数据太短，无法进行频谱分析"
        return results

    # 应用汉宁窗减少频谱泄漏
    window = np.hanning(n)
    windowed = float_data * window

    # FFT
    fft_result = np.fft.rfft(windowed)
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
    # 功率谱密度 (PSD)
    psd = np.abs(fft_result) ** 2 / n
    # 转换为 dB
    psd_db = 10 * np.log10(psd + 1e-20)

    results["psd_min_db"] = round(float(np.min(psd_db)), 2)
    results["psd_max_db"] = round(float(np.max(psd_db)), 2)

    # 前 5 个主要频率分量
    # 排除直流分量 (index 0)
    if len(psd) > 1:
        psd_no_dc = psd[1:].copy()
        freqs_no_dc = freqs[1:]
        top_k = min(5, len(psd_no_dc))
        top_indices = np.argsort(psd_no_dc)[-top_k:][::-1]
        dominant_frequencies = []
        for idx in top_indices:
            freq = float(freqs_no_dc[idx])
            amplitude_db = round(10 * math.log10(psd_no_dc[idx] + 1e-20), 2)
            dominant_frequencies.append({
                "frequency_hz": round(freq, 2),
                "amplitude_db": amplitude_db,
            })
        results["dominant_frequencies"] = dominant_frequencies
    else:
        results["dominant_frequencies"] = []

    # 工频干扰检测 (50Hz / 60Hz)
    noise_floor_db = float(np.median(psd_db[1:])) if len(psd_db) > 1 else -100
    results["noise_floor_db"] = round(noise_floor_db, 2)

    power_line_noise = []
    for target_freq in [50, 60]:
        # 在 ±5Hz 范围内搜索峰值
        mask = (freqs >= target_freq - 5) & (freqs <= target_freq + 5)
        if np.any(mask):
            peak_idx = np.argmax(psd_db[mask])
            peak_db = float(psd_db[mask][peak_idx])
            peak_freq = float(freqs[mask][peak_idx])
            if peak_db > noise_floor_db + 20:
                power_line_noise.append({
                    "target_hz": target_freq,
                    "detected_hz": round(peak_freq, 2),
                    "level_db": round(peak_db, 2),
                    "above_floor_db": round(peak_db - noise_floor_db, 2),
                })

    results["has_power_line_noise"] = len(power_line_noise) > 0
    results["power_line_noise"] = power_line_noise

    # 有效带宽 (-3dB 带宽)
    max_psd_db = float(np.max(psd_db[1:])) if len(psd_db) > 1 else 0
    threshold_3db = max_psd_db - 3
    above_3db = freqs[psd_db >= threshold_3db]
    if len(above_3db) > 0:
        results["effective_bandwidth_hz"] = round(float(above_3db[-1] - above_3db[0]), 2)
        results["bandwidth_low_hz"] = round(float(above_3db[0]), 2)
        results["bandwidth_high_hz"] = round(float(above_3db[-1]), 2)
    else:
        results["effective_bandwidth_hz"] = 0
        results["bandwidth_low_hz"] = 0
        results["bandwidth_high_hz"] = 0

    # 频谱空洞检测（连续频段能量异常低）
    spectral_holes = []
    if len(psd_db) > 10:
        # 将频谱分成若干频段，检测能量异常低的连续段
        bin_width = freqs[1] - freqs[0] if len(freqs) > 1 else 1
        segment_size = max(1, int(100 / bin_width))  # 约 100Hz 一段
        hole_threshold = noise_floor_db - 10  # 比底噪还低 10dB

        i = 1  # 跳过直流
        while i < len(psd_db):
            seg_end = min(i + segment_size, len(psd_db))
            seg_mean = float(np.mean(psd_db[i:seg_end]))
            if seg_mean < hole_threshold:
                hole_start = float(freqs[i])
                # 扩展到连续低能量区域
                j = seg_end
                while j < len(psd_db):
                    next_end = min(j + segment_size, len(psd_db))
                    if float(np.mean(psd_db[j:next_end])) < hole_threshold:
                        j = next_end
                    else:
                        break
                hole_end = float(freqs[min(j - 1, len(freqs) - 1)])
                if hole_end - hole_start >= 200:  # 至少 200Hz 宽才算空洞
                    spectral_holes.append({
                        "start_hz": round(hole_start, 2),
                        "end_hz": round(hole_end, 2),
                        "mean_level_db": round(seg_mean, 2),
                    })
                i = j
            else:
                i = seg_end

    results["spectral_holes"] = spectral_holes
    results["has_spectral_holes"] = len(spectral_holes) > 0

    return results

def analyze_thd(mono, sample_rate, bit_depth):
    """
    谐波失真 (THD) 分析模块：检测基频并计算总谐波失真。
    需要 numpy，不可用时返回提示信息。
    """
    if not HAS_NUMPY:
        return {"note": "numpy 不可用，跳过 THD 分析"}

    max_val = 2 ** (bit_depth - 1)
    n = len(mono) if not isinstance(mono, np.ndarray) else mono.shape[0]

    if n < 64:
        return {"note": "数据太短（< 64 采样），无法进行 THD 分析"}

    float_data = np.array(mono, dtype=np.float64) / max_val

    # 全静音检测
    if np.all(float_data == 0) or np.max(np.abs(float_data)) < 1e-10:
        return {"note": "信号为静音，无法进行 THD 分析"}

    # 应用汉宁窗并计算 FFT
    window = np.hanning(n)
    windowed = float_data * window
    fft_result = np.fft.rfft(windowed)
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
    magnitude = np.abs(fft_result)

    # 排除直流分量，寻找基频（最高峰）
    if len(magnitude) < 2:
        return {"note": "频谱数据不足，无法检测基频"}

    mag_no_dc = magnitude[1:].copy()
    freqs_no_dc = freqs[1:]

    fundamental_idx = int(np.argmax(mag_no_dc))
    fundamental_mag = mag_no_dc[fundamental_idx]
    fundamental_freq = float(freqs_no_dc[fundamental_idx])

    if fundamental_mag < 1e-10:
        return {"note": "未检测到明显基频，信号可能为噪声"}

    fundamental_db = round(20 * math.log10(fundamental_mag + 1e-20), 2)

    # 基频功率
    fundamental_power = fundamental_mag ** 2

    # 寻找 2~10 次谐波并计算谐波功率
    harmonic_power_sum = 0.0
    harmonics_list = []
    nyquist = sample_rate / 2.0
    freq_resolution = freqs[1] - freqs[0] if len(freqs) > 1 else 1.0

    for h in range(2, 11):
        h_freq = fundamental_freq * h
        if h_freq >= nyquist:
            break
        # 在谐波频率 ±1 个频率分辨率范围内搜索峰值
        search_range = max(1, int(freq_resolution))
        h_idx_center = int(round(h_freq / freq_resolution))
        # 索引范围（在 mag_no_dc 中，偏移 1）
        idx_low = max(0, h_idx_center - 1 - 1)
        idx_high = min(len(mag_no_dc) - 1, h_idx_center - 1 + 1)

        if idx_low > idx_high or idx_high < 0:
            continue

        local_peak_idx = idx_low + int(np.argmax(mag_no_dc[idx_low:idx_high + 1]))
        h_mag = mag_no_dc[local_peak_idx]
        h_freq_actual = float(freqs_no_dc[local_peak_idx])
        h_db = round(20 * math.log10(h_mag + 1e-20), 2)

        harmonic_power_sum += h_mag ** 2
        harmonics_list.append({
            "harmonic": h,
            "frequency_hz": round(h_freq_actual, 2),
            "amplitude_db": h_db,
        })

    # THD = sqrt(谐波功率之和) / 基频幅度 * 100
    thd_ratio = math.sqrt(harmonic_power_sum) / (fundamental_mag + 1e-20)
    thd_percent = round(thd_ratio * 100, 2)
    thd_db = round(20 * math.log10(thd_ratio + 1e-20), 2)

    # THD+N = sqrt(总功率 - 基频功率) / 基频幅度 * 100
    total_power = float(np.sum(mag_no_dc ** 2))
    noise_and_harmonics_power = max(0, total_power - fundamental_power)
    thd_n_ratio = math.sqrt(noise_and_harmonics_power) / (fundamental_mag + 1e-20)
    thd_n_percent = round(thd_n_ratio * 100, 2)
    thd_n_db = round(20 * math.log10(thd_n_ratio + 1e-20), 2)

    return {
        "fundamental_hz": round(fundamental_freq, 2),
        "fundamental_db": fundamental_db,
        "thd_percent": thd_percent,
        "thd_db": thd_db,
        "thd_plus_n_percent": thd_n_percent,
        "thd_plus_n_db": thd_n_db,
        "harmonics": harmonics_list,
        "has_high_thd": thd_percent > 1.0,
    }


def analyze_a_weighting(mono, sample_rate, bit_depth):
    """
    A 加权分析模块：按 IEC 61672 标准计算 A 加权 RMS 电平。
    A 加权近似人耳对不同频率的灵敏度。
    需要 numpy，不可用时返回提示信息。
    """
    if not HAS_NUMPY:
        return {"note": "numpy 不可用，跳过 A 加权分析"}

    max_val = 2 ** (bit_depth - 1)
    n = len(mono) if not isinstance(mono, np.ndarray) else mono.shape[0]

    if n < 64:
        return {"note": "数据太短（< 64 采样），无法进行 A 加权分析"}

    float_data = np.array(mono, dtype=np.float64) / max_val

    # 全静音检测
    if np.all(float_data == 0) or np.max(np.abs(float_data)) < 1e-10:
        return {"note": "信号为静音，无法进行 A 加权分析"}

    # 未加权 RMS
    rms_unweighted = float(np.sqrt(np.mean(float_data ** 2)))
    rms_db_unweighted = round(20 * math.log10(rms_unweighted + 1e-20), 2)

    # 计算 FFT
    fft_result = np.fft.rfft(float_data)
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)

    # 计算 A 加权滤波器（IEC 61672 标准）
    # 避免直流分量除零
    f = freqs.copy()
    f[0] = 1e-10  # 避免 f=0 时除零

    f2 = f ** 2
    # Ra(f) 分子分母
    numerator = (12194.0 ** 2) * (f2 ** 2)
    denominator = ((f2 + 20.6 ** 2) *
                   np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) *
                   (f2 + 12194.0 ** 2))

    ra = numerator / (denominator + 1e-20)
    # A(f) in dB，归一化使 1kHz = 0dB
    a_weight_db = 20 * np.log10(ra + 1e-20) + 2.0
    # 转回线性增益
    a_weight_linear = 10 ** (a_weight_db / 20.0)

    # 在频域应用 A 加权
    weighted_fft = fft_result * a_weight_linear

    # 逆 FFT 得到 A 加权时域信号
    weighted_signal = np.fft.irfft(weighted_fft, n=n)

    # A 加权 RMS
    rms_a_weighted = float(np.sqrt(np.mean(weighted_signal ** 2)))
    rms_dba = round(20 * math.log10(rms_a_weighted + 1e-20), 2)

    # A 加权修正量
    correction = round(rms_dba - rms_db_unweighted, 2)

    return {
        "rms_dba": rms_dba,
        "rms_db_unweighted": rms_db_unweighted,
        "a_weight_correction_db": correction,
    }



def estimate_snr(mono, sample_rate, bit_depth, frame_ms=20):
    """
    SNR 估算模块：基于信号段和静音段估算信噪比。
    frame_ms: 帧长度（毫秒）。
    """
    max_val = 2 ** (bit_depth - 1)
    results = {}

    frame_size = int(sample_rate * frame_ms / 1000)
    if frame_size < 1:
        results["snr_db"] = None
        results["note"] = "帧大小为 0，无法估算 SNR"
        return results

    if HAS_NUMPY:
        float_data = np.array(mono, dtype=np.float64) / max_val
    else:
        float_data = [v / max_val for v in mono]

    n = len(float_data)
    if n < frame_size:
        results["snr_db"] = None
        results["note"] = "数据太短，无法估算 SNR"
        return results

    num_frames = n // frame_size
    # 静音阈值: RMS < -50dB => RMS < 10^(-50/20) ≈ 0.00316
    silence_threshold = 10 ** (-50.0 / 20)

    signal_rms_values = []
    noise_rms_values = []

    for i in range(num_frames):
        start = i * frame_size
        end = start + frame_size
        if HAS_NUMPY:
            frame = float_data[start:end]
            frame_rms = float(np.sqrt(np.mean(frame ** 2)))
        else:
            frame = float_data[start:end]
            frame_rms = math.sqrt(sum(v ** 2 for v in frame) / len(frame))

        if frame_rms < silence_threshold:
            noise_rms_values.append(frame_rms)
        else:
            signal_rms_values.append(frame_rms)

    if signal_rms_values:
        if HAS_NUMPY:
            signal_rms = float(np.mean(signal_rms_values))
        else:
            signal_rms = sum(signal_rms_values) / len(signal_rms_values)
    else:
        results["snr_db"] = None
        results["note"] = "未检测到信号段"
        return results

    if noise_rms_values:
        if HAS_NUMPY:
            noise_rms = float(np.mean(noise_rms_values))
        else:
            noise_rms = sum(noise_rms_values) / len(noise_rms_values)
    else:
        # 没有静音段，用最低能量帧估算底噪
        all_rms = signal_rms_values  # 所有帧都是信号帧
        if HAS_NUMPY:
            all_rms_sorted = sorted(all_rms)
        else:
            all_rms_sorted = sorted(all_rms)
        # 取最低 10% 帧的平均 RMS 作为底噪估算
        bottom_count = max(1, len(all_rms_sorted) // 10)
        noise_rms = sum(all_rms_sorted[:bottom_count]) / bottom_count
        results["noise_estimated_from"] = "lowest_energy_frames"

    if noise_rms > 1e-10:
        snr = 20 * math.log10(signal_rms / noise_rms)
        results["snr_db"] = round(snr, 2)
    else:
        results["snr_db"] = None
        results["note"] = "噪声功率过低，无法计算 SNR"

    results["signal_rms"] = round(signal_rms, 6)
    results["noise_rms"] = round(noise_rms, 6)
    results["signal_frames"] = len(signal_rms_values)
    results["noise_frames"] = len(noise_rms_values)

    return results


def analyze_frames(mono, sample_rate, bit_depth, frame_ms=20):
    """
    帧级别分析模块：逐帧分析能量、突变、周期性静音、活跃帧比例。
    frame_ms: 帧长度（毫秒），默认 20ms。
    """
    max_val = 2 ** (bit_depth - 1)
    results = {}

    frame_size = int(sample_rate * frame_ms / 1000)
    if frame_size < 1:
        results["note"] = "帧大小为 0，无法进行帧分析"
        return results

    n = len(mono) if not HAS_NUMPY else len(mono)
    if n < frame_size:
        results["note"] = "数据太短，无法进行帧分析"
        return results

    num_frames = n // frame_size
    results["frame_size_samples"] = frame_size
    results["frame_duration_ms"] = frame_ms
    results["total_frames"] = num_frames

    # 计算每帧 RMS (dB)
    frame_rms_db = []
    silence_threshold_db = -50  # 静音阈值

    if HAS_NUMPY:
        float_data = np.array(mono, dtype=np.float64) / max_val
        for i in range(num_frames):
            start = i * frame_size
            end = start + frame_size
            frame = float_data[start:end]
            rms = float(np.sqrt(np.mean(frame ** 2)))
            rms_db = 20 * math.log10(rms + 1e-10)
            frame_rms_db.append(rms_db)
    else:
        for i in range(num_frames):
            start = i * frame_size
            end = start + frame_size
            frame = mono[start:end]
            rms = math.sqrt(sum((v / max_val) ** 2 for v in frame) / len(frame))
            rms_db = 20 * math.log10(rms + 1e-10)
            frame_rms_db.append(rms_db)

    # 检测能量突变帧（相邻帧能量差超过 20dB）
    energy_jumps = []
    for i in range(1, len(frame_rms_db)):
        diff = abs(frame_rms_db[i] - frame_rms_db[i - 1])
        if diff > 20:
            energy_jumps.append({
                "frame_index": i,
                "time_seconds": round(i * frame_ms / 1000, 4),
                "energy_diff_db": round(diff, 2),
                "from_db": round(frame_rms_db[i - 1], 2),
                "to_db": round(frame_rms_db[i], 2),
            })
    results["energy_jump_count"] = len(energy_jumps)
    results["energy_jumps"] = energy_jumps[:20]  # 最多报告 20 个
    results["has_energy_jumps"] = len(energy_jumps) > 0

    # 检测周期性静音（可能是缓冲区溢出/丢包）
    silent_frames = []
    for i, rms_db in enumerate(frame_rms_db):
        if rms_db < silence_threshold_db:
            silent_frames.append(i)

    periodic_silence = False
    silence_intervals = []
    if len(silent_frames) >= 3:
        # 计算静音帧之间的间隔
        for i in range(1, len(silent_frames)):
            interval = silent_frames[i] - silent_frames[i - 1]
            if interval > 1:  # 排除连续静音帧
                silence_intervals.append(interval)

        # 检查间隔是否有周期性（标准差 < 均值的 20%）
        if len(silence_intervals) >= 2:
            if HAS_NUMPY:
                mean_interval = float(np.mean(silence_intervals))
                std_interval = float(np.std(silence_intervals))
            else:
                mean_interval = sum(silence_intervals) / len(silence_intervals)
                variance = sum((x - mean_interval) ** 2 for x in silence_intervals) / len(silence_intervals)
                std_interval = math.sqrt(variance)

            if mean_interval > 0 and std_interval / mean_interval < 0.2:
                periodic_silence = True
                results["periodic_silence_interval_frames"] = round(mean_interval, 2)
                results["periodic_silence_interval_ms"] = round(mean_interval * frame_ms, 2)

    results["has_periodic_silence"] = periodic_silence
    results["silent_frame_count"] = len(silent_frames)

    # 活跃帧比例
    active_frames = sum(1 for rms_db in frame_rms_db if rms_db >= silence_threshold_db)
    results["active_frames"] = active_frames
    results["active_ratio"] = round(active_frames / max(num_frames, 1), 4)

    # 帧能量统计
    if frame_rms_db:
        results["frame_rms_min_db"] = round(min(frame_rms_db), 2)
        results["frame_rms_max_db"] = round(max(frame_rms_db), 2)
        if HAS_NUMPY:
            results["frame_rms_mean_db"] = round(float(np.mean(frame_rms_db)), 2)
        else:
            results["frame_rms_mean_db"] = round(sum(frame_rms_db) / len(frame_rms_db), 2)

    return results


def detect_format_issues(filepath, sample_rate, bit_depth, channels, byte_order,
                         data_offset=0, data_size=None):
    """格式问题检测：字节序、位深度、通道交错。"""
    results = {}

    if not HAS_NUMPY:
        results["note"] = "numpy 不可用，跳过格式问题检测"
        return results

    file_size = os.path.getsize(filepath)
    actual_data_size = data_size if data_size else (file_size - data_offset)

    def _read_as_dtype(dtype_str):
        if data_offset > 0:
            with open(filepath, "rb") as f:
                f.seek(data_offset)
                raw = f.read(actual_data_size)
            return np.frombuffer(raw, dtype=dtype_str)
        else:
            return np.fromfile(filepath, dtype=dtype_str)

    # 字节序检测（16bit 及以上）
    if bit_depth >= 16 and bit_depth != 24:
        bytes_per_sample = bit_depth // 8
        data_le = _read_as_dtype(f"<i{bytes_per_sample}")
        data_be = _read_as_dtype(f">i{bytes_per_sample}")

        if len(data_le) > 0 and len(data_be) > 0:
            rms_le = float(np.sqrt(np.mean(data_le.astype(np.float64) ** 2)))
            rms_be = float(np.sqrt(np.mean(data_be.astype(np.float64) ** 2)))

            max_possible = 2 ** (bit_depth - 1)
            ratio_le = rms_le / max_possible
            ratio_be = rms_be / max_possible

            results["rms_little_endian"] = round(rms_le, 2)
            results["rms_big_endian"] = round(rms_be, 2)

            if ratio_le > 0.9 and ratio_be < 0.5:
                results["byte_order_warning"] = (
                    "以 little-endian 解析的 RMS 异常高，可能实际为 big-endian"
                )
            elif ratio_be > 0.9 and ratio_le < 0.5:
                results["byte_order_warning"] = (
                    "以 big-endian 解析的 RMS 异常高，可能实际为 little-endian"
                )
            else:
                results["byte_order_ok"] = True

    # 位深度检测（16bit 场景）
    if bit_depth == 16:
        data = _read_as_dtype(np.int16)
        if len(data) > 0:
            if np.all(np.abs(data) <= 127):
                results["bit_depth_warning"] = "所有采样值都在 8bit 范围内，可能实际为 8bit 数据"
            else:
                if data_offset > 0:
                    with open(filepath, "rb") as f:
                        f.seek(data_offset)
                        raw = np.frombuffer(f.read(actual_data_size), dtype=np.uint8)
                else:
                    raw = np.fromfile(filepath, dtype=np.uint8)
                if len(raw) >= 2:
                    high_bytes = raw[1::2] if byte_order == "little" else raw[0::2]
                    if np.all(high_bytes == 0) or np.all(high_bytes == 0xFF):
                        results["bit_depth_warning"] = "高字节全为相同值，数据可能实际为 8bit"

    if "bit_depth_warning" not in results:
        results["bit_depth_ok"] = True
    if "byte_order_warning" not in results and "byte_order_ok" not in results:
        results["byte_order_ok"] = True

    # 通道检测（多通道）
    if channels > 1 and bit_depth != 24:
        bytes_per_sample = bit_depth // 8
        endian_char = "<" if byte_order == "little" else ">"
        dtype_str = f"{endian_char}i{bytes_per_sample}"
        data = _read_as_dtype(dtype_str)
        trim_len = len(data) - (len(data) % channels)
        if trim_len > 0:
            data = data[:trim_len].reshape(-1, channels)
            # 检查各通道是否完全相同
            all_same = all(
                np.array_equal(data[:, 0], data[:, c]) for c in range(1, channels)
            )
            if all_same:
                results["channel_warning"] = "所有通道数据完全相同，可能实际为单声道"
            else:
                results["channel_ok"] = True
        else:
            results["channel_ok"] = True
    else:
        results["channel_ok"] = True

    return results


# ─── 报告生成 ───────────────────────────────────────────────

def generate_report(filepath, params, basics, integrity, statistics, format_issues,
                    spectrum=None, snr=None, frames=None, wav_info=None,
                    thd=None, a_weight=None):
    """生成结构化检测报告。"""
    lines = []
    sep = "═" * 47

    lines.append("")
    lines.append(sep)
    lines.append("       PCM 音频文件检测报告")
    lines.append(sep)
    lines.append("")

    # 📁 文件信息
    lines.append("📁 文件信息")
    lines.append(f"  ├─ 文件路径: {filepath}")
    lines.append(f"  ├─ 文件大小: {basics.get('file_size_readable', 'N/A')}")
    if wav_info:
        lines.append(f"  ├─ 文件格式: WAV (自动识别，已跳过头部)")
    lines.append(f"  └─ 检测时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    # 🎵 PCM 参数
    ch_label = "mono" if params["channels"] == 1 else f"{params['channels']}ch"
    lines.append("🎵 PCM 参数")
    lines.append(f"  ├─ 采样率: {params['sample_rate']} Hz")
    lines.append(f"  ├─ 位深度: {params['bit_depth']} bit")
    lines.append(f"  ├─ 通道数: {params['channels']} ({ch_label})")
    lines.append(f"  ├─ 字节序: {params['byte_order']}-endian")
    lines.append(f"  └─ 编码: {params['encoding']}")
    if wav_info:
        lines.append(f"     └─ (参数由 WAV 头部自动获取)")
    lines.append("")

    if "error" in basics:
        lines.append(f"❌ 错误: {basics['error']}")
        lines.append(sep)
        return "\n".join(lines)

    # ⏱ 时长信息
    align_icon = "✅ 正常" if basics.get("alignment_ok") else "⚠️ 异常"
    lines.append("⏱ 时长信息")
    lines.append(f"  ├─ 计算时长: {basics.get('duration_readable', 'N/A')}")
    lines.append(f"  └─ 数据对齐: {align_icon}")
    if not basics.get("alignment_ok"):
        lines.append(f"     └─ {basics.get('alignment_warning', '')}")
    if not basics.get("duration_reasonable", True):
        lines.append("     └─ ⚠️ 时长异常，请确认 PCM 参数是否正确")
    lines.append("")

    # 📊 音频统计
    if statistics:
        lines.append("📊 音频统计")
        lines.append(f"  ├─ RMS: {statistics.get('rms_db', 'N/A')} dB")
        lines.append(f"  ├─ 峰值: {statistics.get('peak_db', 'N/A')} dB")
        lines.append(f"  ├─ 峰值因数: {statistics.get('crest_factor_db', 'N/A')} dB")
        dc_pct = statistics.get("dc_offset_percent", 0)
        dc_icon = "⚠️" if statistics.get("has_dc_offset") else ""
        lines.append(f"  ├─ 直流偏移: {dc_pct}% {dc_icon}")
        lines.append(f"  ├─ 零交叉率: {statistics.get('zero_crossing_rate', 'N/A')} Hz")
        # SNR 字段
        if snr and snr.get("snr_db") is not None:
            lines.append(f"  └─ 信噪比 (SNR): {snr['snr_db']} dB")
        elif snr and snr.get("note"):
            lines.append(f"  └─ 信噪比 (SNR): N/A ({snr['note']})")
        else:
            lines.append(f"  └─ 信噪比 (SNR): N/A")
        lines.append("")

    # 🔍 完整性检查
    if integrity:
        silence_icon = "❌ 是" if integrity.get("is_all_silence") else "✅ 否"
        clip_icon = (
            f"⚠️ 检测到 ({integrity.get('clipping_ratio', 0)}%)"
            if integrity.get("has_clipping")
            else "✅ 无"
        )
        glitch_icon = (
            f"⚠️ 检测到 ({integrity.get('glitch_count', 0)} 处)"
            if integrity.get("has_glitches")
            else "✅ 无"
        )
        lines.append("🔍 完整性检查")
        lines.append(f"  ├─ 全静音: {silence_icon}")
        lines.append(f"  ├─ 头部静音: {integrity.get('leading_silence_seconds', 0)} 秒")
        lines.append(f"  ├─ 尾部静音: {integrity.get('trailing_silence_seconds', 0)} 秒")
        lines.append(f"  ├─ 削波: {clip_icon}")
        lines.append(f"  └─ 突变: {glitch_icon}")
        lines.append("")

    # 📈 频谱分析
    if spectrum and spectrum.get("dominant_frequencies") is not None:
        lines.append("📈 频谱分析")
        if spectrum.get("note"):
            lines.append(f"  └─ {spectrum['note']}")
        else:
            # 主要频率分量
            dom_freqs = spectrum.get("dominant_frequencies", [])
            if dom_freqs:
                lines.append("  ├─ 主要频率分量:")
                for j, df in enumerate(dom_freqs):
                    prefix = "│  ├─" if j < len(dom_freqs) - 1 else "│  └─"
                    lines.append(f"  {prefix} {df['frequency_hz']} Hz ({df['amplitude_db']} dB)")

            # 有效带宽
            bw = spectrum.get("effective_bandwidth_hz", 0)
            bw_low = spectrum.get("bandwidth_low_hz", 0)
            bw_high = spectrum.get("bandwidth_high_hz", 0)
            lines.append(f"  ├─ 有效带宽 (-3dB): {bw} Hz ({bw_low} ~ {bw_high} Hz)")

            # 工频干扰
            if spectrum.get("has_power_line_noise"):
                for pln in spectrum.get("power_line_noise", []):
                    lines.append(
                        f"  ├─ ⚠️ 工频干扰: {pln['detected_hz']} Hz "
                        f"(高于底噪 {pln['above_floor_db']} dB)"
                    )
            else:
                lines.append("  ├─ 工频干扰: ✅ 未检测到")

            # 频谱空洞
            if spectrum.get("has_spectral_holes"):
                for hole in spectrum.get("spectral_holes", []):
                    lines.append(
                        f"  ├─ ⚠️ 频谱空洞: {hole['start_hz']} ~ {hole['end_hz']} Hz "
                        f"(平均 {hole['mean_level_db']} dB)"
                    )
            else:
                lines.append("  └─ 频谱空洞: ✅ 未检测到")
        lines.append("")

    # 🎼 THD 分析
    if thd and not thd.get("note"):
        lines.append("🎼 谐波失真 (THD)")
        lines.append(f"  ├─ 基频: {thd.get('fundamental_hz', 'N/A')} Hz ({thd.get('fundamental_db', 'N/A')} dB)")
        thd_pct = thd.get('thd_percent', 0)
        thd_icon = "⚠️" if thd.get('has_high_thd') else "✅"
        lines.append(f"  ├─ THD: {thd_pct}% ({thd.get('thd_db', 'N/A')} dB) {thd_icon}")
        lines.append(f"  ├─ THD+N: {thd.get('thd_plus_n_percent', 'N/A')}% ({thd.get('thd_plus_n_db', 'N/A')} dB)")
        harmonics = thd.get('harmonics', [])
        if harmonics:
            lines.append("  └─ 谐波分量:")
            for k, h in enumerate(harmonics):
                prefix = "     └─" if k == len(harmonics) - 1 else "     ├─"
                lines.append(f"  {prefix} {h['harmonic']}次: {h['frequency_hz']} Hz ({h['amplitude_db']} dB)")
        lines.append("")

    # 🔊 A 加权分析
    if a_weight and not a_weight.get("note"):
        lines.append("🔊 A 加权分析")
        lines.append(f"  ├─ A 加权 RMS: {a_weight.get('rms_dba', 'N/A')} dBA")
        lines.append(f"  ├─ 未加权 RMS: {a_weight.get('rms_db_unweighted', 'N/A')} dB")
        lines.append(f"  └─ A 加权修正: {a_weight.get('a_weight_correction_db', 'N/A')} dB")
        lines.append("")

    # 🔬 帧级别分析
    if frames and frames.get("total_frames") is not None:
        lines.append("🔬 帧级别分析")
        if frames.get("note"):
            lines.append(f"  └─ {frames['note']}")
        else:
            lines.append(f"  ├─ 帧参数: {frames.get('frame_duration_ms', 20)}ms / 帧, "
                         f"共 {frames.get('total_frames', 0)} 帧")
            lines.append(f"  ├─ 活跃帧: {frames.get('active_frames', 0)} / "
                         f"{frames.get('total_frames', 0)} "
                         f"({round(frames.get('active_ratio', 0) * 100, 1)}%)")
            lines.append(f"  ├─ 帧能量范围: {frames.get('frame_rms_min_db', 'N/A')} ~ "
                         f"{frames.get('frame_rms_max_db', 'N/A')} dB "
                         f"(均值 {frames.get('frame_rms_mean_db', 'N/A')} dB)")

            # 能量突变
            jump_count = frames.get("energy_jump_count", 0)
            if jump_count > 0:
                lines.append(f"  ├─ ⚠️ 能量突变: {jump_count} 处")
                for ej in frames.get("energy_jumps", [])[:5]:
                    lines.append(
                        f"  │  └─ @{ej['time_seconds']}s: "
                        f"{ej['from_db']} → {ej['to_db']} dB (差 {ej['energy_diff_db']} dB)"
                    )
            else:
                lines.append("  ├─ 能量突变: ✅ 无")

            # 周期性静音
            if frames.get("has_periodic_silence"):
                lines.append(
                    f"  └─ ⚠️ 周期性静音: 间隔约 "
                    f"{frames.get('periodic_silence_interval_ms', 'N/A')} ms "
                    f"(可能是缓冲区溢出/丢包)"
                )
            else:
                lines.append(f"  └─ 周期性静音: ✅ 未检测到")
        lines.append("")

    # ⚙️ 格式检测
    if format_issues:
        bo_icon = (
            "⚠️ 可能配置错误" if "byte_order_warning" in format_issues else "✅ 正常"
        )
        bd_icon = (
            "⚠️ 可能配置错误" if "bit_depth_warning" in format_issues else "✅ 正常"
        )
        ch_icon = (
            "⚠️ 可能配置错误" if "channel_warning" in format_issues else "✅ 正常"
        )
        lines.append("⚙️ 格式检测")
        lines.append(f"  ├─ 字节序: {bo_icon}")
        if "byte_order_warning" in format_issues:
            lines.append(f"  │  └─ {format_issues['byte_order_warning']}")
        lines.append(f"  ├─ 位深度: {bd_icon}")
        if "bit_depth_warning" in format_issues:
            lines.append(f"  │  └─ {format_issues['bit_depth_warning']}")
        lines.append(f"  └─ 通道: {ch_icon}")
        if "channel_warning" in format_issues:
            lines.append(f"     └─ {format_issues['channel_warning']}")
        lines.append("")

    # 📋 综合评估
    issues, suggestions = _collect_issues(basics, integrity, statistics, format_issues,
                                          spectrum, frames, thd, a_weight)

    if not issues:
        status = "✅ 正常"
    elif any(
        kw in " ".join(issues) for kw in ["全部为静音", "字节序", "位深度"]
    ):
        status = "❌ 异常"
    else:
        status = "⚠️ 有警告"

    lines.append("📋 综合评估")
    lines.append(f"  状态: {status}")
    if issues:
        lines.append("  问题列表:")
        for i, issue in enumerate(issues, 1):
            lines.append(f"    {i}. {issue}")
        lines.append("  建议:")
        for i, sug in enumerate(suggestions, 1):
            lines.append(f"    {i}. {sug}")
    else:
        lines.append("  未发现明显问题，音频文件状态良好。")
    lines.append("")
    lines.append(sep)

    return "\n".join(lines)


def _collect_issues(basics, integrity, statistics, format_issues,
                    spectrum=None, frames=None, thd=None, a_weight=None):
    """收集所有问题和建议。"""
    issues = []
    suggestions = []

    if integrity and integrity.get("is_all_silence"):
        issues.append("音频数据全部为静音")
        suggestions.append("确认文件是否正确录制或传输")
    if integrity and integrity.get("has_clipping"):
        issues.append(f"检测到削波 ({integrity.get('clipping_ratio', 0)}%)")
        suggestions.append("降低录音增益或对音频进行限幅处理")
    if integrity and integrity.get("has_glitches"):
        issues.append(f"检测到 {integrity.get('glitch_count', 0)} 处突变")
        suggestions.append("检查录音设备或传输过程是否存在问题")
    if statistics and statistics.get("has_dc_offset"):
        issues.append(f"存在直流偏移 ({statistics.get('dc_offset_percent', 0)}%)")
        suggestions.append("对音频施加高通滤波器去除直流分量")
    if not basics.get("alignment_ok"):
        issues.append("数据对齐异常")
        suggestions.append("检查文件是否被截断，或确认 PCM 参数是否正确")
    if not basics.get("duration_reasonable", True):
        issues.append("计算时长异常")
        suggestions.append("确认采样率、位深度、通道数参数是否正确")
    if format_issues:
        if "byte_order_warning" in format_issues:
            issues.append("字节序可能配置错误")
            suggestions.append("尝试切换字节序重新检测")
        if "bit_depth_warning" in format_issues:
            issues.append("位深度可能配置错误")
            suggestions.append("尝试使用 8bit 参数重新检测")
        if "channel_warning" in format_issues:
            issues.append("通道配置可能有误")
            suggestions.append("尝试使用单声道参数重新检测")
    if spectrum and spectrum.get("has_power_line_noise"):
        issues.append("检测到工频干扰")
        suggestions.append("使用陷波滤波器去除 50/60Hz 干扰")
    if spectrum and spectrum.get("has_spectral_holes"):
        issues.append("检测到频谱空洞")
        suggestions.append("检查音频编解码或传输过程是否丢失频段数据")
    if frames and frames.get("has_energy_jumps"):
        issues.append(f"检测到 {frames.get('energy_jump_count', 0)} 处帧能量突变")
        suggestions.append("检查音频采集或拼接过程是否存在不连续")
    if frames and frames.get("has_periodic_silence"):
        issues.append("检测到周期性静音")
        suggestions.append("检查音频采集缓冲区配置，可能存在溢出或丢包")
    if thd and thd.get("has_high_thd"):
        issues.append(f"谐波失真较高 (THD={thd.get('thd_percent', 0)}%)")
        suggestions.append("检查信号源或放大器是否引入非线性失真")

    return issues, suggestions


# ─── 输出格式化 ─────────────────────────────────────────────

def build_result_dict(filepath, params, basics, integrity, statistics, format_issues,
                      spectrum=None, snr=None, frames=None, wav_info=None,
                      thd=None, a_weight=None):
    """构建结构化结果字典，用于 JSON/CSV 输出。"""
    issues, suggestions = _collect_issues(basics, integrity, statistics, format_issues,
                                          spectrum, frames, thd, a_weight)
    # 判断状态
    if "error" in basics:
        status = "error"
    elif not issues:
        status = "ok"
    elif any(kw in " ".join(issues) for kw in ["全部为静音", "字节序", "位深度"]):
        status = "error"
    else:
        status = "warning"

    result = {
        "file": filepath,
        "params": params,
        "basics": basics,
        "integrity": integrity if integrity else {},
        "statistics": statistics if statistics else {},
        "spectrum": spectrum if spectrum else {},
        "snr": snr if snr else {},
        "frames": frames if frames else {},
        "format_issues": format_issues if format_issues else {},
        "thd": thd if thd else {},
        "a_weight": a_weight if a_weight else {},
        "overall": {
            "status": status,
            "issues": issues,
            "suggestions": suggestions,
        },
    }
    if wav_info:
        result["wav_info"] = wav_info

    return result


def output_json(result):
    """输出 JSON 格式。"""
    return json.dumps(result, ensure_ascii=False, indent=2)


def output_csv_header():
    """输出 CSV 表头。"""
    return ",".join([
        "file", "status", "duration_s", "rms_db", "peak_db", "snr_db",
        "has_clipping", "has_glitches", "has_dc_offset",
        "has_power_line_noise", "active_ratio", "thd_percent", "rms_dba",
        "issue_count",
    ])


def output_csv_row(result):
    """输出 CSV 单行摘要。"""
    basics = result.get("basics", {})
    stats = result.get("statistics", {})
    integrity = result.get("integrity", {})
    spectrum = result.get("spectrum", {})
    snr = result.get("snr", {})
    frames = result.get("frames", {})
    thd = result.get("thd", {})
    a_weight = result.get("a_weight", {})
    overall = result.get("overall", {})

    fields = [
        result.get("file", ""),
        overall.get("status", "unknown"),
        str(basics.get("duration_seconds", "")),
        str(stats.get("rms_db", "")),
        str(stats.get("peak_db", "")),
        str(snr.get("snr_db", "")),
        str(integrity.get("has_clipping", "")),
        str(integrity.get("has_glitches", "")),
        str(stats.get("has_dc_offset", "")),
        str(spectrum.get("has_power_line_noise", "")),
        str(frames.get("active_ratio", "")),
        str(thd.get("thd_percent", "")),
        str(a_weight.get("rms_dba", "")),
        str(len(overall.get("issues", []))),
    ]
    return ",".join(fields)


def output_summary_line(result):
    """输出单行摘要（批量模式用）。"""
    filepath = result.get("file", "?")
    overall = result.get("overall", {})
    status = overall.get("status", "unknown")
    basics = result.get("basics", {})
    duration = basics.get("duration_seconds", "?")
    issue_count = len(overall.get("issues", []))

    status_icon = {"ok": "✅", "warning": "⚠️", "error": "❌"}.get(status, "?")
    return f"{status_icon} {filepath} | {duration}s | {issue_count} 个问题"


# ─── 单文件检测流程 ─────────────────────────────────────────

def validate_single_file(filepath, params, auto_detect=True):
    """
    对单个文件执行完整检测流程。
    返回 (result_dict, exit_code)。
    """
    sample_rate = params["sample_rate"]
    bit_depth = params["bit_depth"]
    channels = params["channels"]
    byte_order = params["byte_order"]
    encoding = params["encoding"]

    data_offset = 0
    data_size = None
    wav_info = None

    # WAV 自动识别
    if auto_detect:
        is_wav, detected_wav_info = detect_wav_header(filepath)
        if is_wav and detected_wav_info.get("data_offset"):
            wav_info = detected_wav_info
            sample_rate = detected_wav_info.get("sample_rate", sample_rate)
            bit_depth = detected_wav_info.get("bit_depth", bit_depth)
            channels = detected_wav_info.get("channels", channels)
            byte_order = "little"  # WAV 总是 little-endian
            if detected_wav_info.get("encoding"):
                encoding = detected_wav_info["encoding"]
            data_offset = detected_wav_info["data_offset"]
            data_size = detected_wav_info.get("data_size")

            # 更新 params 以反映 WAV 头部参数
            params = {
                "sample_rate": sample_rate,
                "bit_depth": bit_depth,
                "channels": channels,
                "byte_order": byte_order,
                "encoding": encoding,
            }

    # 第一步：文件基础校验
    basics = check_file_basics(filepath, sample_rate, bit_depth, channels,
                               data_offset, data_size)
    if "error" in basics:
        result = build_result_dict(filepath, params, basics, {}, {}, {},
                                   wav_info=wav_info)
        return result, 1

    # 第二步：读取音频数据
    try:
        data, mono = read_pcm_data(
            filepath, bit_depth, channels, byte_order, encoding,
            data_offset=data_offset, data_size=data_size,
        )
    except Exception as e:
        basics["error"] = f"读取音频数据失败: {e}"
        result = build_result_dict(filepath, params, basics, {}, {}, {},
                                   wav_info=wav_info)
        return result, 1

    # 第三步：完整性检查
    integrity = check_audio_integrity(mono, sample_rate, bit_depth)

    # 第四步：统计分析
    statistics = analyze_audio_statistics(mono, bit_depth, sample_rate)

    # 第五步：SNR 估算
    snr = estimate_snr(mono, sample_rate, bit_depth)

    # 第六步：频谱分析（仅 numpy 可用时）
    spectrum = {}
    if HAS_NUMPY:
        spectrum = analyze_spectrum(mono, sample_rate, bit_depth)

    # 第七步：帧级别分析
    frames = analyze_frames(mono, sample_rate, bit_depth)

    # 第八步：格式问题检测
    format_issues = detect_format_issues(
        filepath, sample_rate, bit_depth, channels, byte_order,
        data_offset, data_size,
    )

    # 第九步：THD 分析（仅 numpy 可用时）
    thd = {}
    if HAS_NUMPY:
        thd = analyze_thd(mono, sample_rate, bit_depth)

    # 第十步：A 加权分析（仅 numpy 可用时）
    a_weight = {}
    if HAS_NUMPY:
        a_weight = analyze_a_weighting(mono, sample_rate, bit_depth)

    # 构建结果
    result = build_result_dict(filepath, params, basics, integrity, statistics,
                               format_issues, spectrum, snr, frames, wav_info,
                               thd=thd, a_weight=a_weight)

    # 计算退出码
    if basics.get("error") or (integrity and integrity.get("is_all_silence")):
        exit_code = 1
    elif any(
        integrity.get(k) for k in ["has_clipping", "has_glitches"]
    ) or any(
        k in format_issues for k in ["byte_order_warning", "bit_depth_warning", "channel_warning"]
    ):
        exit_code = 2
    else:
        exit_code = 0

    return result, exit_code


# ─── 主流程 ─────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="PCM 音频文件验证工具 — 全面检测 PCM 文件的完整性和质量",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python validate_pcm.py audio.pcm\n"
               "  python validate_pcm.py audio.pcm -r 44100 -b 24 -c 2\n"
               "  python validate_pcm.py audio.pcm --byte-order big --encoding unsigned\n"
               "  python validate_pcm.py audio.wav\n"
               "  python validate_pcm.py *.pcm --format json\n"
               "  python validate_pcm.py *.pcm --summary-only\n"
               "  python validate_pcm.py audio.pcm --format csv",
    )
    parser.add_argument("files", nargs="+", help="PCM/WAV 音频文件路径（支持通配符）")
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
        "--format", choices=["text", "json", "csv"], default="text",
        dest="output_format",
        help="输出格式: text (默认), json, csv",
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
    parser.add_argument(
        "--summary-only", action="store_true", default=False,
        help="批量模式下只输出每个文件的一行摘要",
    )

    args = parser.parse_args()

    # 展开通配符（Windows 下 shell 不自动展开）
    expanded_files = []
    for pattern in args.files:
        matched = glob.glob(pattern)
        if matched:
            expanded_files.extend(matched)
        else:
            expanded_files.append(pattern)  # 保留原始路径，让后续报错

    if not expanded_files:
        print("错误: 未找到匹配的文件", file=sys.stderr)
        sys.exit(1)

    params = {
        "sample_rate": args.sample_rate,
        "bit_depth": args.bit_depth,
        "channels": args.channels,
        "byte_order": args.byte_order,
        "encoding": args.encoding,
    }

    all_results = []
    worst_exit_code = 0

    for filepath in expanded_files:
        result, exit_code = validate_single_file(filepath, params.copy(), args.auto_detect)
        all_results.append(result)
        worst_exit_code = max(worst_exit_code, exit_code)

    # 输出结果
    is_batch = len(expanded_files) > 1

    if args.output_format == "json":
        if is_batch:
            print(json.dumps(all_results, ensure_ascii=False, indent=2))
        else:
            print(output_json(all_results[0]))

    elif args.output_format == "csv":
        print(output_csv_header())
        for result in all_results:
            print(output_csv_row(result))

    else:
        # text 格式
        if args.summary_only:
            for result in all_results:
                print(output_summary_line(result))
            if is_batch:
                print(f"\n共检测 {len(all_results)} 个文件，"
                      f"正常 {sum(1 for r in all_results if r['overall']['status'] == 'ok')}，"
                      f"警告 {sum(1 for r in all_results if r['overall']['status'] == 'warning')}，"
                      f"异常 {sum(1 for r in all_results if r['overall']['status'] == 'error')}")
        else:
            for result in all_results:
                report = generate_report(
                    result["file"], result["params"], result["basics"],
                    result.get("integrity"), result.get("statistics"),
                    result.get("format_issues"),
                    spectrum=result.get("spectrum"),
                    snr=result.get("snr"),
                    frames=result.get("frames"),
                    wav_info=result.get("wav_info"),
                    thd=result.get("thd"),
                    a_weight=result.get("a_weight"),
                )
                print(report)

            if is_batch:
                sep = "═" * 47
                print(f"\n{sep}")
                print(f"  批量检测汇总: 共 {len(all_results)} 个文件")
                for result in all_results:
                    print(f"  {output_summary_line(result)}")
                print(sep)

    sys.exit(worst_exit_code)


if __name__ == "__main__":
    main()
