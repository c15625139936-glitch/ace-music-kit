#!/usr/bin/env python3
"""
04_micro_music.py — 一台 16GB Mac 就能训的「微型文生音乐模型」

这不是 ACE-Step，也不是玩具 demo 的糊弄版：它把文生音乐的最小闭环完整走一遍，
每一层都对应真实模型里的一个模块，只是把规模缩到能在 M4 上几分钟跑完：

    caption ──▶ 文本编码(词哈希+MLP，对应 UMT5/LM)  ┐
                                                   ├─▶ DiT(adaLN 条件注入) ──▶ 预测 latent
    noise σ ───────────────────────────────────────┘
                                                     │
    latent ──▶ 微型 VAE 解码器（对应 DCAE/1D-VAE）──▶ mel ──▶ Griffin-Lim ──▶ 波形

训练用 flow matching（和 ACE-Step / Stable Diffusion 3 同一套目标）：
    x_σ = (1-σ)·x0 + σ·ε        target = x0        loss = MSE(pred, x0)

用法：
    # 1) 训练（默认 AE 预训练 200 步 + 联合训练 600 步）
    python 04_micro_music.py --mode train --data ~/acestep_data/my_style_lora \
        --out ./micro_out --steps 600

    # 2) 生成
    python 04_micro_music.py --mode sample --out ./micro_out \
        --caption "citypop, warm female vocal, analog synth, 80s chorus" --n-samples 3

    # 3) 消融：把 CFG 关掉看差异（这是项目三最省事的实验）
    python 04_micro_music.py --mode sample --out ./micro_out --cfg 1.0

只依赖 torch + numpy + ffmpeg（音频解码走 ffmpeg CLI，mel/GL 全部自己实现，不装 librosa/torchaudio）。
"""

import argparse
import glob
import json
import math
import os
import random
import subprocess
import sys
import time

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

SR = 22050
N_FFT = 1024
HOP = 256
N_MELS = 64
FMIN, FMAX = 20.0, 8000.0


# ---------------------------------------------------------------- 音频 I/O
def load_audio(path, sr=SR):
    """用 ffmpeg 解码成 float32 mono，避免 torchaudio 后端依赖问题。"""
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr),
           "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def mel_basis(sr=SR, n_fft=N_FFT, n_mels=N_MELS, fmin=FMIN, fmax=FMAX):
    """HTK mel 滤波器组，(n_mels, 1+n_fft/2)，numpy 版，等价 librosa.filters.mel。"""
    def hz2mel(f): return 2595.0 * np.log10(1.0 + f / 700.0)
    def mel2hz(m): return 700.0 * (10.0 ** (m / 2595.0) - 1.0)
    freqs = np.linspace(0, sr / 2, 1 + n_fft // 2)
    pts = mel2hz(np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2))
    fb = np.zeros((n_mels, len(freqs)), dtype=np.float32)
    for i in range(n_mels):
        l, c, r = pts[i], pts[i + 1], pts[i + 2]
        left = (freqs - l) / max(c - l, 1e-8)
        right = (r - freqs) / max(r - c, 1e-8)
        fb[i] = np.maximum(0.0, np.minimum(left, right))
    fb /= np.maximum(fb.sum(axis=1, keepdims=True), 1e-8)
    return fb


MEL_FB = torch.from_numpy(mel_basis())

_WIN = torch.hann_window(N_FFT)


def wav_to_mel(wav):
    """numpy float32 -> (n_mels, T) 对数 mel（log1p 压缩，和 ACE-Step 的做法同源）。"""
    x = torch.from_numpy(wav).float()
    if x.numel() < N_FFT:
        x = F.pad(x, (0, N_FFT - x.numel()))
    spec = torch.stft(x, N_FFT, HOP, window=_WIN, center=True, return_complex=True)
    mag = spec.abs()
    mel = MEL_FB @ mag
    return torch.log1p(mel)


def pad_time(mel, mult=16):
    """把时间维补到 mult 的整数倍，解码后再裁回来。"""
    T = mel.shape[-1]
    Tp = ((T + mult - 1) // mult) * mult
    return F.pad(mel, (0, Tp - T)), T


def griffin_lim(mag, iters=40, hop=HOP, n_fft=N_FFT):
    """从线性幅度谱迭代恢复相位。质量粗糙是刻意的——这里只保证闭环跑通。"""
    mag = mag.clamp_min(1e-4)
    phase = torch.rand(mag.shape, device=mag.device) * 2 * math.pi
    for _ in range(iters):
        spec = torch.polar(mag, phase)
        x = torch.istft(spec, n_fft, hop, window=_WIN, center=True)
        phase = torch.angle(torch.stft(x, n_fft, hop, window=_WIN, center=True, return_complex=True))
    spec = torch.polar(mag, phase)
    return torch.istft(spec, n_fft, hop, window=_WIN, center=True)


# ---------------------------------------------------------------- 微型 VAE
class Encoder(nn.Module):
    """mel(1,64,T) -> latent(32,8,T/16)，时间压缩 16×、频率压缩 8×（ACE 是 1920×@1D，这里用 2D 版省事）"""

    def __init__(self, ch=64):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(1, ch, 5, 2, 2), nn.SiLU(),          # 64xT -> ch,32,T/2
            nn.Conv2d(ch, ch * 2, 5, 2, 2), nn.SiLU(),     # -> 2ch,16,T/4
            nn.Conv2d(ch * 2, ch * 4, 5, 2, 2), nn.SiLU(),  # -> 4ch,8,T/8
            nn.Conv2d(ch * 4, 32, 3, (1, 2), 1),            # -> 32,8,T/16
        )

    def forward(self, x):
        return self.net(x)


class Decoder(nn.Module):
    def __init__(self, ch=64):
        super().__init__()
        self.net = nn.Sequential(
            nn.ConvTranspose2d(32, ch * 4, 3, (1, 2), 1, output_padding=(0, 1)), nn.SiLU(),
            nn.ConvTranspose2d(ch * 4, ch * 2, 5, 2, 2, output_padding=(1, 1)), nn.SiLU(),
            nn.ConvTranspose2d(ch * 2, ch, 5, 2, 2, output_padding=(1, 1)), nn.SiLU(),
            nn.ConvTranspose2d(ch, 1, 5, 2, 2, output_padding=(1, 1)),
        )

    def forward(self, z):
        return self.net(z)


class MicroVAE(nn.Module):
    def __init__(self, ch=64):
        super().__init__()
        self.enc = Encoder(ch)
        self.dec = Decoder(ch)

    def encode(self, mel):        # (B,1,64,T) -> (B,32,8,T/16)
        return self.enc(mel)

    def decode(self, z):          # -> (B,1,64,T*16)
        return self.dec(z)


# ---------------------------------------------------------------- 文本条件
class CaptionEncoder(nn.Module):
    """词哈希嵌入 + 均值池化 + MLP。真实模型这里是 UMT5-768 或 Qwen3；这里保留的是
    『caption 必须变成一个条件向量、并且能泛化到没见过的词』这个机制本身。"""

    def __init__(self, dim=256, buckets=1024):
        super().__init__()
        self.buckets = buckets
        self.emb = nn.Embedding(buckets, 128)
        self.mlp = nn.Sequential(nn.Linear(128, dim), nn.SiLU(), nn.Linear(dim, dim))

    def forward(self, captions, device):
        ids = []
        for c in captions:
            toks = [w for w in c.lower().replace(",", " ").replace(".", " ").split() if w]
            h = [hash(w) % self.buckets for w in toks] or [0]
            ids.append(h[:64])
        lengths = [len(i) for i in ids]
        flat = torch.tensor([i for row in ids for i in row], device=device)
        offs = torch.tensor([0] + list(np.cumsum(lengths))[:-1], device=device)
        e = self.emb(flat)                       # (sum_len, 128)
        # segment mean：每个样本自己的词取平均
        out = torch.zeros(len(ids), e.size(1), device=device)
        counts = torch.zeros(len(ids), 1, device=device)
        for b in range(len(ids)):
            out[b] = e[offs[b]:offs[b] + lengths[b]].mean(0)
            counts[b] = 1.0
        return self.mlp(out)


# ---------------------------------------------------------------- DiT
def timestep_embedding(t, dim):
    half = dim // 2
    freqs = torch.exp(-math.log(10000) * torch.arange(half, device=t.device).float() / half)
    a = t.float().unsqueeze(1) * freqs.unsqueeze(0)
    return torch.cat([torch.sin(a), torch.cos(a)], dim=1)


class Block(nn.Module):
    """adaLN-Zero DiT block：条件通过 scale/shift/gate 注入，和 ACE-Step 的 DiT 一致。"""

    def __init__(self, dim, heads=8, mlp=4):
        super().__init__()
        self.n1 = nn.LayerNorm(dim, elementwise_affine=False)
        self.attn = nn.MultiheadAttention(dim, heads, batch_first=True)
        self.n2 = nn.LayerNorm(dim, elementwise_affine=False)
        self.ff = nn.Sequential(nn.Linear(dim, dim * mlp), nn.GELU(), nn.Linear(dim * mlp, dim))
        self.mod = nn.Sequential(nn.SiLU(), nn.Linear(dim, dim * 6))
        nn.init.zeros_(self.mod[-1].weight); nn.init.zeros_(self.mod[-1].bias)

    def forward(self, x, c):
        s1, b1, g1, s2, b2, g2 = self.mod(c).chunk(6, dim=1)
        h = self.n1(x) * (1 + s1.unsqueeze(1)) + b1.unsqueeze(1)
        h, _ = self.attn(h, h, h, need_weights=False)
        x = x + g1.unsqueeze(1) * h
        h = self.n2(x) * (1 + s2.unsqueeze(1)) + b2.unsqueeze(1)
        x = x + g2.unsqueeze(1) * self.ff(h)
        return x


class MicroDiT(nn.Module):
    def __init__(self, latent_dim=256, tokens=344, dim=256, layers=8, heads=8, cond_dim=256):
        super().__init__()
        self.inp = nn.Linear(latent_dim, dim)
        self.pos = nn.Parameter(torch.zeros(1, tokens, dim))
        self.t_mlp = nn.Sequential(nn.Linear(256, dim), nn.SiLU(), nn.Linear(dim, dim))
        self.c_mlp = nn.Sequential(nn.Linear(cond_dim, dim), nn.SiLU(), nn.Linear(dim, dim))
        self.blocks = nn.ModuleList([Block(dim, heads) for _ in range(layers)])
        self.norm = nn.LayerNorm(dim, elementwise_affine=False)
        self.mod = nn.Sequential(nn.SiLU(), nn.Linear(dim, dim * 2))
        nn.init.zeros_(self.mod[-1].weight); nn.init.zeros_(self.mod[-1].bias)
        self.out = nn.Linear(dim, latent_dim)

    def forward(self, z, sigma, cond):
        """z: (B,T,D) latent; sigma: (B,) in [0,1]; cond: (B,cond_dim)"""
        x = self.inp(z) + self.pos
        c = self.t_mlp(timestep_embedding(sigma, 256)) + self.c_mlp(cond)
        for blk in self.blocks:
            x = blk(x, c)
        s, b = self.mod(c).chunk(2, dim=1)
        x = self.norm(x) * (1 + s.unsqueeze(1)) + b.unsqueeze(1)
        return self.out(x)


# ---------------------------------------------------------------- 数据
def collect_files(data_dir):
    pats = ["*.mp3", "*.wav", "*.flac", "*.m4a"]
    files = []
    for p in pats:
        files += sorted(glob.glob(os.path.join(os.path.expanduser(data_dir), p)))
    return files


def read_caption(data_dir, path):
    stem = os.path.splitext(os.path.basename(path))[0]
    for cand in [os.path.join(data_dir, stem + ".caption.txt"),
                 os.path.join(data_dir, stem + ".json")]:
        if os.path.exists(cand):
            if cand.endswith(".json"):
                try:
                    return json.load(open(cand, encoding="utf-8")).get("caption", "") or ""
                except Exception:
                    return ""
            txt = open(cand, encoding="utf-8").read().strip()
            if txt:
                return txt
    return ""


def build_dataset(data_dir, seconds, max_files=0):
    files = collect_files(data_dir)
    if max_files:
        files = files[:max_files]
    if not files:
        raise SystemExit(f"在 {data_dir} 找不到音频（*.mp3/*.wav/*.flac/*.m4a）")
    mels, caps = [], []
    for f in files:
        try:
            wav = load_audio(f)
        except Exception as e:
            print(f"  跳过 {os.path.basename(f)}: {e}")
            continue
        mel = wav_to_mel(wav)
        mels.append(mel)
        caps.append(read_caption(data_dir, f) or "music")
        print(f"  {os.path.basename(f):40s} {wav.shape[0]/SR:6.1f}s  frames={mel.shape[-1]}")
    print(f"载入 {len(mels)} 首，caption 示例：{caps[0][:60]!r}")
    return mels, caps


def crop_batch(mels, caps, batch, frames, device):
    idx = [random.randrange(len(mels)) for _ in range(batch)]
    xs = []
    for i in idx:
        m = mels[i]
        T = m.shape[-1]
        if T <= frames:
            keep, Tp = pad_time(m.unsqueeze(0))
            xs.append(keep)
        else:
            s = random.randrange(0, T - frames + 1)
            xs.append(m[:, s:s + frames].unsqueeze(0))
    x = torch.cat(xs, 0).unsqueeze(1).to(device)
    return x, [caps[i] for i in idx]


# ---------------------------------------------------------------- 训练 / 采样
def train(args):
    dev = torch.device(args.device)
    torch.manual_seed(args.seed); random.seed(args.seed); np.random.seed(args.seed)
    (mels, caps) = build_dataset(args.data, args.seconds, args.max_files)

    frames = (args.seconds * SR) // HOP
    frames = ((frames + 15) // 16) * 16          # 保证能被 16 整除
    tok_t = frames // 16
    tokens = tok_t                                # 频率维(8×32)折进通道，序列长度就是时间步数
    print(f"片段 {args.seconds}s -> mel frames={frames}, latent={tok_t} steps × 256 dim = {tokens} tokens")

    vae = MicroVAE(args.ae_ch).to(dev)
    dit = MicroDiT(tokens=tokens, latent_dim=8 * 32, dim=args.dim, layers=args.layers,
                   heads=args.heads, cond_dim=args.dim).to(dev)
    cap_enc = CaptionEncoder(args.dim).to(dev)

    opt_ae = torch.optim.AdamW(vae.parameters(), lr=args.lr)
    opt_dit = torch.optim.AdamW(list(dit.parameters()) + list(cap_enc.parameters()), lr=args.lr)

    def get_latent(x):
        z = vae.encode(x)
        return z

    # ---- 阶段 1：AE 预训练（让 latent 空间先可用）
    print("\n[1/2] AE 预训练")
    t0 = time.time()
    for step in range(1, args.ae_pretrain + 1):
        x, _ = crop_batch(mels, caps, args.batch, frames, dev)
        rec = vae.decode(vae.encode(x))
        rec = rec[..., :x.shape[-1]]
        loss = F.l1_loss(rec, x) + F.mse_loss(rec, x)
        opt_ae.zero_grad(); loss.backward(); opt_ae.step()
        if step % max(1, args.ae_pretrain // 10) == 0 or step == 1:
            print(f"  ae step {step:4d}/{args.ae_pretrain}  recon={loss.item():.4f}  "
                  f"({time.time()-t0:.1f}s)")

    # latent 标准化系数
    with torch.no_grad():
        xs, _ = crop_batch(mels, caps, min(args.batch, len(mels)), frames, dev)
        zs = vae.encode(xs)
        z_std = zs.std().item() + 1e-6
    print(f"  latent std={z_std:.3f} -> 训练时按 1/std 归一化")

    # ---- 阶段 2：DiT flow-matching
    print("\n[2/2] DiT flow matching（target = x0，σ 采 logit-normal）")
    t0 = time.time()
    dit.train(); cap_enc.train()
    ema_loss = None
    for step in range(1, args.steps + 1):
        x, cs = crop_batch(mels, caps, args.batch, frames, dev)
        with torch.no_grad():
            z0 = vae.encode(x) / z_std
            B = z0.shape[0]
            z0 = z0.permute(0, 3, 2, 1).reshape(B, tok_t, -1)     # (B,T,32)
        cond = cap_enc(cs, dev)
        # CFG dropout：训练时随机丢掉条件，采样才能用 cfg>1
        drop = (torch.rand(B, 1, device=dev) < args.cfg_drop).float()
        cond = cond * (1 - drop)
        s = torch.sigmoid(torch.randn(B, device=dev) * 1.0)      # logit-normal(0,1)
        s_v = s.view(B, 1, 1)
        noise = torch.randn_like(z0)
        zt = (1 - s_v) * z0 + s_v * noise
        pred = dit(zt, s, cond)
        loss = F.mse_loss(pred, z0)
        opt_dit.zero_grad(); loss.backward()
        torch.nn.utils.clip_grad_norm_(list(dit.parameters()) + list(cap_enc.parameters()), 1.0)
        opt_dit.step()
        # AE 用 1/10 学习率继续微调
        for g in opt_ae.param_groups:
            g["lr"] = args.lr * 0.1
        rec = vae.decode(vae.encode(x))
        ae_loss = F.l1_loss(rec[..., :x.shape[-1]], x)
        opt_ae.zero_grad(); ae_loss.backward(); opt_ae.step()

        ema_loss = loss.item() if ema_loss is None else 0.98 * ema_loss + 0.02 * loss.item()
        if step % max(1, args.steps // 15) == 0 or step == 1:
            print(f"  step {step:5d}/{args.steps}  fm={loss.item():.4f}  ema={ema_loss:.4f}  "
                  f"ae={ae_loss.item():.3f}  ({time.time()-t0:.1f}s)")

    os.makedirs(args.out, exist_ok=True)
    torch.save({"vae": vae.state_dict(), "dit": dit.state_dict(), "cap": cap_enc.state_dict(),
                "meta": {"tokens": tokens, "tok_t": tok_t, "frames": frames, "dim": args.dim,
                         "layers": args.layers, "heads": args.heads, "ae_ch": args.ae_ch,
                         "z_std": z_std, "seconds": args.seconds}},
               os.path.join(args.out, "micro.pt"))
    print(f"\n权重已存：{os.path.join(args.out, 'micro.pt')}")
    return args.out


@torch.no_grad()
def sample(args):
    dev = torch.device(args.device)
    ck = torch.load(os.path.join(args.out, "micro.pt"), map_location=dev, weights_only=False)
    meta = ck["meta"]
    vae = MicroVAE(meta["ae_ch"]).to(dev).eval()
    dit = MicroDiT(tokens=meta["tokens"], latent_dim=8 * 32, dim=meta["dim"], layers=meta["layers"],
                   heads=meta["heads"], cond_dim=meta["dim"]).to(dev).eval()
    cap_enc = CaptionEncoder(meta["dim"]).to(dev).eval()
    vae.load_state_dict(ck["vae"]); dit.load_state_dict(ck["dit"]); cap_enc.load_state_dict(ck["cap"])

    torch.manual_seed(args.seed)
    tok_t, z_std, frames = meta["tok_t"], meta["z_std"], meta["frames"]
    pins = torch.from_numpy(np.linalg.pinv(MEL_FB.numpy()))   # mel -> linear mag（最小二乘）
    os.makedirs(os.path.join(args.out, "samples"), exist_ok=True)
    manifest = []

    for i in range(args.n_samples):
        cond = cap_enc([args.caption], dev)
        z = torch.randn(1, tok_t, 256, device=dev)
        steps = args.sample_steps
        sigmas = torch.linspace(1.0, 0.0, steps + 1, device=dev)
        t0 = time.time()
        for k in range(steps):
            s_cur, s_next = sigmas[k], sigmas[k + 1]
            s_batch = s_cur.view(1).expand(1)
            if args.cfg > 1.0:
                pred_c = dit(z, s_batch, cond)
                pred_u = dit(z, s_batch, torch.zeros_like(cond))
                pred = pred_u + args.cfg * (pred_c - pred_u)      # CFG：放大条件方向
            else:
                pred = dit(z, s_batch, cond)
            v = (z - pred) / s_cur.clamp_min(1e-3)                # flow matching 的 velocity
            z = z - (s_cur - s_next) * v
        gen_s = time.time() - t0

        # latent -> mel -> 线性幅度 -> Griffin-Lim -> wav
        zz = z.reshape(1, tok_t, 8, 32).permute(0, 3, 2, 1) * z_std
        mel = vae.decode(zz)[..., :frames]
        lin = torch.clamp(torch.expm1(mel.squeeze(0)), min=0)     # 逆 log1p
        mag = torch.clamp(pins @ lin, min=0)
        wav = griffin_lim(mag, iters=args.gl_iters)
        wav = wav.reshape(-1)[:int(meta["seconds"] * SR)]   # istft 返回 (B,T)，取成 1D 再截断
        p = os.path.join(args.out, "samples", f"sample_{i:02d}_cfg{args.cfg:.1f}.wav")
        import wave
        arr = (wav.clamp(-1, 1).cpu().numpy() * 32767).astype(np.int16)
        with wave.open(p, "w") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(arr.tobytes())
        print(f"  sample {i}: {p}  ({arr.shape[0]/SR:.1f}s, 采样 {gen_s:.2f}s, "
              f"RTF={gen_s/(arr.shape[0]/SR):.3f})")
        manifest.append({"file": p, "caption": args.caption, "cfg": args.cfg,
                         "steps": steps, "sample_time_s": round(gen_s, 3),
                         "seconds": round(arr.shape[0] / SR, 2)})

    with open(os.path.join(args.out, "samples", f"manifest_cfg{args.cfg:.1f}.jsonl"), "w") as f:
        for m in manifest:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["train", "sample"], default="train")
    ap.add_argument("--data", default="~/acestep_data/my_style_lora")
    ap.add_argument("--out", default="./micro_out")
    ap.add_argument("--caption", default="citypop, warm female vocal, analog synth, 80s chorus")
    ap.add_argument("--device", default="auto", help="auto/mps/cpu")
    ap.add_argument("--seconds", type=int, default=8)
    ap.add_argument("--batch", type=int, default=2)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--dim", type=int, default=256)
    ap.add_argument("--layers", type=int, default=8)
    ap.add_argument("--heads", type=int, default=8)
    ap.add_argument("--ae-ch", type=int, default=64)
    ap.add_argument("--ae-pretrain", type=int, default=200)
    ap.add_argument("--steps", type=int, default=600)
    ap.add_argument("--cfg-drop", type=float, default=0.1)
    ap.add_argument("--cfg", type=float, default=1.5)
    ap.add_argument("--sample-steps", type=int, default=20)
    ap.add_argument("--gl-iters", type=int, default=40)
    ap.add_argument("--n-samples", type=int, default=2)
    ap.add_argument("--max-files", type=int, default=0)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    if args.device == "auto":
        args.device = "mps" if torch.backends.mps.is_available() else "cpu"

    print(f"torch {torch.__version__} | device={args.device}")
    if args.mode == "train":
        train(args)
    else:
        sample(args)


if __name__ == "__main__":
    main()
