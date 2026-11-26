#!/usr/bin/env python3
"""
02_eval_audio.py — 本地轻量评测：不听 200 首也能筛掉一半
用法：
    python3 02_eval_audio.py --runs ./runs/p1          # 评测一个 run 目录（读 manifest.jsonl）
    python3 02_eval_audio.py --audio a.flac b.flac     # 直接评文件
    python3 02_eval_audio.py --runs ./runs/p1 --csv out.csv

为什么不用 FAD / CLAP：那两个要装 torch + 下 1~2GB 权重，在 16GB Air 上纯属自虐，
而且 FAD 会奖励「糊」。这里用 8 个可解释的 DSP 指标 + 跨 seed 一致性，
先把「爆音、静音、糊、没高频、结构塌」这几类硬伤筛出来，剩下的再靠耳朵。
"""
import argparse
import csv
import json
import os
import sys
from collections import defaultdict

try:
    import numpy as np
    import librosa
except ImportError:
    print("需要依赖： pip install librosa soundfile numpy")
    sys.exit(1)


def analyze(path):
    y, sr = librosa.load(path, sr=None, mono=False)
    if y.ndim == 2:
        mono = librosa.to_mono(y)
        ch = y.shape[0]
        corr = float(np.corrcoef(y[0], y[1])[0, 1]) if ch >= 2 else float("nan")
    else:
        mono, ch, corr = y, 1, float("nan")

    dur = len(mono) / sr
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    rms = float(np.sqrt(np.mean(mono ** 2))) if len(mono) else 0.0
    clip = float(np.mean(np.abs(mono) > 0.99)) if len(mono) else 0.0
    dc = float(np.mean(mono)) if len(mono) else 0.0

    n_fft = 1024
    hop = 256
    S = np.abs(librosa.stft(mono, n_fft=n_fft, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    power = S ** 2
    total = power.sum() + 1e-12
    hi_ratio = float(power[freqs >= 8000].sum() / total)
    # 8k 以上 vs 4–8k 的平均幅度比：不随采样率漂移，真实音乐约 0.25–0.30，重度低通会掉到 0.10 以下
    hi_band = S[freqs >= 8000]
    mid_band = S[(freqs >= 4000) & (freqs < 8000)]
    hf_mag_ratio = float(hi_band.mean() / (mid_band.mean() + 1e-9)) if hi_band.size and mid_band.size else 0.0
    lo_ratio = float(power[freqs < 500].sum() / total)
    centroid = float(np.mean(librosa.feature.spectral_centroid(S=S, sr=sr)))
    bandwidth = float(np.mean(librosa.feature.spectral_bandwidth(S=S, sr=sr)))
    rolloff = float(np.mean(librosa.feature.spectral_rolloff(S=S, sr=sr, roll_percent=0.85)))
    flatness = float(np.mean(librosa.feature.spectral_flatness(S=S)))

    # 节奏与结构
    onset_env = librosa.onset.onset_strength(y=mono, sr=sr, hop_length=hop)
    try:
        t_est, _ = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop)
        tempo = float(np.atleast_1d(t_est)[0])
    except Exception:
        tempo = float("nan")
    onsets = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=hop)
    onset_density = len(onsets) / max(dur, 1e-6)

    # 动态范围：帧能量分位数差
    frame_rms = librosa.feature.rms(y=mono, hop_length=hop)[0]
    dyn_db = float(20 * np.log10((np.percentile(frame_rms, 95) + 1e-9) / (np.percentile(frame_rms, 5) + 1e-9)))
    silence = float(np.mean(frame_rms < (np.percentile(frame_rms, 95) * 0.01 + 1e-9)))

    # 头尾空白：相对峰值 -40dB 以下的连续帧（生成模型常见淡入淡出/尾部截断）
    fr = librosa.feature.rms(y=mono, frame_length=1024, hop_length=hop)[0]
    thr = fr.max() * 0.01 if fr.size else 0
    live = np.where(fr > thr)[0]
    if live.size:
        head_s = float(live[0] * hop / sr)
        tail_s = float(max(dur - live[-1] * hop / sr, 0.0))
    else:
        head_s, tail_s = dur, 0.0
    eff_dur = max(dur - head_s - tail_s, 0.0)

    chroma = librosa.feature.chroma_stft(S=S, sr=sr)
    chroma_entropy = float(-np.sum((chroma / (chroma.sum(0, keepdims=True) + 1e-9)) *
                                  np.log2(chroma / (chroma.sum(0, keepdims=True) + 1e-9) + 1e-9)) / chroma.shape[1])

    return {
        "file": os.path.basename(path),
        "dur_s": round(dur, 1),
        "sr": sr,
        "ch": ch,
        "peak": round(peak, 3),
        "rms": round(rms, 4),
        "clip_ratio": round(clip, 4),
        "dc": round(dc, 4),
        "centroid_hz": round(centroid),
        "bandwidth_hz": round(bandwidth),
        "rolloff_hz": round(rolloff),
        "hi8k_ratio": round(hi_ratio, 3),
        "hf_mag_ratio": round(hf_mag_ratio, 3),
        "lo500_ratio": round(lo_ratio, 3),
        "flatness": round(flatness, 4),
        "tempo_bpm": round(tempo, 1),
        "onset_per_s": round(onset_density, 2),
        "dyn_range_db": round(dyn_db, 1),
        "silence_ratio": round(silence, 3),
        "stereo_corr": None if corr != corr else round(corr, 3),
        "chroma_entropy": round(chroma_entropy, 2),
        "head_silence_s": round(head_s, 2),
        "tail_silence_s": round(tail_s, 2),
        "eff_dur_s": round(eff_dur, 1),
    }


def flags(r):
    """把指标翻译成人话标签，直接判断能不能用。"""
    out = []
    if r["clip_ratio"] > 0.001:
        out.append("CLIP 爆音")
    if r["silence_ratio"] > 0.35:
        out.append("SILENCE 大段静音")
    if r["hf_mag_ratio"] < 0.10:
        out.append("DULL 高频缺失(糊)")
    if r["flatness"] > 0.45:
        out.append("NOISY 噪声化")
    if r["rms"] < 0.005:
        out.append("QUIET 电平过低")
    if r["dyn_range_db"] < 6:
        out.append("FLAT 动态塌陷")
    if r["dur_s"] > 0 and (r["tail_silence_s"] + r["head_silence_s"]) / r["dur_s"] > 0.20:
        out.append("TAIL_GAP 头尾空白过多")
    if r["stereo_corr"] is not None and r["stereo_corr"] > 0.995:
        out.append("PSEUDO_STEREO 伪立体声")
    if not out:
        out.append("OK")
    return "|".join(out)


def seed_consistency(rows):
    """同 prompt 不同 seed 的结构相似度：用 chroma 序列做 DTW，
    比「平均 MFCC 余弦」靠谱得多——后者连不同 prompt 都能给出 0.94。"""
    groups = defaultdict(list)
    for r in rows:
        tag = r.get("tag", "")
        base = tag.split("_s")[0] if "_s" in tag else tag
        groups[base].append(r)

    print("\n跨 seed 一致性（chroma-DTW，0=同一首；>0.15 说明结构确实变了）")
    print(f"{'prompt':<28}{'n':>3}{'   平均差异':>10}{'   最小差异':>10}   判断")
    for base, items in groups.items():
        if len(items) < 2:
            continue
        chromas = []
        for it in items:
            try:
                y, sr = librosa.load(it["path"], sr=22050, mono=True)
                c = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=512)
                chromas.append(c[:, :400])
            except Exception:
                pass
        if len(chromas) < 2:
            continue
        dists = []
        for i in range(len(chromas)):
            for j in range(i + 1, len(chromas)):
                a, b = chromas[i], chromas[j]
                _, wp = librosa.sequence.dtw(X=a, Y=b, metric="cosine")
                path = wp[::-1]
                cost = np.mean([1 - a[:, x] @ b[:, y] /
                                (np.linalg.norm(a[:, x]) * np.linalg.norm(b[:, y]) + 1e-9)
                                for x, y in path])
                dists.append(float(cost))
        m, mn = float(np.mean(dists)), float(np.min(dists))
        verdict = "几乎同一条(重复)" if m < 0.12 else ("多样性合理" if m < 0.40 else "差异过大,不可控")
        print(f"{base:<28}{len(items):>3}{m:>13.3f}{mn:>12.3f}   {verdict}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", help="run 目录（含 manifest.jsonl）")
    ap.add_argument("--audio", nargs="*", default=[])
    ap.add_argument("--csv", default=None)
    args = ap.parse_args()

    targets, rows = [], []
    if args.runs:
        mp = os.path.join(args.runs, "manifest.jsonl")
        with open(mp, encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
        # manifest 里的相对路径可能相对当前目录，也可能相对 run 目录：逐个候选试，取真实存在的
        for r in rows:
            if not r.get("ok") or not r.get("path"):
                continue
            raw = os.path.abspath(r["path"])
            cand = [
                raw,                                                              # 相对当前目录
                os.path.normpath(os.path.join(os.path.abspath(args.runs), r["path"]))  # 相对 run 目录
                , os.path.join(os.path.abspath(args.runs), os.path.basename(r["path"]))  # 只取文件名兜底
            ]
            for c in cand:
                if os.path.exists(c):
                    r["path"] = c
                    break
            else:
                r["path"] = raw
        targets = [r["path"] for r in rows if r.get("ok")]
    if args.audio:
        targets += args.audio
    if not targets:
        print("没有可评测的音频。先跑 01_batch_gen.py，或用 --audio 指定文件。")
        return

    print(f"{'file':<34}{'dur':>6}{'rms':>8}{'hi8k':>7}{'flat':>7}{'bpm':>7}{'dyn':>7}  判断")
    print("-" * 96)
    results = []
    for p in targets:
        if not os.path.exists(p):
            print(f"缺失: {p}")
            continue
        try:
            r = analyze(p)
        except Exception as e:
            print(f"失败 {os.path.basename(p)}: {e}")
            continue
        r["verdict"] = flags(r)
        results.append(r)
        print(f"{r['file'][:33]:<34}{r['dur_s']:>6}{r['rms']:>8.4f}{r['hi8k_ratio']:>7.3f}"
              f"{r['flatness']:>7.3f}{r['tempo_bpm']:>7.1f}{r['dyn_range_db']:>7.1f}  {r['verdict']}")

    bad = [r for r in results if r["verdict"] != "OK"]
    print(f"\n{len(results)} 首中 {len(bad)} 首有硬伤标签：")
    for r in bad:
        print(f"  - {r['file']}: {r['verdict']}")

    if args.csv and results:
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
            w.writeheader()
            w.writerows(results)
        print(f"\n明细已写入 {args.csv}")

    if args.runs and rows:
        seed_consistency(rows)


if __name__ == "__main__":
    main()
