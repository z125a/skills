#!/usr/bin/env python3
"""
PCM 音频工具公共模块

提供 PCM 音频处理的共享功能，包括：
- numpy 可用性检测
- WAV 文件头部自动识别与解析
- PCM 数据读取（支持 8/16/24/32 bit，大文件分块，纯 Python 回退）

本模块被 validate_pcm.py、compare_pcm.py、generate_pcm.py 共同引用，
避免重复代码，确保行为一致。
"""

import os
import struct

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False


# ─── WAV 文件自动识别 ───────────────────────────────────────

def detect_wav_header(filepath):
    """
    检测文件是否为 WAV 格式，如果是则解析头部参数。
    返回 (is_wav, wav_info) 元组。
    wav_info 包含 sample_rate, bit_depth, channels, data_offset, data_size。
    """
    try:
        with open(filepath, "rb") as f:
            header = f.read(12)
            if len(header) < 12:
                return False, {}
            riff = header[0:4]
            wave = header[8:12]
            if riff != b"RIFF" or wave != b"WAVE":
                return False, {}

            # 解析 WAV chunks
            wav_info = {}
            while True:
                chunk_header = f.read(8)
                if len(chunk_header) < 8:
                    break
                chunk_id = chunk_header[0:4]
                chunk_size = struct.unpack("<I", chunk_header[4:8])[0]

                if chunk_id == b"fmt ":
                    fmt_data = f.read(chunk_size)
                    if len(fmt_data) < 16:
                        break
                    audio_format = struct.unpack("<H", fmt_data[0:2])[0]
                    num_channels = struct.unpack("<H", fmt_data[2:4])[0]
                    sample_rate = struct.unpack("<I", fmt_data[4:8])[0]
                    # byte_rate = struct.unpack("<I", fmt_data[8:12])[0]
                    # block_align = struct.unpack("<H", fmt_data[12:14])[0]
                    bits_per_sample = struct.unpack("<H", fmt_data[14:16])[0]

                    wav_info["audio_format"] = audio_format
                    wav_info["channels"] = num_channels
                    wav_info["sample_rate"] = sample_rate
                    wav_info["bit_depth"] = bits_per_sample
                    # audio_format: 1=PCM, 3=IEEE float
                    if audio_format == 3:
                        wav_info["encoding"] = "float"
                    else:
                        wav_info["encoding"] = "signed"

                elif chunk_id == b"data":
                    wav_info["data_offset"] = f.tell()
                    wav_info["data_size"] = chunk_size
                    break
                else:
                    # 跳过未知 chunk
                    f.seek(chunk_size, 1)

            if "data_offset" in wav_info and "sample_rate" in wav_info:
                return True, wav_info
            return True, {}  # 是 WAV 但解析不完整
    except Exception:
        return False, {}


# ─── PCM 数据读取 ───────────────────────────────────────────

def read_pcm_data(filepath, bit_depth, channels, byte_order="little", encoding="signed",
                  chunk_size_mb=100, data_offset=0, data_size=None):
    """
    读取 PCM 数据，支持大文件分块读取和 24bit 特殊处理。
    返回归一化到 [-1, 1] 的 float64 numpy 数组（mono 混缩后）。
    data_offset: 数据起始偏移（用于 WAV 文件跳过头部）。
    data_size: 数据段大小（字节），None 表示读到文件末尾。
    """
    file_size = os.path.getsize(filepath)
    bytes_per_sample = bit_depth // 8
    block_align = bytes_per_sample * channels

    # 计算实际数据大小
    actual_data_size = data_size if data_size else (file_size - data_offset)

    if not HAS_NUMPY:
        return _read_pcm_pure_python(filepath, bit_depth, channels, byte_order, encoding,
                                     data_offset, actual_data_size)

    # 24bit 需要特殊处理
    if bit_depth == 24:
        return _read_24bit_pcm(filepath, channels, byte_order, encoding, chunk_size_mb,
                               data_offset, actual_data_size)

    # 构造 dtype
    endian_char = "<" if byte_order == "little" else ">"
    if encoding == "float":
        dtype_str = f"{endian_char}f{bytes_per_sample}"
    elif encoding == "unsigned":
        dtype_str = f"{endian_char}u{bytes_per_sample}"
    else:
        dtype_str = f"{endian_char}i{bytes_per_sample}"

    # 大文件分块读取
    if actual_data_size > chunk_size_mb * 1024 * 1024:
        return _read_large_file(filepath, dtype_str, channels, bit_depth, encoding,
                                chunk_size_mb, data_offset, actual_data_size)

    # 读取数据（支持偏移）
    if data_offset > 0:
        with open(filepath, "rb") as f:
            f.seek(data_offset)
            raw_bytes = f.read(actual_data_size)
        data = np.frombuffer(raw_bytes, dtype=dtype_str)
    else:
        data = np.fromfile(filepath, dtype=dtype_str)

    if channels > 1:
        trim_len = len(data) - (len(data) % channels)
        data = data[:trim_len].reshape(-1, channels)
        mono = data.mean(axis=1).astype(np.float64)
    else:
        mono = data.astype(np.float64)

    return data, mono


def _read_24bit_pcm(filepath, channels, byte_order, encoding, chunk_size_mb,
                    data_offset=0, data_size=None):
    """处理 24bit PCM 的特殊读取逻辑。"""
    if data_offset > 0:
        with open(filepath, "rb") as f:
            f.seek(data_offset)
            raw_bytes = f.read(data_size) if data_size else f.read()
        raw = np.frombuffer(raw_bytes, dtype=np.uint8)
    else:
        raw = np.fromfile(filepath, dtype=np.uint8)

    # 确保长度是 3 的倍数
    trim_len = len(raw) - (len(raw) % 3)
    raw = raw[:trim_len]

    num_samples = trim_len // 3
    samples = np.zeros(num_samples, dtype=np.int32)

    if byte_order == "little":
        samples = (raw[0::3].astype(np.int32) |
                   (raw[1::3].astype(np.int32) << 8) |
                   (raw[2::3].astype(np.int32) << 16))
    else:
        samples = (raw[2::3].astype(np.int32) |
                   (raw[1::3].astype(np.int32) << 8) |
                   (raw[0::3].astype(np.int32) << 16))

    # 符号扩展
    if encoding == "signed":
        samples = np.where(samples >= 0x800000, samples - 0x1000000, samples)

    if channels > 1:
        trim_ch = len(samples) - (len(samples) % channels)
        data = samples[:trim_ch].reshape(-1, channels)
        mono = data.mean(axis=1).astype(np.float64)
    else:
        data = samples
        mono = samples.astype(np.float64)

    return data, mono


def _read_large_file(filepath, dtype_str, channels, bit_depth, encoding, chunk_size_mb,
                     data_offset=0, data_size=None):
    """大文件分块读取，返回完整数据和 mono 混缩。"""
    dtype = np.dtype(dtype_str)
    file_size = os.path.getsize(filepath)
    actual_end = data_offset + data_size if data_size else file_size
    samples_per_chunk = (chunk_size_mb * 1024 * 1024) // dtype.itemsize

    all_mono = []
    offset = data_offset
    with open(filepath, "rb") as f:
        f.seek(data_offset)
        while offset < actual_end:
            chunk_bytes = min(samples_per_chunk * dtype.itemsize, actual_end - offset)
            buf = f.read(chunk_bytes)
            if not buf:
                break
            chunk = np.frombuffer(buf, dtype=dtype)
            if channels > 1:
                trim_len = len(chunk) - (len(chunk) % channels)
                chunk = chunk[:trim_len].reshape(-1, channels)
                mono_chunk = chunk.mean(axis=1).astype(np.float64)
            else:
                mono_chunk = chunk.astype(np.float64)
            all_mono.append(mono_chunk)
            offset += chunk_bytes

    mono = np.concatenate(all_mono)
    # 重新读取完整数据用于多通道分析（如果文件不太大）
    actual_data_size = data_size if data_size else (file_size - data_offset)
    if actual_data_size <= 500 * 1024 * 1024:
        if data_offset > 0:
            with open(filepath, "rb") as f:
                f.seek(data_offset)
                raw_bytes = f.read(actual_data_size)
            data = np.frombuffer(raw_bytes, dtype=dtype)
        else:
            data = np.fromfile(filepath, dtype=dtype)
    else:
        data = mono  # 超大文件只保留 mono
    return data, mono


def _read_pcm_pure_python(filepath, bit_depth, channels, byte_order, encoding,
                          data_offset=0, data_size=None):
    """纯 Python 实现的 PCM 读取（无 numpy 时的回退方案）。"""
    bytes_per_sample = bit_depth // 8
    bo = "little" if byte_order == "little" else "big"
    signed = encoding == "signed"

    samples = []
    with open(filepath, "rb") as f:
        if data_offset > 0:
            f.seek(data_offset)
        bytes_read = 0
        while True:
            if data_size and bytes_read >= data_size:
                break
            buf = f.read(bytes_per_sample)
            if len(buf) < bytes_per_sample:
                break
            val = int.from_bytes(buf, byteorder=bo, signed=signed)
            samples.append(val)
            bytes_read += bytes_per_sample

    if channels > 1:
        trim_len = len(samples) - (len(samples) % channels)
        samples = samples[:trim_len]
        # 简单混缩为 mono
        mono = []
        for i in range(0, len(samples), channels):
            mono.append(sum(samples[i:i+channels]) / channels)
    else:
        mono = [float(s) for s in samples]

    return samples, mono
