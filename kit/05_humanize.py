#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
05_humanize.py  ——  ACE-Step 产物「人味」后处理与体检
适配环境：~/ACE-Step-1.5/.venv/bin/python
依赖：numpy scipy soundfile librosa（venv 里都有）

用法：
  体检（改之前先跑，拿到基线数字）
    ~/ACE-Step-1.5/.venv/bin/python ~/mac_music_kit/05_humanize.py \
      --mode measure --in ~/ACE-Step-1.5/runs/ab3_A_final_citypop.flac

  后处理（四件全开）
    ~/ACE-Step-1.5/.venv/bin/python ~/mac_music_kit/05_humanize.py \
      --mode humanize --in in.wav --out out.wav \
      --ir ~/ir/room.wav --transient 1 --rubato 15 --decorr 1 --texture 1

  只做瞬态、关掉其余（单变量对照必须这样跑）
    ... --mode humanize --in in.wav --out out_t.wav --transient 1 --rubato 0 --decorr 0 --texture 0

设计原则：每一个开关都能单独关掉，每次只改一个，再跑 measure 对比。
"""

import argparse
import os
import numpy as np
import soundfile as sf

SR_TARGET = None  # 保持原采样率，不做重采样


# ---------------- 基础 ---------------------------- #
def load(path):
    y, sr = sf.read(path, always_2d=True, dtype='float64')
    return y, sr  # y: (N, C)


def save(path, y, sr):
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    sf.write(path, np.clip(y, -1.0, 1.0), sr)
    print('写出：%s  (%.2f 秒, %d 声道)' % (path, y.shape[0] / sr, y.shape[1]))


def mono(y):
    return y.mean(axis=1) if y.shape[1] > 1 else y[:, 0]


# ---------------- 体检指标 ---------------------------- #
def metrics(y, sr):
    m = mono(y)
    peak = np.max(np.abs(m)) + 1e-12
    rms = np.sqrt(np.mean(m ** 2)) + 1e-12
    crest = 20 * np.log10(peak / rms)

    # 8 kHz 以上能量占比
    sp = np.abs(np.fft.rfft(m * np.hanning(len(m))))
    f = np.fft.rfftfreq(len(m), 1.0 / sr)
    hi = (sp[f >= 8000] ** 2).sum() / max((sp ** 2).sum(), 1e-12)

    # 中侧能量比（比时域相关系数稳健：谐波型音乐相关系数天生偏高）
    ms_db = float('nan')
    # 立体声相关度（仅作参考）
    if y.shape[1] > 1:
        L, R = y[:, 0], y[:, 1]
        if L.std() > 1e-9 and R.std() > 1e-9:
            corr = float(np.corrcoef(L, R)[0, 1])
        M = (L + R) / 2.0
        S = (L - R) / 2.0
        ms_db = 10 * np.log10((np.sum(S ** 2) + 1e-12) / (np.sum(M ** 2) + 1e-12))

    # 瞬态密度与节拍规整度
    onset_ps = float('nan')
    ioi_cv = float('nan')
    try:
        import librosa
        env = librosa.onset.onset_strength(y=m.astype(np.float32), sr=sr)
        idx = librosa.onset.onset_detect(onset_envelope=env, sr=sr, backtrack=False)
        onset_ps = len(idx) / (len(m) / sr)
        times = librosa.frames_to_time(idx, sr=sr)
        if len(times) > 3:
            ioi = np.diff(times)
            ioi_cv = float(np.std(ioi) / (np.mean(ioi) + 1e-9))
    except Exception as e:
        print('  (librosa 不可用，跳过瞬态指标：%s)' % e)

    return {
        'rms': rms,
        'peak': peak,
        'crest_db': crest,
        'hi8k': hi,
        'stereo_corr': corr,
        'ms_db': ms_db,
        'onset_per_sec': onset_ps,
        'ioi_cv': ioi_cv,
        'sec': len(m) / sr,
    }


def report(tag, d):
    print('----- %s -----' % tag)
    print('  时长 %.2f s   rms %.4f   峰值 %.4f' % (d['sec'], d['rms'], d['peak']))
    print('  crest factor %.2f dB        （人声/器乐常见 10–14；压到 6 以下就是「流媒体平」）' % d['crest_db'])
    print('  8k 以上能量占比 %.4f' % d['hi8k'])
    print('  中侧能量比 %.1f dB         （>-25 dB 说明左右几乎相同；-12～-6 dB 才接近真实录音）' % d['ms_db'])
    print('  时域相关度 %.4f（仅参考，谐波型音乐天生偏高，不能当判据）' % d['stereo_corr'])
    print('  瞬态密度 %.2f 次/秒        节拍间隔 CV %.4f（越小越像节拍器）' % (d['onset_per_sec'], d['ioi_cv']))


# ---------------- 四件后处理 ---------------- #
def transient_boost(y, sr, strength=0.6):
    """在 onset 后的 attack 段叠加短时增益，恢复「咔」那一下的上升沿。"""
    import librosa
    out = y.copy()
    env = librosa.onset.onset_strength(y=mono(y).astype(np.float32), sr=sr)
    idx = librosa.onset.onset_detect(onset_envelope=env, sr=sr, backtrack=True)
    hop = 512
    win_ms = 12.0
    n = int(sr * win_ms / 1000.0)
    bump = np.exp(-np.arange(n) / (sr * 0.003))          # 3 ms 衰减
    for i in idx:
        s = int(i * hop)
        e = min(len(out), s + n)
        if s >= len(out):
            continue
        seg = out[s:e] * (1.0 + 0.8 * strength * bump[:e - s])[:, None]
        out[s:e] = seg
    print('  瞬态：检测到 %d 个 onset，attack 段增益 %.1f dB' % (len(idx), 20 * np.log10(1 + 0.8 * strength)))
    return out


def rubato(y, sr, max_ms=12.0, seed=0):
    """极轻的微时序扰动：控制点每 0.4 s 一个，位移平滑插值，不破坏音高。"""
    rng = np.random.RandomState(seed)
    n = y.shape[0]
    pos = np.arange(0.0, n / sr, 0.4)
    if len(pos) < 3:
        return y
    dev = rng.uniform(-max_ms, max_ms, size=len(pos)) / 1000.0
    dev[0] = dev[-1] = 0.0
    dev = np.convolve(dev, np.ones(3) / 3.0, mode='same')   # 平滑，避免咔哒
    t = np.arange(n) / sr
    dev_t = np.interp(t, pos, dev)
    src = t + dev_t
    src = np.clip(src, 0, (n - 1) / sr)
    out = np.empty_like(y)
    for c in range(y.shape[1]):
        out[:, c] = np.interp(src * sr, np.arange(n), y[:, c])
    print('  微时序：控制点 %d 个，最大位移 ±%.1f ms' % (len(pos), max_ms))
    return out


def synth_ir(sr, dur=0.35, seed=1):
    """没给 IR 时生成一个合成房间响应，用于补早期反射。给真 IR 优先用真 IR。"""
    rng = np.random.RandomState(seed)
    n = int(sr * dur)
    t = np.arange(n) / sr
    ir = rng.randn(n) * np.exp(-t / 0.06)
    ir[:int(sr * 0.001)] = 0
    for k in range(1, 6):                                   # 几条离散早期反射
        p = int(sr * (0.003 * k + 0.002 * k * k))
        if p < n:
            ir[p] += (0.6 / k) * (1 if k % 2 else -1)
    ir /= np.max(np.abs(ir)) + 1e-12
    return ir


def room_conv(y, sr, ir_path=None, wet=0.35):
    from scipy.signal import fftconvolve
    if ir_path and os.path.exists(ir_path):
        ir, irs = sf.read(ir_path, always_2d=True, dtype='float64')
        irm = mono(ir)
        if irs != sr:
            t = np.arange(int(len(irm) * sr / irs)) / sr
            irm = np.interp(t, np.arange(len(irm)) / irs, irm)
        src = '真实 IR：' + os.path.basename(ir_path)
    else:
        irm = synth_ir(sr)
        src = '合成 IR（无外部 IR 时）'
    out = np.empty_like(y)
    for c in range(y.shape[1]):
        # 关键：每个声道用各自房间响应，否则卷积只改音色、不改空间感
        if y.shape[1] > 1:
            irc = irm if c == 0 else (np.roll(irm, int(sr * 0.007 * c)) *
                                     (1.0 + 0.15 * c))
        else:
            irc = irm
        w = fftconvolve(y[:, c], irc)[:y.shape[0]]
        w /= max(np.max(np.abs(w)), 1e-12) / max(np.max(np.abs(y[:, c])), 1e-12)
        out[:, c] = (1 - wet) * y[:, c] + wet * w
    print('  空间：%s，湿比 %.2f' % (src, wet))
    return out


def decorrelate(y, sr, amount=0.35, delay_ms=3.0):
    """把左右声道去相关：一侧加微小延时与少量交叉项。只对真立体声有意义。"""
    if y.shape[1] < 2:
        print('  去相关：单声道，跳过（先确认生成结果是立体声）')
        return y
    M = (y[:, 0] + y[:, 1]) / 2.0
    S = (y[:, 0] - y[:, 1]) / 2.0
    # 从单声道取 6 kHz 以上成分做新的侧向信号：高频本来就不该完全相干
    n = len(M)
    sp = np.fft.rfft(M)
    f = np.fft.rfftfreq(n, 1.0 / sr)
    sp[f < 6000] = 0
    hf = np.fft.irfft(sp, n)
    hf /= max(np.max(np.abs(hf)), 1e-12)
    hf *= max(np.max(np.abs(S)), 1e-9) * 6.0 * amount
    S2 = S * (1 - amount) + hf * amount
    out = np.stack([M + S2, M - S2], axis=1)
    m2 = (out[:, 0] + out[:, 1]) / 2
    s2 = (out[:, 0] - out[:, 1]) / 2
    print('  去相关：高频侧向注入 amount=%.2f，中侧比由 %.1f dB 变为 %.1f dB'
          % (amount,
             10 * np.log10((np.sum(S ** 2) + 1e-12) / (np.sum(M ** 2) + 1e-12)),
             10 * np.log10((np.sum(s2 ** 2) + 1e-12) / (np.sum(m2 ** 2) + 1e-12))))
    return out


def texture(y, sr, hiss_db=-56.0, sat=0.25, seed=2):
    """磁带嘶声 + 轻饱和。嘶声压在 -56 dBFS 量级，只为补底，不为 audible。"""
    rng = np.random.RandomState(seed)
    n = y.shape[0]
    noise = rng.randn(n)
    sp = np.fft.rfft(noise)
    f = np.fft.rfftfreq(n, 1.0 / sr)
    sp[(f < 3000) | (f > min(14000, sr / 2 - 1))] *= 0.02
    noise = np.fft.irfft(sp, n)
    noise /= np.max(np.abs(noise)) + 1e-12
    amp = 10 ** (hiss_db / 20.0)
    out = y + amp * noise[:, None]
    if sat > 0:
        k = 1.0 + 2.0 * sat
        wet = np.tanh(k * out) / np.tanh(k)
        out = (1 - 0.35 * sat) * out + (0.35 * sat) * wet
    print('  纹理：嘶声 %.0f dBFS，饱和度 %.2f' % (hiss_db, sat))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['measure', 'humanize'], required=True)
    ap.add_argument('--in', dest='inp', required=True)
    ap.add_argument('--out', dest='out')
    ap.add_argument('--ir', default=None)
    ap.add_argument('--transient', type=float, default=1.0)
    ap.add_argument('--rubato', type=float, default=12.0)
    ap.add_argument('--decorr', type=float, default=0.35)
    ap.add_argument('--texture', type=float, default=1.0)
    ap.add_argument('--wet', type=float, default=0.35)
    ap.add_argument('--seed', type=int, default=0)
    a = ap.parse_args()

    y, sr = load(a.inp)
    print('载入：%s  %.2f 秒  %d 声道  %d Hz' % (a.inp, y.shape[0] / sr, y.shape[1], sr))

    if a.mode == 'measure':
        report('基线', metrics(y, sr))
        return

    if not a.out:
        raise SystemExit('humanize 模式必须给 --out')

    out = y
    if a.transient > 0:
        out = transient_boost(out, sr, a.transient)
    if a.rubato > 0:
        out = rubato(out, sr, a.rubato, a.seed)
    out = room_conv(out, sr, a.ir, a.wet)
    if a.decorr > 0:
        out = decorrelate(out, sr, a.decorr)
    if a.texture > 0:
        out = texture(out, sr, sat=0.35 * a.texture)

    base_rms = np.sqrt(np.mean(mono(y) ** 2)) + 1e-12
    cur_rms = np.sqrt(np.mean(mono(out) ** 2)) + 1e-12
    g = base_rms / cur_rms
    peak_after = np.max(np.abs(out * g))
    if peak_after <= 0.999:
        out = out * g
        print('  响度对齐：增益 %.2f dB，rms %.4f -> %.4f（峰值 %.4f 未触顶）'
              % (20 * np.log10(g), cur_rms, np.sqrt(np.mean(mono(out) ** 2)),
                 np.max(np.abs(out))))
    else:
        lim = 0.999 / peak_after
        out = out * g * lim
        print('  响度对齐：想加 %.2f dB，但峰值会到 %.3f，实际改为 %.2f dB（响度未能完全对齐，报告时须注明）'
              % (20 * np.log10(g), peak_after, 20 * np.log10(g * lim)))
    save(a.out, out, sr)
    report('处理后', metrics(out, sr))


if __name__ == '__main__':
    main()
