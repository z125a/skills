#!/usr/bin/env python3
"""
PCM 音频文件生成工具

根据需求生成不同类型的 PCM 音频文件，支持：
- 多种音频类型：正弦波、白噪声、粉红噪声、频率扫描、静音、模拟语音、脉冲、方波、锯齿波
- 灵活的格式参数：采样率、位深度、通道数、字节序、编码
- 问题注入：削波、突变、直流偏移、头尾静音、对齐错误
- 信号处理：噪声叠加、Fade in/out、周期性丢包、工频干扰
- 预设模板：快速生成常见测试场景
- 批量生成：一键生成所有预设模板

用法:
    python generate_pcm.py -o output.pcm --preset good
    python generate_pcm.py -o bad.pcm --preset bad
    python generate_pcm.py -o sweep.pcm --type sweep -r 44100 -d 5.0
    python generate_pcm.py --batch -o output_dir/

默认参数: 16000 Hz, 16 bit, 1 通道, little-endian, signed integer
"""

import argparse
import os
import sys
import struct
import math
import random

from pcm_common import HAS_NUMPY

if HAS_NUMPY:
    import numpy as np


# ─── 预设模板定义 ───────────────────────────────────────────

PRESETS = {
    "good": {
        "type": "sine",
        "frequency": 440,
        "amplitude": 0.8,
    },
    "bad": {
        "type": "sine",
        "frequency": 440,
        "amplitude": 0.8,
        "add_clipping": 0.05,
        "add_glitch": 3,
        "add_dc_offset": 0.05,
        "add_leading_silence": 0.5,
        "add_trailing_silence": 0.3,
        "add_misalignment": 3,
    },
    "silent": {
        "type": "silence",
        "amplitude": 0.0,
    },
    "clipped": {
        "type": "sine",
        "frequency": 440,
        "amplitude": 0.99,
        "add_clipping": 0.20,
    },
    "noisy": {
        "type": "white-noise",
        "amplitude": 0.8,
    },
    "sweep": {
        "type": "sweep",
        "amplitude": 0.8,
    },
    "pink": {
        "type": "pink-noise",
        "amplitude": 0.8,
    },
    "impulse": {
        "type": "impulse",
        "impulse_count": 5,
    },
    "dropout": {
        "type": "sine",
        "frequency": 440,
        "amplitude": 0.8,
        "add_dropout": "500,20",
    },
    "hum": {
        "type": "sine",
        "frequency": 440,
        "amplitude": 0.8,
        "add_hum": 0.05,
    },
    "full-test": {
        "type": "sine",
        "frequency": 440,
        "amplitude": 0.8,
        "add_clipping": 0.05,
        "add_glitch": 3,
        "add_dc_offset": 0.05,
        "add_leading_silence": 0.5,
        "add_trailing_silence": 0.3,
        "add_misalignment": 3,
        "add_noise": 20.0,
        "add_hum": 0.05,
        "add_dropout": "500,20",
        "fade_in": 0.1,
        "fade_out": 0.1,
    },
}


# ─── 音频信号生成 ───────────────────────────────────────────

def generate_sine(num_samples, sample_rate, frequency, amplitude):
    """生成正弦波信号，返回 [-1.0, 1.0] 范围的浮点数组。"""
    if HAS_NUMPY:
        t = np.arange(num_samples, dtype=np.float64) / sample_rate
        return amplitude * np.sin(2.0 * np.pi * frequency * t)
    else:
        return [
            amplitude * math.sin(2.0 * math.pi * frequency * i / sample_rate)
            for i in range(num_samples)
        ]


def generate_white_noise(num_samples, amplitude):
    """生成白噪声信号。"""
    if HAS_NUMPY:
        return amplitude * (2.0 * np.random.random(num_samples) - 1.0)
    else:
        return [amplitude * (2.0 * random.random() - 1.0) for _ in range(num_samples)]


def generate_sweep(num_samples, sample_rate, amplitude, freq_start=20.0, freq_end=8000.0):
    """生成频率扫描信号（线性扫频，从 freq_start 到 freq_end）。"""
    if HAS_NUMPY:
        t = np.arange(num_samples, dtype=np.float64) / sample_rate
        duration = num_samples / sample_rate
        # 线性扫频：瞬时频率 f(t) = f0 + (f1 - f0) * t / T
        # 相位积分：phi(t) = 2*pi * (f0*t + (f1-f0)*t^2 / (2*T))
        phase = 2.0 * np.pi * (freq_start * t + (freq_end - freq_start) * t ** 2 / (2.0 * duration))
        return amplitude * np.sin(phase)
    else:
        duration = num_samples / sample_rate
        result = []
        for i in range(num_samples):
            t = i / sample_rate
            phase = 2.0 * math.pi * (freq_start * t + (freq_end - freq_start) * t ** 2 / (2.0 * duration))
            result.append(amplitude * math.sin(phase))
        return result


def generate_silence(num_samples):
    """生成纯静音信号。"""
    if HAS_NUMPY:
        return np.zeros(num_samples, dtype=np.float64)
    else:
        return [0.0] * num_samples


def generate_speech_like(num_samples, sample_rate, amplitude):
    """
    生成模拟语音信号：多个正弦波叠加 + 包络调制。
    使用基频 + 谐波模拟声带振动，低频包络模拟音节节奏。
    """
    fundamental = 150.0  # 基频 150Hz（接近男声）
    harmonics = [1.0, 0.6, 0.3, 0.15, 0.08]  # 各谐波相对振幅
    envelope_freq = 4.0  # 包络频率 4Hz（模拟音节节奏）

    if HAS_NUMPY:
        t = np.arange(num_samples, dtype=np.float64) / sample_rate
        signal = np.zeros(num_samples, dtype=np.float64)
        for k, harm_amp in enumerate(harmonics, 1):
            signal += harm_amp * np.sin(2.0 * np.pi * fundamental * k * t)
        # 归一化
        max_abs = np.max(np.abs(signal))
        if max_abs > 0:
            signal = signal / max_abs
        # 包络调制：半波整流的正弦波作为包络
        envelope = 0.3 + 0.7 * np.clip(np.sin(2.0 * np.pi * envelope_freq * t), 0.0, 1.0)
        return amplitude * signal * envelope
    else:
        # 先生成各谐波叠加
        signal = [0.0] * num_samples
        for i in range(num_samples):
            t = i / sample_rate
            val = 0.0
            for k, harm_amp in enumerate(harmonics, 1):
                val += harm_amp * math.sin(2.0 * math.pi * fundamental * k * t)
            signal[i] = val
        # 归一化
        max_abs = max(abs(v) for v in signal) if signal else 1.0
        if max_abs > 0:
            signal = [v / max_abs for v in signal]
        # 包络调制
        result = []
        for i in range(num_samples):
            t = i / sample_rate
            env_val = math.sin(2.0 * math.pi * envelope_freq * t)
            envelope = 0.3 + 0.7 * max(0.0, min(1.0, env_val))
            result.append(amplitude * signal[i] * envelope)
        return result


def generate_pink_noise(num_samples, amplitude):
    """
    生成粉红噪声（1/f 噪声）。
    numpy 可用时使用 FFT 滤波法，否则使用简化的 Voss 算法。
    """
    if HAS_NUMPY:
        # FFT 滤波法：白噪声 FFT → 乘以 1/sqrt(f) → IFFT
        white = np.random.randn(num_samples)
        fft = np.fft.rfft(white)
        freqs = np.fft.rfftfreq(num_samples, d=1.0)
        # 避免除以零：跳过直流分量
        fft[0] = 0.0
        fft[1:] *= 1.0 / np.sqrt(freqs[1:])
        pink = np.fft.irfft(fft, n=num_samples)
        # 归一化到 [-1, 1]
        max_abs = np.max(np.abs(pink))
        if max_abs > 0:
            pink = pink / max_abs
        return amplitude * pink
    else:
        # 简化的 Voss-McCartney 算法
        num_rows = 16
        rows = [0.0] * num_rows
        max_val = 0.0
        result = [0.0] * num_samples
        running_sum = 0.0
        for i in range(num_samples):
            # 确定哪些行需要更新
            index = i
            for k in range(num_rows):
                if index & 1 == 0:
                    break
                index >>= 1
            # 更新该行
            old_val = rows[k % num_rows]
            new_val = 2.0 * random.random() - 1.0
            running_sum -= old_val
            running_sum += new_val
            rows[k % num_rows] = new_val
            # 加上一个白噪声分量
            white = 2.0 * random.random() - 1.0
            result[i] = running_sum + white
        # 归一化
        max_abs = max(abs(v) for v in result) if result else 1.0
        if max_abs > 0:
            result = [v / max_abs for v in result]
        return [amplitude * v for v in result]


def generate_impulse(num_samples, sample_rate, amplitude, impulse_count=1):
    """
    生成脉冲信号。
    impulse_count 个 Dirac 脉冲均匀分布在时长内。
    """
    if HAS_NUMPY:
        signal = np.zeros(num_samples, dtype=np.float64)
    else:
        signal = [0.0] * num_samples

    if impulse_count <= 0:
        return signal

    if impulse_count == 1:
        # 默认在 0.5 秒处
        pos = int(0.5 * sample_rate)
        if pos >= num_samples:
            pos = num_samples - 1
        if HAS_NUMPY:
            signal[pos] = amplitude
        else:
            signal[pos] = amplitude
    else:
        # 均匀分布
        for k in range(impulse_count):
            pos = int(num_samples * (k + 0.5) / impulse_count)
            if pos >= num_samples:
                pos = num_samples - 1
            if HAS_NUMPY:
                signal[pos] = amplitude
            else:
                signal[pos] = amplitude

    return signal


def generate_square(num_samples, sample_rate, frequency, amplitude):
    """生成方波信号，使用 sign(sin()) 实现。"""
    if HAS_NUMPY:
        t = np.arange(num_samples, dtype=np.float64) / sample_rate
        sine = np.sin(2.0 * np.pi * frequency * t)
        return amplitude * np.sign(sine)
    else:
        result = []
        for i in range(num_samples):
            val = math.sin(2.0 * math.pi * frequency * i / sample_rate)
            if val > 0:
                result.append(amplitude)
            elif val < 0:
                result.append(-amplitude)
            else:
                result.append(0.0)
        return result


def generate_sawtooth(num_samples, sample_rate, frequency, amplitude):
    """生成锯齿波信号，线性上升后跳回。"""
    if HAS_NUMPY:
        t = np.arange(num_samples, dtype=np.float64) / sample_rate
        # 锯齿波：2 * (t*f - floor(t*f + 0.5))
        phase = t * frequency
        return amplitude * 2.0 * (phase - np.floor(phase + 0.5))
    else:
        result = []
        for i in range(num_samples):
            t = i / sample_rate
            phase = t * frequency
            val = 2.0 * (phase - math.floor(phase + 0.5))
            result.append(amplitude * val)
        return result


def generate_signal(audio_type, num_samples, sample_rate, frequency, amplitude, impulse_count=1):
    """根据音频类型生成信号。"""
    if audio_type == "sine":
        return generate_sine(num_samples, sample_rate, frequency, amplitude)
    elif audio_type == "white-noise":
        return generate_white_noise(num_samples, amplitude)
    elif audio_type == "pink-noise":
        return generate_pink_noise(num_samples, amplitude)
    elif audio_type == "sweep":
        return generate_sweep(num_samples, sample_rate, amplitude)
    elif audio_type == "silence":
        return generate_silence(num_samples)
    elif audio_type == "speech-like":
        return generate_speech_like(num_samples, sample_rate, amplitude)
    elif audio_type == "impulse":
        return generate_impulse(num_samples, sample_rate, amplitude, impulse_count)
    elif audio_type == "square":
        return generate_square(num_samples, sample_rate, frequency, amplitude)
    elif audio_type == "sawtooth":
        return generate_sawtooth(num_samples, sample_rate, frequency, amplitude)
    else:
        print(f"错误: 未知的音频类型 '{audio_type}'")
        sys.exit(1)


# ─── 多通道信号生成 ─────────────────────────────────────────

def generate_multichannel(audio_type, num_samples, sample_rate, frequency, amplitude, channels, impulse_count=1):
    """
    生成多通道信号。各通道使用不同频率：
    - 通道 0: 基础频率 (如 440Hz)
    - 通道 1: 基础频率 × 2 (如 880Hz)
    - 通道 N: 基础频率 × (N+1)
    返回交错排列的一维数组。
    """
    channel_signals = []
    for ch in range(channels):
        ch_freq = frequency * (ch + 1)
        sig = generate_signal(audio_type, num_samples, sample_rate, ch_freq, amplitude, impulse_count)
        channel_signals.append(sig)

    # 交错排列
    if HAS_NUMPY:
        interleaved = np.zeros(num_samples * channels, dtype=np.float64)
        for ch in range(channels):
            interleaved[ch::channels] = channel_signals[ch]
        return interleaved
    else:
        interleaved = []
        for i in range(num_samples):
            for ch in range(channels):
                interleaved.append(channel_signals[ch][i])
        return interleaved


# ─── 问题注入 ───────────────────────────────────────────────

def inject_clipping(signal, ratio):
    """
    注入削波：将指定比例的采样值强制设为最大/最小值。
    ratio: 削波比例（0.0~1.0），如 0.05 表示 5% 的采样被削波。
    """
    num_clip = int(len(signal) * ratio)
    if num_clip == 0:
        return signal

    if HAS_NUMPY:
        signal = np.array(signal, dtype=np.float64)
        indices = np.random.choice(len(signal), num_clip, replace=False)
        for idx in indices:
            signal[idx] = 1.0 if signal[idx] >= 0 else -1.0
    else:
        indices = random.sample(range(len(signal)), min(num_clip, len(signal)))
        signal = list(signal)
        for idx in indices:
            signal[idx] = 1.0 if signal[idx] >= 0 else -1.0
    return signal


def inject_glitch(signal, count):
    """
    注入突变：在随机位置插入极端跳变。
    count: 突变数量。
    """
    length = len(signal)
    if count == 0 or length < 2:
        return signal

    if HAS_NUMPY:
        signal = np.array(signal, dtype=np.float64)
        positions = np.random.choice(length, min(count, length), replace=False)
        for pos in positions:
            # 突变为当前值的反向极端
            signal[pos] = 1.0 if signal[pos] <= 0 else -1.0
    else:
        signal = list(signal)
        positions = random.sample(range(length), min(count, length))
        for pos in positions:
            signal[pos] = 1.0 if signal[pos] <= 0 else -1.0
    return signal


def inject_dc_offset(signal, offset):
    """
    注入直流偏移：给所有采样值加上一个固定偏移量。
    offset: 偏移量（0.0~1.0）。
    """
    if HAS_NUMPY:
        return np.array(signal, dtype=np.float64) + offset
    else:
        return [v + offset for v in signal]


def inject_leading_silence(signal, sample_rate, channels, duration_sec):
    """在信号头部插入静音。"""
    num_silent_samples = int(duration_sec * sample_rate) * channels
    if HAS_NUMPY:
        silence = np.zeros(num_silent_samples, dtype=np.float64)
        return np.concatenate([silence, np.array(signal, dtype=np.float64)])
    else:
        return [0.0] * num_silent_samples + list(signal)


def inject_trailing_silence(signal, sample_rate, channels, duration_sec):
    """在信号尾部追加静音。"""
    num_silent_samples = int(duration_sec * sample_rate) * channels
    if HAS_NUMPY:
        silence = np.zeros(num_silent_samples, dtype=np.float64)
        return np.concatenate([np.array(signal, dtype=np.float64), silence])
    else:
        return list(signal) + [0.0] * num_silent_samples


def apply_injections(signal, args, sample_rate, channels):
    """按顺序应用所有问题注入。返回 (处理后的信号, 注入问题列表)。"""
    injected = []

    # Fade in/out 在问题注入之前应用
    if args.fade_in is not None and args.fade_in > 0:
        fade_samples = int(args.fade_in * sample_rate) * channels
        if fade_samples > 0 and fade_samples <= len(signal):
            if HAS_NUMPY:
                signal = np.array(signal, dtype=np.float64)
                fade_curve = np.linspace(0.0, 1.0, fade_samples)
                signal[:fade_samples] *= fade_curve
            else:
                signal = list(signal)
                for i in range(fade_samples):
                    signal[i] *= i / fade_samples
        injected.append(f"Fade in {args.fade_in} 秒")

    if args.fade_out is not None and args.fade_out > 0:
        fade_samples = int(args.fade_out * sample_rate) * channels
        if fade_samples > 0 and fade_samples <= len(signal):
            if HAS_NUMPY:
                signal = np.array(signal, dtype=np.float64)
                fade_curve = np.linspace(1.0, 0.0, fade_samples)
                signal[-fade_samples:] *= fade_curve
            else:
                signal = list(signal)
                sig_len = len(signal)
                for i in range(fade_samples):
                    signal[sig_len - fade_samples + i] *= 1.0 - i / fade_samples
        injected.append(f"Fade out {args.fade_out} 秒")

    if args.add_leading_silence is not None and args.add_leading_silence > 0:
        signal = inject_leading_silence(signal, sample_rate, channels, args.add_leading_silence)
        injected.append(f"头部静音 {args.add_leading_silence} 秒")

    if args.add_trailing_silence is not None and args.add_trailing_silence > 0:
        signal = inject_trailing_silence(signal, sample_rate, channels, args.add_trailing_silence)
        injected.append(f"尾部静音 {args.add_trailing_silence} 秒")

    if args.add_dc_offset is not None and args.add_dc_offset > 0:
        signal = inject_dc_offset(signal, args.add_dc_offset)
        injected.append(f"直流偏移 {args.add_dc_offset}")

    if args.add_clipping is not None and args.add_clipping > 0:
        signal = inject_clipping(signal, args.add_clipping)
        injected.append(f"削波 {args.add_clipping * 100:.1f}%")

    if args.add_glitch is not None and args.add_glitch > 0:
        signal = inject_glitch(signal, args.add_glitch)
        injected.append(f"突变 {args.add_glitch} 处")

    # 噪声叠加
    if args.add_noise is not None:
        snr_db = args.add_noise
        if HAS_NUMPY:
            sig_arr = np.array(signal, dtype=np.float64)
            rms = np.sqrt(np.mean(sig_arr ** 2))
            if rms > 0:
                noise_amp = rms / (10.0 ** (snr_db / 20.0))
            else:
                noise_amp = 0.01
            noise = noise_amp * (2.0 * np.random.random(len(sig_arr)) - 1.0)
            signal = sig_arr + noise
        else:
            signal = list(signal)
            sig_len = len(signal)
            sum_sq = sum(v * v for v in signal)
            rms = math.sqrt(sum_sq / sig_len) if sig_len > 0 else 0.0
            if rms > 0:
                noise_amp = rms / (10.0 ** (snr_db / 20.0))
            else:
                noise_amp = 0.01
            signal = [v + noise_amp * (2.0 * random.random() - 1.0) for v in signal]
        injected.append(f"噪声叠加 SNR={snr_db} dB")

    # 周期性丢包
    if args.add_dropout is not None:
        parts = args.add_dropout.split(",")
        interval_ms = float(parts[0])
        duration_ms = float(parts[1])
        interval_samples = int(interval_ms / 1000.0 * sample_rate) * channels
        dropout_samples = int(duration_ms / 1000.0 * sample_rate) * channels
        if HAS_NUMPY:
            signal = np.array(signal, dtype=np.float64)
            pos = 0
            while pos < len(signal):
                start = pos + interval_samples
                end = min(start + dropout_samples, len(signal))
                if start < len(signal):
                    signal[start:end] = 0.0
                pos = start + dropout_samples
        else:
            signal = list(signal)
            pos = 0
            while pos < len(signal):
                start = pos + interval_samples
                end = min(start + dropout_samples, len(signal))
                for i in range(start, end):
                    if i < len(signal):
                        signal[i] = 0.0
                pos = start + dropout_samples
        injected.append(f"周期性丢包 每{interval_ms}ms 丢 {duration_ms}ms")

    # 工频干扰
    if args.add_hum is not None and args.add_hum > 0:
        hum_amp = args.add_hum
        hum_freq = args.hum_freq if hasattr(args, 'hum_freq') and args.hum_freq else 50.0
        sig_len = len(signal)
        # 对于多通道交错信号，总采样数 = 帧数 * 通道数
        num_frames = sig_len // channels if channels > 0 else sig_len
        if HAS_NUMPY:
            signal = np.array(signal, dtype=np.float64)
            t = np.arange(num_frames, dtype=np.float64) / sample_rate
            hum_signal = hum_amp * np.sin(2.0 * np.pi * hum_freq * t)
            # 对每个通道叠加相同的工频干扰
            for ch in range(channels):
                signal[ch::channels] += hum_signal
        else:
            signal = list(signal)
            for i in range(num_frames):
                t = i / sample_rate
                hum_val = hum_amp * math.sin(2.0 * math.pi * hum_freq * t)
                for ch in range(channels):
                    idx = i * channels + ch
                    if idx < sig_len:
                        signal[idx] += hum_val
        injected.append(f"工频干扰 {hum_freq}Hz 幅度 {hum_amp}")

    return signal, injected


# ─── PCM 编码与写入 ─────────────────────────────────────────

def float_to_pcm_samples(signal, bit_depth, encoding):
    """
    将 [-1.0, 1.0] 浮点信号转换为整数 PCM 采样值。
    返回整数列表或 numpy 数组。
    """
    if encoding == "float":
        # 浮点编码直接返回
        if HAS_NUMPY:
            return np.array(signal, dtype=np.float64)
        else:
            return list(signal)

    if encoding == "unsigned":
        if bit_depth == 8:
            max_val = 255
            mid = 128
        else:
            max_val = 2 ** bit_depth - 1
            mid = 2 ** (bit_depth - 1)

        if HAS_NUMPY:
            arr = np.array(signal, dtype=np.float64)
            arr = np.clip(arr, -1.0, 1.0)
            return np.round(arr * (mid - 1) + mid).astype(np.int64)
        else:
            return [int(round(max(-1.0, min(1.0, v)) * (mid - 1) + mid)) for v in signal]
    else:
        # signed
        max_val = 2 ** (bit_depth - 1) - 1
        min_val = -(2 ** (bit_depth - 1))

        if HAS_NUMPY:
            arr = np.array(signal, dtype=np.float64)
            arr = np.clip(arr, -1.0, 1.0)
            return np.round(arr * max_val).astype(np.int64)
        else:
            return [int(round(max(-1.0, min(1.0, v)) * max_val)) for v in signal]


def write_pcm_file(filepath, samples, bit_depth, byte_order, encoding, misalignment_bytes=0):
    """
    将 PCM 采样数据写入文件。
    支持 8/16/24/32 bit，支持 signed/unsigned/float 编码。
    misalignment_bytes: 末尾额外写入的字节数（制造对齐错误）。
    """
    bo = "little" if byte_order == "little" else "big"
    bytes_per_sample = bit_depth // 8

    with open(filepath, "wb") as f:
        if bit_depth == 24:
            _write_24bit(f, samples, bo, encoding)
        elif encoding == "float":
            _write_float(f, samples, bit_depth, bo)
        else:
            _write_integer(f, samples, bit_depth, bo, encoding)

        # 写入对齐错误字节
        if misalignment_bytes > 0:
            f.write(bytes(random.randint(0, 255) for _ in range(misalignment_bytes)))


def _write_24bit(f, samples, byte_order, encoding):
    """写入 24bit PCM 数据（手动字节拼接）。"""
    for val in samples:
        val = int(val)
        if encoding == "signed":
            # 限制范围
            val = max(-8388608, min(8388607, val))
            if val < 0:
                val = val + 0x1000000  # 转为无符号表示
        else:
            val = max(0, min(0xFFFFFF, val))

        if byte_order == "little":
            b0 = val & 0xFF
            b1 = (val >> 8) & 0xFF
            b2 = (val >> 16) & 0xFF
            f.write(bytes([b0, b1, b2]))
        else:
            b0 = (val >> 16) & 0xFF
            b1 = (val >> 8) & 0xFF
            b2 = val & 0xFF
            f.write(bytes([b0, b1, b2]))


def _write_float(f, samples, bit_depth, byte_order):
    """写入浮点 PCM 数据。"""
    if bit_depth == 32:
        fmt_char = "f"
    elif bit_depth == 64:
        fmt_char = "d"
    else:
        fmt_char = "f"  # 默认 32bit float

    endian_char = "<" if byte_order == "little" else ">"

    if HAS_NUMPY:
        arr = np.array(samples, dtype=np.float32 if bit_depth == 32 else np.float64)
        if byte_order == "big":
            arr = arr.byteswap()
        arr.tofile(f)
    else:
        for val in samples:
            f.write(struct.pack(f"{endian_char}{fmt_char}", float(val)))


def _write_integer(f, samples, bit_depth, byte_order, encoding):
    """写入整数 PCM 数据（8/16/32 bit）。"""
    bytes_per_sample = bit_depth // 8

    if HAS_NUMPY:
        arr = np.array(samples, dtype=np.int64)
        # 构造 dtype
        endian_char = "<" if byte_order == "little" else ">"
        if encoding == "unsigned":
            dtype_str = f"{endian_char}u{bytes_per_sample}"
        else:
            dtype_str = f"{endian_char}i{bytes_per_sample}"
        arr.astype(dtype_str).tofile(f)
    else:
        endian_char = "<" if byte_order == "little" else ">"
        if encoding == "unsigned":
            if bit_depth == 8:
                fmt = f"{endian_char}B"
            elif bit_depth == 16:
                fmt = f"{endian_char}H"
            elif bit_depth == 32:
                fmt = f"{endian_char}I"
        else:
            if bit_depth == 8:
                fmt = f"{endian_char}b"
            elif bit_depth == 16:
                fmt = f"{endian_char}h"
            elif bit_depth == 32:
                fmt = f"{endian_char}i"

        for val in samples:
            try:
                f.write(struct.pack(fmt, int(val)))
            except struct.error:
                # 溢出时裁剪到范围内
                if encoding == "unsigned":
                    max_v = 2 ** bit_depth - 1
                    val = max(0, min(max_v, int(val)))
                else:
                    max_v = 2 ** (bit_depth - 1) - 1
                    min_v = -(2 ** (bit_depth - 1))
                    val = max(min_v, min(max_v, int(val)))
                f.write(struct.pack(fmt, val))


# ─── 信息摘要输出 ───────────────────────────────────────────

def print_summary(filepath, args, injected_issues, actual_duration_samples):
    """生成完成后打印文件信息摘要。"""
    file_size = os.path.getsize(filepath)
    if file_size < 1024:
        size_str = f"{file_size} B"
    elif file_size < 1024 * 1024:
        size_str = f"{file_size / 1024:.2f} KB"
    else:
        size_str = f"{file_size / (1024 * 1024):.2f} MB"

    bytes_per_sample = args.bit_depth // 8
    block_align = bytes_per_sample * args.channels
    # 计算实际时长（考虑对齐错误字节）
    misalign = args.add_misalignment if args.add_misalignment else 0
    data_bytes = file_size - misalign
    actual_duration = data_bytes / (args.sample_rate * block_align) if block_align > 0 else 0

    sep = "═" * 47
    print()
    print(sep)
    print("       PCM 音频文件生成完成")
    print(sep)
    print()
    print("📁 文件信息")
    print(f"  ├─ 输出路径: {filepath}")
    print(f"  ├─ 文件大小: {size_str}")
    print(f"  └─ 实际时长: {actual_duration:.4f} 秒")
    print()
    print("🎵 PCM 参数")
    ch_label = "mono" if args.channels == 1 else f"{args.channels}ch"
    print(f"  ├─ 采样率: {args.sample_rate} Hz")
    print(f"  ├─ 位深度: {args.bit_depth} bit")
    print(f"  ├─ 通道数: {args.channels} ({ch_label})")
    print(f"  ├─ 字节序: {args.byte_order}-endian")
    print(f"  └─ 编码: {args.encoding}")
    print()
    print("🎶 音频内容")
    print(f"  ├─ 类型: {args.type}")
    if args.type in ("sine", "square", "sawtooth"):
        print(f"  ├─ 频率: {args.frequency} Hz")
    elif args.type == "sweep":
        print(f"  ├─ 扫频范围: 20 ~ 8000 Hz")
    elif args.type == "impulse":
        ic = args.impulse_count if hasattr(args, 'impulse_count') and args.impulse_count else 1
        print(f"  ├─ 脉冲数量: {ic}")
    print(f"  └─ 振幅: {args.amplitude}")

    if injected_issues:
        print()
        print("⚠️ 注入的问题")
        for i, issue in enumerate(injected_issues):
            prefix = "  └─" if i == len(injected_issues) - 1 else "  ├─"
            print(f"{prefix} {issue}")

    if misalign > 0:
        if not injected_issues:
            print()
            print("⚠️ 注入的问题")
        print(f"  └─ 对齐错误: 末尾额外 {misalign} 字节")

    if args.preset:
        print()
        print(f"📋 使用预设: {args.preset}")

    print()
    print(sep)


# ─── 参数解析与预设合并 ─────────────────────────────────────

def apply_preset(args):
    """将预设参数合并到 args 中，命令行显式指定的参数优先。"""
    if not args.preset or args.preset not in PRESETS:
        return args

    preset = PRESETS[args.preset]
    parser = build_parser()
    defaults = parser.parse_args([])

    # 对于每个预设参数，只在用户未显式指定时应用
    if args.type == defaults.type and "type" in preset:
        args.type = preset["type"]
    if args.frequency == defaults.frequency and "frequency" in preset:
        args.frequency = preset["frequency"]
    if args.amplitude == defaults.amplitude and "amplitude" in preset:
        args.amplitude = preset["amplitude"]
    if args.add_clipping is None and "add_clipping" in preset:
        args.add_clipping = preset["add_clipping"]
    if args.add_glitch is None and "add_glitch" in preset:
        args.add_glitch = preset["add_glitch"]
    if args.add_dc_offset is None and "add_dc_offset" in preset:
        args.add_dc_offset = preset["add_dc_offset"]
    if args.add_leading_silence is None and "add_leading_silence" in preset:
        args.add_leading_silence = preset["add_leading_silence"]
    if args.add_trailing_silence is None and "add_trailing_silence" in preset:
        args.add_trailing_silence = preset["add_trailing_silence"]
    if args.add_misalignment is None and "add_misalignment" in preset:
        args.add_misalignment = preset["add_misalignment"]
    if args.add_noise is None and "add_noise" in preset:
        args.add_noise = preset["add_noise"]
    if args.fade_in is None and "fade_in" in preset:
        args.fade_in = preset["fade_in"]
    if args.fade_out is None and "fade_out" in preset:
        args.fade_out = preset["fade_out"]
    if args.add_dropout is None and "add_dropout" in preset:
        args.add_dropout = preset["add_dropout"]
    if args.add_hum is None and "add_hum" in preset:
        args.add_hum = preset["add_hum"]
    if args.hum_freq == defaults.hum_freq and "hum_freq" in preset:
        args.hum_freq = preset["hum_freq"]
    if args.impulse_count == defaults.impulse_count and "impulse_count" in preset:
        args.impulse_count = preset["impulse_count"]

    return args


def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        description="PCM 音频文件生成工具 — 生成各种类型的 PCM 测试音频",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python generate_pcm.py -o output.pcm --preset good\n"
               "  python generate_pcm.py -o bad.pcm --preset bad\n"
               "  python generate_pcm.py -o sweep.pcm --type sweep -r 44100 -d 5.0\n"
               "  python generate_pcm.py -o test.pcm --type sine --add-clipping 0.1\n",
    )

    # 基础参数
    parser.add_argument(
        "-o", "--output", default="output.pcm",
        help="输出文件路径，默认 output.pcm",
    )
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
        "-d", "--duration", type=float, default=2.0,
        help="时长（秒），默认 2.0",
    )

    # 音频内容参数
    parser.add_argument(
        "--type", default="sine",
        choices=["sine", "white-noise", "pink-noise", "sweep", "silence", "speech-like",
                 "impulse", "square", "sawtooth"],
        help="音频类型，默认 sine",
    )
    parser.add_argument(
        "--frequency", type=float, default=440.0,
        help="正弦波频率 (Hz)，默认 440",
    )
    parser.add_argument(
        "--amplitude", type=float, default=0.8,
        help="振幅 (0.0~1.0)，默认 0.8",
    )

    # 问题注入参数
    parser.add_argument(
        "--add-clipping", type=float, default=None,
        help="注入削波，指定比例（如 0.05 表示 5%%）",
    )
    parser.add_argument(
        "--add-glitch", type=int, default=None,
        help="注入突变，指定数量",
    )
    parser.add_argument(
        "--add-dc-offset", type=float, default=None,
        help="注入直流偏移（0.0~1.0）",
    )
    parser.add_argument(
        "--add-leading-silence", type=float, default=None,
        help="头部静音时长（秒）",
    )
    parser.add_argument(
        "--add-trailing-silence", type=float, default=None,
        help="尾部静音时长（秒）",
    )
    parser.add_argument(
        "--add-misalignment", type=int, default=None,
        help="末尾添加额外字节数（造成对齐错误）",
    )

    # 新增信号处理参数
    parser.add_argument(
        "--add-noise", type=float, default=None,
        help="叠加白噪声，指定目标 SNR (dB)，如 20 表示 20dB SNR",
    )
    parser.add_argument(
        "--fade-in", type=float, default=None,
        help="Fade in 时长（秒）",
    )
    parser.add_argument(
        "--fade-out", type=float, default=None,
        help="Fade out 时长（秒）",
    )
    parser.add_argument(
        "--add-dropout", type=str, default=None,
        help="周期性丢包，格式: interval_ms,duration_ms（如 500,20）",
    )
    parser.add_argument(
        "--add-hum", type=float, default=None,
        help="工频干扰幅度（0.0~1.0）",
    )
    parser.add_argument(
        "--hum-freq", type=float, default=50.0,
        help="工频干扰频率 (Hz)，默认 50，可选 50 或 60",
    )
    parser.add_argument(
        "--impulse-count", type=int, default=1,
        help="脉冲信号的脉冲数量，默认 1",
    )

    # 预设模板
    parser.add_argument(
        "--preset", choices=list(PRESETS.keys()), default=None,
        help="预设场景: " + "/".join(PRESETS.keys()),
    )

    # 批量生成模式
    parser.add_argument(
        "--batch", action="store_true", default=False,
        help="批量生成所有预设模板的文件",
    )

    return parser


# ─── 单文件生成 ──────────────────────────────────────────────

def generate_single(args):
    """生成单个 PCM 文件，返回 (filepath, injected_issues)。"""
    # 计算采样数
    num_samples = int(args.duration * args.sample_rate)
    if num_samples <= 0:
        print("错误: 时长必须大于 0")
        sys.exit(1)

    # 生成信号
    impulse_count = args.impulse_count if hasattr(args, 'impulse_count') else 1
    if args.channels == 1:
        signal = generate_signal(args.type, num_samples, args.sample_rate,
                                 args.frequency, args.amplitude, impulse_count)
    else:
        signal = generate_multichannel(args.type, num_samples, args.sample_rate,
                                       args.frequency, args.amplitude, args.channels,
                                       impulse_count)

    # 应用问题注入
    signal, injected_issues = apply_injections(signal, args, args.sample_rate, args.channels)

    # 转换为 PCM 采样值
    pcm_samples = float_to_pcm_samples(signal, args.bit_depth, args.encoding)

    # 写入文件
    misalign = args.add_misalignment if args.add_misalignment else 0
    write_pcm_file(args.output, pcm_samples, args.bit_depth, args.byte_order,
                   args.encoding, misalign)

    return args.output, injected_issues, num_samples


# ─── 批量生成 ──────────────────────────────────────────────

def run_batch(args):
    """批量生成所有预设模板的文件。"""
    output_dir = args.output if args.output != "output.pcm" else "."
    os.makedirs(output_dir, exist_ok=True)

    parser = build_parser()
    results = []

    for preset_name in PRESETS:
        # 为每个预设创建独立的 args
        batch_args = parser.parse_args([])
        batch_args.preset = preset_name
        batch_args.output = os.path.join(output_dir, f"preset_{preset_name}.pcm")
        # 继承批量调用时的格式参数
        batch_args.sample_rate = args.sample_rate
        batch_args.bit_depth = args.bit_depth
        batch_args.channels = args.channels
        batch_args.byte_order = args.byte_order
        batch_args.encoding = args.encoding
        batch_args.duration = args.duration
        # 应用预设
        batch_args = apply_preset(batch_args)
        # 生成
        filepath, injected_issues, num_samples = generate_single(batch_args)
        file_size = os.path.getsize(filepath)
        results.append((preset_name, filepath, file_size, batch_args.type, injected_issues))

    # 打印汇总表
    sep = "═" * 70
    print()
    print(sep)
    print("       PCM 音频批量生成完成")
    print(sep)
    print()
    print(f"  {'预设':<12} {'类型':<14} {'大小':>10}  {'问题注入'}")
    print(f"  {'─' * 12} {'─' * 14} {'─' * 10}  {'─' * 28}")
    for preset_name, filepath, file_size, audio_type, issues in results:
        if file_size < 1024:
            size_str = f"{file_size} B"
        elif file_size < 1024 * 1024:
            size_str = f"{file_size / 1024:.1f} KB"
        else:
            size_str = f"{file_size / (1024 * 1024):.2f} MB"
        issues_str = ", ".join(issues) if issues else "无"
        print(f"  {preset_name:<12} {audio_type:<14} {size_str:>10}  {issues_str}")
    print()
    print(f"  📁 输出目录: {os.path.abspath(output_dir)}")
    print(f"  📊 共生成 {len(results)} 个文件")
    print()
    print(sep)


# ─── 主流程 ─────────────────────────────────────────────────

def main():
    parser = build_parser()
    args = parser.parse_args()

    # 批量生成模式
    if args.batch:
        run_batch(args)
        return

    # 应用预设
    args = apply_preset(args)

    # 生成单个文件
    filepath, injected_issues, num_samples = generate_single(args)

    # 打印摘要
    print_summary(filepath, args, injected_issues, num_samples)


if __name__ == "__main__":
    main()
