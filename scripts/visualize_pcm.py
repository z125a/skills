#!/usr/bin/env python3
"""
PCM 音频可视化工具

为 PCM 音频文件生成可视化图表，支持：
- 波形图（时域波形）
- 频谱图（FFT 功率谱密度）
- 语谱图（STFT 时频分析）
- 能量图（帧级别能量热力图）
- 全部图表（2×2 网格）
- 对比模式（两个文件并排对比）

用法:
    python visualize_pcm.py <file.pcm> [options]
    python visualize_pcm.py audio.pcm --plot waveform -o waveform.png
    python visualize_pcm.py audio.pcm --compare other.pcm -o compare.png

默认参数: 16000 Hz, 16 bit, 1 通道, little-endian, signed integer
"""

import argparse
import os
import sys

# ─── 依赖检查 ───────────────────────────────────────────────

try:
    import matplotlib
    matplotlib.use("Agg")  # 默认非交互后端，后续按需切换
    import matplotlib.pyplot as plt
except ImportError:
    print("错误: 本工具需要 matplotlib 库。请执行 pip install matplotlib 安装。")
    sys.exit(1)

from pcm_common import HAS_NUMPY, detect_wav_header, read_pcm_data

if not HAS_NUMPY:
    print("错误: 本工具需要 numpy 库。请执行 pip install numpy 安装。")
    sys.exit(1)

import numpy as np


# ─── 中文字体配置 ────────────────────────────────────────────

def setup_chinese_font():
    """尝试设置支持中文的字体。"""
    import matplotlib.font_manager as fm
    chinese_fonts = ["SimHei", "Microsoft YaHei", "WenQuanYi Micro Hei",
                     "Noto Sans CJK SC", "PingFang SC", "Heiti SC"]
    available = {f.name for f in fm.fontManager.ttflist}
    for font in chinese_fonts:
        if font in available:
            plt.rcParams["font.sans-serif"] = [font] + plt.rcParams.get("font.sans-serif", [])
            plt.rcParams["axes.unicode_minus"] = False
            return font
    # 回退：不设置特定字体，中文可能显示为方块
    plt.rcParams["axes.unicode_minus"] = False
    return None


# ─── 绘图函数 ───────────────────────────────────────────────

def plot_waveform(ax, mono, sample_rate, title="波形图"):
    """绘制时域波形图。"""
    num_samples = len(mono)
    t = np.arange(num_samples) / sample_rate
    ax.plot(t, mono, linewidth=0.4, color="#2196F3")
    ax.set_title(title)
    ax.set_xlabel("时间 (秒)")
    ax.set_ylabel("振幅")
    ax.grid(True, alpha=0.3)
    ax.set_xlim(0, t[-1] if len(t) > 0 else 1)


def plot_spectrum(ax, mono, sample_rate, title="频谱图"):
    """绘制频域 FFT 功率谱密度（dB）。"""
    n = len(mono)
    fft_data = np.fft.rfft(mono)
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
    # 功率谱密度 (dB)
    magnitude = np.abs(fft_data) / n
    # 避免 log10(0)
    magnitude = np.where(magnitude > 0, magnitude, 1e-12)
    psd_db = 20.0 * np.log10(magnitude)

    ax.plot(freqs, psd_db, linewidth=0.5, color="#4CAF50")
    ax.set_title(title)
    ax.set_xlabel("频率 (Hz)")
    ax.set_ylabel("功率谱密度 (dB)")
    ax.grid(True, alpha=0.3)
    ax.set_xlim(0, sample_rate / 2)


def plot_spectrogram(ax, mono, sample_rate, title="语谱图", window_size=512):
    """绘制 STFT 语谱图。"""
    hop_size = window_size // 2  # 50% 重叠
    window = np.hanning(window_size)
    num_frames = (len(mono) - window_size) // hop_size + 1

    if num_frames <= 0:
        ax.text(0.5, 0.5, "数据太短，无法生成语谱图", transform=ax.transAxes,
                ha="center", va="center")
        ax.set_title(title)
        return

    # 构建 STFT 矩阵
    spec = np.zeros((window_size // 2 + 1, num_frames))
    for i in range(num_frames):
        start = i * hop_size
        frame = mono[start:start + window_size] * window
        fft_frame = np.fft.rfft(frame)
        magnitude = np.abs(fft_frame) / window_size
        magnitude = np.where(magnitude > 0, magnitude, 1e-12)
        spec[:, i] = 20.0 * np.log10(magnitude)

    # 时间和频率轴
    t_axis = np.arange(num_frames) * hop_size / sample_rate
    f_axis = np.fft.rfftfreq(window_size, d=1.0 / sample_rate)

    im = ax.pcolormesh(t_axis, f_axis, spec, shading="auto", cmap="inferno")
    ax.set_title(title)
    ax.set_xlabel("时间 (秒)")
    ax.set_ylabel("频率 (Hz)")
    plt.colorbar(im, ax=ax, label="功率 (dB)")


def plot_energy(ax, mono, sample_rate, title="帧能量图", frame_ms=20):
    """绘制帧级别能量热力图/柱状图。"""
    frame_size = int(sample_rate * frame_ms / 1000)
    if frame_size <= 0:
        frame_size = 1
    num_frames = len(mono) // frame_size

    if num_frames <= 0:
        ax.text(0.5, 0.5, "数据太短，无法计算帧能量", transform=ax.transAxes,
                ha="center", va="center")
        ax.set_title(title)
        return

    energies = np.zeros(num_frames)
    for i in range(num_frames):
        start = i * frame_size
        frame = mono[start:start + frame_size]
        rms = np.sqrt(np.mean(frame ** 2))
        energies[i] = 20.0 * np.log10(rms) if rms > 0 else -120.0

    t_frames = np.arange(num_frames) * frame_ms / 1000.0

    # 用颜色映射的柱状图表示能量
    colors = plt.cm.YlOrRd((energies - energies.min()) / (energies.max() - energies.min() + 1e-12))
    ax.bar(t_frames, energies, width=frame_ms / 1000.0 * 0.9, color=colors, edgecolor="none")
    ax.set_title(title)
    ax.set_xlabel("时间 (秒)")
    ax.set_ylabel("能量 (dB)")
    ax.grid(True, alpha=0.3, axis="y")


# ─── 组合绘图 ───────────────────────────────────────────────

def plot_all(mono, sample_rate, fig, title_prefix=""):
    """在 2×2 网格中绘制全部 4 种图表。"""
    axes = fig.subplots(2, 2)
    prefix = f"{title_prefix} - " if title_prefix else ""
    plot_waveform(axes[0, 0], mono, sample_rate, title=f"{prefix}波形图")
    plot_spectrum(axes[0, 1], mono, sample_rate, title=f"{prefix}频谱图")
    plot_spectrogram(axes[1, 0], mono, sample_rate, title=f"{prefix}语谱图")
    plot_energy(axes[1, 1], mono, sample_rate, title=f"{prefix}帧能量图")


def plot_comparison(mono_a, mono_b, sample_rate, fig, label_a="文件 A", label_b="文件 B"):
    """对比模式：上下排列两个文件的波形 + 频谱。"""
    axes = fig.subplots(2, 2)

    plot_waveform(axes[0, 0], mono_a, sample_rate, title=f"{label_a} - 波形图")
    plot_spectrum(axes[0, 1], mono_a, sample_rate, title=f"{label_a} - 频谱图")
    plot_waveform(axes[1, 0], mono_b, sample_rate, title=f"{label_b} - 波形图")
    plot_spectrum(axes[1, 1], mono_b, sample_rate, title=f"{label_b} - 频谱图")


# ─── 数据加载 ───────────────────────────────────────────────

def load_audio(filepath, sample_rate, bit_depth, channels, byte_order, encoding, auto_detect):
    """加载音频文件，返回 (mono, sample_rate, 文件信息字符串)。"""
    actual_sr = sample_rate
    actual_bd = bit_depth
    actual_ch = channels
    actual_bo = byte_order
    actual_enc = encoding
    data_offset = 0
    data_size = None
    file_type = "RAW PCM"

    if auto_detect:
        is_wav, wav_info = detect_wav_header(filepath)
        if is_wav and wav_info:
            actual_sr = wav_info.get("sample_rate", sample_rate)
            actual_bd = wav_info.get("bit_depth", bit_depth)
            actual_ch = wav_info.get("channels", channels)
            actual_enc = wav_info.get("encoding", encoding)
            data_offset = wav_info.get("data_offset", 0)
            data_size = wav_info.get("data_size", None)
            file_type = "WAV"

    _, mono = read_pcm_data(filepath, actual_bd, actual_ch, actual_bo, actual_enc,
                            data_offset=data_offset, data_size=data_size)

    # 归一化到 [-1, 1]
    max_abs = np.max(np.abs(mono))
    if max_abs > 0:
        if actual_enc != "float":
            max_val = 2 ** (actual_bd - 1)
            mono = mono / max_val
        elif max_abs > 1.0:
            mono = mono / max_abs

    info = f"{file_type} | {actual_sr}Hz {actual_bd}bit {actual_ch}ch"
    return mono, actual_sr, info


# ─── 参数解析 ───────────────────────────────────────────────

def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        description="PCM 音频可视化工具 — 生成波形图、频谱图、语谱图、能量图",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python visualize_pcm.py audio.pcm\n"
               "  python visualize_pcm.py audio.pcm --plot waveform -o wave.png\n"
               "  python visualize_pcm.py a.pcm --compare b.pcm -o compare.png\n"
    )

    parser.add_argument("input", help="输入 PCM/WAV 文件路径")
    parser.add_argument("-o", "--output", default=None,
                        help="输出图片路径（默认弹出交互窗口）")
    parser.add_argument("-r", "--sample-rate", type=int, default=16000,
                        help="采样率，默认 16000 Hz")
    parser.add_argument("-b", "--bit-depth", type=int, default=16,
                        help="位深度，默认 16 bit")
    parser.add_argument("-c", "--channels", type=int, default=1,
                        help="通道数，默认 1（单声道）")
    parser.add_argument("--byte-order", choices=["little", "big"], default="little",
                        help="字节序，默认 little-endian")
    parser.add_argument("--encoding", choices=["signed", "unsigned", "float"], default="signed",
                        help="编码格式，默认 signed")
    parser.add_argument("--plot", choices=["waveform", "spectrum", "spectrogram", "energy", "all"],
                        default="all", help="图表类型，默认 all（全部）")
    parser.add_argument("--compare", default=None, metavar="FILE_B",
                        help="第二个文件路径，启用对比模式")
    parser.add_argument("--auto-detect", dest="auto_detect", action="store_true", default=True,
                        help="自动检测 WAV 头部（默认开启）")
    parser.add_argument("--no-auto-detect", dest="auto_detect", action="store_false",
                        help="关闭 WAV 自动检测")
    parser.add_argument("--dpi", type=int, default=150,
                        help="输出图片 DPI，默认 150")
    parser.add_argument("--figsize", default="12,8",
                        help="图表尺寸（英寸），格式 \"宽,高\"，默认 \"12,8\"")
    parser.add_argument("--title", default=None,
                        help="自定义图表标题")

    return parser


# ─── 主流程 ─────────────────────────────────────────────────

def main():
    parser = build_parser()
    args = parser.parse_args()

    # 检查输入文件
    if not os.path.exists(args.input):
        print(f"错误: 文件不存在 — {args.input}")
        sys.exit(1)

    if args.compare and not os.path.exists(args.compare):
        print(f"错误: 对比文件不存在 — {args.compare}")
        sys.exit(1)

    # 解析 figsize
    try:
        parts = args.figsize.split(",")
        figsize = (float(parts[0]), float(parts[1]))
    except (ValueError, IndexError):
        print("错误: --figsize 格式应为 \"宽,高\"，如 \"12,8\"")
        sys.exit(1)

    # 配置中文字体
    font_used = setup_chinese_font()

    # 如果指定了输出文件，使用 Agg 后端；否则切换到交互后端
    if not args.output:
        matplotlib.use("TkAgg")
        import matplotlib.pyplot as _plt  # noqa: F811 — 重新导入以激活后端

    # 加载音频数据
    mono_a, sr_a, info_a = load_audio(
        args.input, args.sample_rate, args.bit_depth, args.channels,
        args.byte_order, args.encoding, args.auto_detect
    )

    # 对比模式
    if args.compare:
        mono_b, sr_b, info_b = load_audio(
            args.compare, args.sample_rate, args.bit_depth, args.channels,
            args.byte_order, args.encoding, args.auto_detect
        )
        fig = plt.figure(figsize=figsize, dpi=args.dpi)
        label_a = os.path.basename(args.input)
        label_b = os.path.basename(args.compare)
        plot_comparison(mono_a, mono_b, sr_a, fig, label_a=label_a, label_b=label_b)
        if args.title:
            fig.suptitle(args.title, fontsize=14, fontweight="bold")
        else:
            fig.suptitle("音频对比", fontsize=14, fontweight="bold")
        plt.tight_layout()
        _save_or_show(fig, args, plot_type="对比")
        return

    # 单文件模式
    fig = plt.figure(figsize=figsize, dpi=args.dpi)
    custom_title = args.title or os.path.basename(args.input)

    if args.plot == "all":
        plot_all(mono_a, sr_a, fig, title_prefix=custom_title)
    elif args.plot == "waveform":
        ax = fig.add_subplot(111)
        plot_waveform(ax, mono_a, sr_a, title=f"{custom_title} - 波形图")
    elif args.plot == "spectrum":
        ax = fig.add_subplot(111)
        plot_spectrum(ax, mono_a, sr_a, title=f"{custom_title} - 频谱图")
    elif args.plot == "spectrogram":
        ax = fig.add_subplot(111)
        plot_spectrogram(ax, mono_a, sr_a, title=f"{custom_title} - 语谱图")
    elif args.plot == "energy":
        ax = fig.add_subplot(111)
        plot_energy(ax, mono_a, sr_a, title=f"{custom_title} - 帧能量图")

    plt.tight_layout()
    _save_or_show(fig, args, plot_type=args.plot)


def _save_or_show(fig, args, plot_type="all"):
    """保存图片或弹出交互窗口，并打印摘要。"""
    if args.output:
        fig.savefig(args.output, dpi=args.dpi, bbox_inches="tight")
        plt.close(fig)

        file_size = os.path.getsize(args.output)
        if file_size < 1024:
            size_str = f"{file_size} B"
        elif file_size < 1024 * 1024:
            size_str = f"{file_size / 1024:.1f} KB"
        else:
            size_str = f"{file_size / (1024 * 1024):.2f} MB"

        plot_names = {
            "waveform": "波形图", "spectrum": "频谱图",
            "spectrogram": "语谱图", "energy": "帧能量图",
            "all": "全部图表 (2×2)", "对比": "对比模式",
        }
        plot_label = plot_names.get(plot_type, plot_type)

        sep = "═" * 47
        print()
        print(sep)
        print("       PCM 音频可视化完成")
        print(sep)
        print()
        print("📊 输出信息")
        print(f"  ├─ 文件路径: {args.output}")
        print(f"  ├─ 图片大小: {size_str}")
        print(f"  └─ 图表类型: {plot_label}")
        print()
        print(sep)
    else:
        plt.show()


if __name__ == "__main__":
    main()
