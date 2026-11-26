#!/usr/bin/env python3
"""
factory.py (v2) — 架在 ACE-Step 之上的生产框架。

v2 相对 v1 的修正：
  1. 不再把峰值钉到 0.999（v1 这样做了，导致 crest 变成假指标：峰值被固定后，crest 只反映"这首有多轻"）；
     改为只对超过 0.999 的样本做软限峰，响度统一留到交付时 ffmpeg loudnorm。
  2. --reuse 从 raw/manifest.jsonl 读 seed（ACE-Step 产物名是 UUID，v1 按文件名解析会崩）。
  3. 新增 post.eq_highshelf（dB），把已验证的 4 kHz 高架 EQ 纳入签名。
  4. 质检报告逐项标 P/F，而不是只给一个总分。

用法：
  python factory.py --plan plans/citypop_30s.yaml --out ~/factory_out/x
  python factory.py --plan plans/citypop_30s.yaml --out ~/factory_out/x --reuse
  python factory.py --plan p.yaml --out /tmp/smoke --from-wav some.wav
"""
import argparse
import glob
import importlib.util
import json
import os
import shutil
import subprocess
import time

import numpy as np

try:
    import ops
except Exception:
    ops = None

KIT = os.path.expanduser("~/mac_music_kit")


def _load_humanize():
    for cand in (os.path.join(KIT, "05_humanize.py"),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mac_music_kit", "05_humanize.py")):
        if os.path.exists(cand):
            spec = importlib.util.spec_from_file_location("humanize", cand)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            return m
    raise SystemExit("找不到 05_humanize.py，请确认 ~/mac_music_kit/ 存在")


def load_plan(path):
    try:
        import yaml
    except ImportError:
        raise SystemExit("缺 pyyaml：~/ACE-Step-1.5/.venv/bin/pip install pyyaml")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def compile_caption(p):
    if p.get("caption_text"):
        return str(p["caption_text"]).strip()
    c = p.get("caption", {}) or {}
    parts = []
    for k in ("genre", "era", "vocal", "instruments", "mood", "mix"):
        v = c.get(k)
        if not v:
            continue
        if isinstance(v, (list, tuple)):
            parts.extend([str(x).strip() for x in v if str(x).strip()])
        else:
            parts.append(str(v).strip())
    s = ", ".join(dict.fromkeys(parts))
    if c.get("avoid"):
        s += ". avoid: " + (", ".join(c["avoid"]) if isinstance(c["avoid"], (list, tuple)) else str(c["avoid"]))
    return s


def gen_candidates(plan, caption, out_dir, args):
    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler
    from acestep.inference import GenerationParams, GenerationConfig, generate_music
    import inspect

    os.makedirs(out_dir, exist_ok=True)
    dit = AceStepHandler()
    sig = inspect.signature(dit.initialize_service)
    kw = {"project_root": os.getcwd(), "config_path": plan.get("model", "acestep-v15-turbo"), "device": args.device}
    for extra in ("offload_to_cpu", "offload_dit_to_cpu", "quantization"):
        if extra in sig.parameters and getattr(args, extra, None):
            kw[extra] = getattr(args, extra)
    dit.initialize_service(**kw)

    llm = None
    if not plan.get("no_lm", True):
        llm = LLMHandler()
        try:
            llm.initialize(checkpoint_dir=args.checkpoint_dir,
                           lm_model_path=plan.get("lm_model", "acestep-5Hz-lm-0.6B"),
                           backend=plan.get("lm_backend", "mlx"), device=args.device)
        except Exception as e:
            print("[init] LM 不可用，回退 DiT-only：%s" % e)
            llm = None

    rows = []
    base = int(plan.get("base_seed", 1201))
    for k in range(int(plan.get("candidates", 4))):
        seed = base + k * 17
        params = GenerationParams(
            task_type="text2music",
            caption=caption,
            lyrics=plan.get("lyrics", "[Instrumental]"),
            instrumental=bool(plan.get("instrumental", True)),
            duration=float(plan.get("duration", 30)),
            inference_steps=int(plan.get("steps", 8)),
            shift=float(plan.get("shift", 3.0)),
            seed=seed,
            thinking=llm is not None,
            vocal_language=plan.get("language", "unknown"),
        )
        cfg = GenerationConfig(batch_size=1, audio_format="flac", use_random_seed=False, seeds=[seed])
        t0 = time.time()
        try:
            res = generate_music(dit, llm, params, cfg, save_dir=out_dir)
            if not res.success:
                print("[FAIL] seed=%d %s" % (seed, res.error))
                continue
            row = {"seed": seed, "path": res.audios[0]["path"], "caption": caption,
                   "gen_s": round(time.time() - t0, 2)}
            rows.append(row)
            print("[GEN] seed=%d  %.1fs  -> %s" % (seed, row["gen_s"], os.path.basename(row["path"])))
        except Exception as e:
            print("[ERR] seed=%d  %s" % (seed, e))
    if rows:
        with open(os.path.join(out_dir, "manifest.jsonl"), "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def read_manifest(raw_dir):
    mp = os.path.join(raw_dir, "manifest.jsonl")
    out = []
    if os.path.exists(mp):
        with open(mp, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("path") and os.path.exists(r["path"]):
                    out.append(r)
    return out


def crest_db(y):
    m = np.sqrt(np.mean(y ** 2)) + 1e-12
    return float(20 * np.log10((np.max(np.abs(y)) + 1e-12) / m))


def apply_post(h, wav_in, wav_out, post):
    """后处理签名。峰值只做软限不缩放——否则 crest 立刻变成假指标。"""
    y, sr = h.load(wav_in)
    c_in = crest_db(y)
    if post.get("transient", 0):
        y = h.transient_boost(y, sr, strength=float(post["transient"]))
    if post.get("rubato", 0):
        y = h.rubato(y, sr, max_ms=float(post["rubato"]))
    if post.get("wet", 0):
        y = h.room_conv(y, sr, ir_path=post.get("ir"), wet=float(post["wet"]))
    if post.get("decorr", 0):
        y = h.decorrelate(y, sr, amount=float(post["decorr"]))
    if post.get("texture", 0):
        y = h.texture(y, sr, sat=float(post.get("sat", 0.25)))
    if post.get("eq_highshelf"):
        g = float(post["eq_highshelf"])
        tmp = wav_out + ".tmp.wav"
        h.save(tmp, y, sr)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp,
                        "-af", "highshelf=f=4000:g=%g" % g, wav_out], check=True)
        os.remove(tmp)
    else:
        y = np.clip(y, -0.999, 0.999)
        h.save(wav_out, y, sr)
    print("  [post] crest 处理前 %.2f dB" % c_in)
    return c_in


def qc(h, wav_path, rules, c_in=None):
    y, sr = h.load(wav_path)
    d = h.metrics(y, sr)
    checks = []
    for key, rng in (("crest_db", rules.get("crest")), ("ms_db", rules.get("ms_db")), ("hi8k", rules.get("hi8k"))):
        if not rng or d.get(key) is None:
            continue
        lo, hi = float(rng[0]), float(rng[1])
        checks.append({"name": key, "value": round(d[key], 4), "range": [lo, hi], "ok": lo <= d[key] <= hi})
    if rules.get("min_onset_cv"):
        v = d.get("ioi_cv") or 0
        checks.append({"name": "ioi_cv", "value": round(v, 4),
                       "range": [float(rules["min_onset_cv"]), None], "ok": v >= float(rules["min_onset_cv"])})
    passed = all(c["ok"] for c in checks) if checks else True
    score = sum(1 for c in checks if c["ok"]) / max(len(checks), 1)
    return {"metrics": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()},
            "checks": checks, "passed": passed, "score": round(score, 3), "crest_pre_post": c_in}


def deliver(plan, cands, out_dir, plan_path):
    slug = plan.get("id", "track")
    ddir = os.path.join(out_dir, "deliver", slug)
    os.makedirs(ddir, exist_ok=True)
    scored = [c for c in cands if c.get("qc")]

    def keyf(c):
        m = c["qc"]["metrics"]
        return (-c["qc"]["score"], -float(m.get("hi8k") or 0), abs(float(m.get("crest_db") or 0) - 11.0))

    best = sorted(scored, key=keyf)[0] if scored else None

    manifest = {"plan_id": slug, "plan_file": os.path.abspath(plan_path),
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "candidates": len(cands), "best_seed": best["seed"] if best else None,
                "model_id": plan.get("model_id") or "unregistered",
                "license": plan.get("license", {}),
                "ai_disclosure": plan.get("disclosure", {"ai_generated": True,
                                                         "model": plan.get("model", "acestep-v15-turbo")})}
    with open(os.path.join(ddir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    head = ["# 质检报告 · %s" % slug, "",
            "| seed | crest 前 | crest 后 | 中侧比 | hi8k | IOI-CV | 逐项 | 总分 |",
            "|---|---|---|---|---|---|---|---|"]
    for c in cands:
        q = c.get("qc")
        if not q:
            continue
        m = q["metrics"]
        marks = " ".join("%s:%s" % (x["name"], "P" if x["ok"] else "F") for x in q["checks"])
        head.append("| %d | %s | %.2f | %.1f | %.4f | %.3f | %s | %.2f |" % (
            c["seed"],
            ("%.2f" % c["crest_pre_post"]) if c.get("crest_pre_post") is not None else "-",
            m.get("crest_db", 0), m.get("ms_db", 0), m.get("hi8k", 0), m.get("ioi_cv") or 0,
            marks, q["score"]))
    head += ["", "门限：`%s`" % json.dumps(plan.get("qc", {}), ensure_ascii=False),
             "说明：crest 只做软限峰、不缩放；响度统一在交付时用 `ffmpeg loudnorm` 做，否则 crest 无意义。", ""]
    with open(os.path.join(ddir, "qc_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(head))
    if best:
        shutil.copy(best["wav"], os.path.join(ddir, "audio.wav"))
    print("[DELIVER] %s -> %s (best seed=%s)" % (slug, ddir, best["seed"] if best else None))
    return ddir


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--from-wav", default=None)
    ap.add_argument("--device", default="mps")
    ap.add_argument("--model-id", default=None,
                    help="版本标识，落进 ledger 与交付 manifest；默认取 plan 里的 model_id")
    ap.add_argument("--checkpoint-dir", default=os.path.expanduser(
        "~/pinokio/drive/drives/peers/d1794077065982/checkpoints"))
    args = ap.parse_args()

    h = _load_humanize()
    plans = [args.plan] if args.plan.endswith((".yaml", ".yml")) else sorted(glob.glob(os.path.join(args.plan, "*.yaml")))
    if not plans:
        raise SystemExit("没找到 plan：%s" % args.plan)
    os.makedirs(args.out, exist_ok=True)

    for plan_path in plans:
        plan = load_plan(plan_path)
        caption = compile_caption(plan)
        print("\n=== %s ===" % plan.get("id", os.path.basename(plan_path)))
        print("[caption] %s" % caption)

        if args.from_wav:
            cands = [{"seed": -1, "path": args.from_wav, "caption": caption}]
        elif args.reuse:
            cands = read_manifest(os.path.join(args.out, "raw"))
            if not cands:
                flacs = sorted(glob.glob(os.path.join(args.out, "raw", "*.flac")))
                cands = [{"seed": -1, "path": p, "caption": caption} for p in flacs]
            if not cands:
                raise SystemExit("--reuse 但 %s/raw 下没有音频" % args.out)
            print("[reuse] 复用 %d 个候选（不加载模型）" % len(cands))
        else:
            cands = gen_candidates(plan, caption, os.path.join(args.out, "raw"), args)
            if not cands:
                raise SystemExit("生成失败，无候选")

        post = plan.get("post", {}) or {}
        pdir = os.path.join(args.out, "post")
        os.makedirs(pdir, exist_ok=True)
        for c in cands:
            stem = os.path.splitext(os.path.basename(c["path"]))[0]
            wav = os.path.join(pdir, stem + "_post.wav")
            c["crest_pre_post"] = apply_post(h, c["path"], wav, post)
            c["wav"] = wav
            c["qc"] = qc(h, wav, plan.get("qc", {}) or {}, c["crest_pre_post"])
            mid = args.model_id or plan.get("model_id") or "unregistered"
            if ops is not None:
                try:
                    ops.log_run(mid, plan.get("id", "track"), c["seed"], c["qc"]["score"],
                                c["qc"]["passed"], c["qc"]["metrics"], c.get("gen_s"))
                except Exception as e:
                    print("[ops] 落库失败（不影响交付）：%s" % e)
            marks = " ".join("%s%d" % (x["name"][:5], x["ok"]) for x in c["qc"]["checks"])
            print("[QC] seed=%s score=%.2f  %s  %s" % (c["seed"], c["qc"]["score"], marks,
                                                       "PASS" if c["qc"]["passed"] else "REVIEW"))
        deliver(plan, cands, args.out, plan_path)

    print("\n完成：%s" % args.out)


if __name__ == "__main__":
    main()
