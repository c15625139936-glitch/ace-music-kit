#!/usr/bin/env python3
"""
01_batch_gen.py — 批量生成 + 自动记账（项目一的核心工具）
在 ACE-Step-1.5 仓库根目录下运行：
    python3 ../mac_music_kit/01_batch_gen.py --out ./runs/p1 --duration 30 --steps 8
    python3 ../mac_music_kit/01_batch_gen.py --out ./runs/p1 --no-lm --duration 60

为什么要有这个脚本：GUI 一次只能点一首，无法固定 seed、无法记录耗时。
研究的第一步是「可重复」——同一个 prompt 跑 3 个 seed，参数写进 manifest，
后面所有对比才有意义。
"""
import argparse
import inspect
import json
import os
import sys
import time
import traceback

KIT_DIR = os.path.dirname(os.path.abspath(__file__))


def load_prompts(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def init_handlers(args):
    """按官方 Python API 初始化；对不支持的 kwargs 做降级，避免版本差异直接崩。"""
    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler

    dit = AceStepHandler()
    sig = inspect.signature(dit.initialize_service)

    kwargs = {"project_root": args.project_root, "config_path": args.config, "device": args.device}
    for extra in ("offload_to_cpu", "offload_dit_to_cpu", "quantization"):
        if extra in sig.parameters:
            kwargs[extra] = getattr(args, extra)
    dit.initialize_service(**kwargs)
    print(f"[init] DiT ok: {args.config} on {args.device}")

    llm = None
    if not args.no_lm:
        llm = LLMHandler()
        sig2 = inspect.signature(llm.initialize)
        kwargs2 = {
            "checkpoint_dir": args.checkpoint_dir,
            "lm_model_path": args.lm_model,
            "backend": args.lm_backend,
            "device": args.device,
        }
        for extra in ("offload_to_cpu",):
            if extra in sig2.parameters:
                kwargs2[extra] = args.offload_to_cpu
        try:
            llm.initialize(**kwargs2)
            print(f"[init] LM ok: {args.lm_model} / {args.lm_backend}")
        except Exception as e:
            print(f"[init] LM 初始化失败，自动回退到 DiT-only：{e}")
            llm = None
    return dit, llm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project-root", default=os.getcwd(), help="ACE-Step-1.5 仓库根目录")
    p.add_argument("--checkpoint-dir", default=os.path.join(os.getcwd(), "checkpoints"))
    p.add_argument("--config", default="acestep-v15-turbo")
    p.add_argument("--lm-model", default="acestep-5Hz-lm-0.6B")
    p.add_argument("--lm-backend", default="mlx", help="mlx / pt / vllm")
    p.add_argument("--device", default="mps", help="mps / cpu / cuda")
    p.add_argument("--no-lm", action="store_true", help="关掉 LM，最快最省内存")
    p.add_argument("--offload-to-cpu", action="store_true", help="更省内存、更慢")
    p.add_argument("--offload-dit-to-cpu", action="store_true")
    p.add_argument("--quantization", default=None, help="int8_weight_only 可再省一截")
    p.add_argument("--prompts", default=os.path.join(KIT_DIR, "prompts.json"))
    p.add_argument("--out", default="./runs/p1")
    p.add_argument("--duration", type=float, default=30.0)
    p.add_argument("--steps", type=int, default=8)
    p.add_argument("--shift", type=float, default=3.0)
    p.add_argument("--seeds", type=int, default=1, help="每个 prompt 跑几个 seed")
    p.add_argument("--limit", type=int, default=0, help="只跑前 N 条 prompt，0=全部")
    args = p.parse_args()

    os.makedirs(args.out, exist_ok=True)
    prompts = load_prompts(args.prompts)
    if args.limit:
        prompts = prompts[: args.limit]

    from acestep.inference import GenerationParams, GenerationConfig, generate_music

    dit, llm = init_handlers(args)

    manifest_path = os.path.join(args.out, "manifest.jsonl")
    total_t0 = time.time()
    rows = []

    for item in prompts:
        for s in range(args.seeds):
            seed = item.get("seed", 1000) + s * 17
            params = GenerationParams(
                task_type="text2music",
                caption=item["caption"],
                lyrics=item.get("lyrics", "[Instrumental]"),
                instrumental=bool(item.get("instrumental", False)),
                duration=args.duration,
                inference_steps=args.steps,
                shift=args.shift,
                seed=seed,
                thinking=not args.no_lm,
                vocal_language=item.get("language", "unknown"),
            )
            cfg = GenerationConfig(batch_size=1, audio_format="flac", use_random_seed=False, seeds=[seed])

            t0 = time.time()
            tag = f"{item['id']}_s{seed}"
            try:
                res = generate_music(dit, llm, params, cfg, save_dir=args.out)
                elapsed = time.time() - t0
                if not res.success:
                    print(f"[FAIL] {tag}: {res.error}")
                    rows.append({"tag": tag, "ok": False, "error": str(res.error), "elapsed_s": round(elapsed, 2)})
                    continue
                audio = res.audios[0]
                costs = (res.extra_outputs or {}).get("time_costs", {})
                row = {
                    "tag": tag,
                    "ok": True,
                    "caption": item["caption"],
                    "seed": seed,
                    "duration_s": args.duration,
                    "steps": args.steps,
                    "shift": args.shift,
                    "model": args.config,
                    "lm": None if args.no_lm else args.lm_model,
                    "elapsed_s": round(elapsed, 2),
                    "rtf": round(args.duration / elapsed, 2) if elapsed > 0 else None,
                    "path": audio["path"],
                    "time_costs": {k: (round(v, 3) if isinstance(v, (int, float)) else v) for k, v in costs.items()},
                }
                print(f"[OK] {tag}  {elapsed:.1f}s  RTF={row['rtf']}  -> {os.path.basename(audio['path'])}")
                rows.append(row)
            except Exception as e:
                elapsed = time.time() - t0
                print(f"[ERR] {tag}: {e}")
                traceback.print_exc()
                rows.append({"tag": tag, "ok": False, "error": str(e), "elapsed_s": round(elapsed, 2)})

            with open(manifest_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")

    ok = [r for r in rows if r.get("ok")]
    if ok:
        avg = sum(r["elapsed_s"] for r in ok) / len(ok)
        print("-" * 55)
        print(f"完成 {len(ok)}/{len(rows)}  平均 {avg:.1f}s/首  总耗时 {time.time() - total_t0:.0f}s")
        print(f"RTF 中位数约 {sorted(r['rtf'] for r in ok)[len(ok)//2]}")
    print(f"记录已写入 {manifest_path}")


if __name__ == "__main__":
    main()
