#!/usr/bin/env python3
"""
00_check_env.py — 30 秒体检：这台 Mac 到底能跑什么
用法：python3 00_check_env.py
不依赖 torch，缺依赖也能跑完并给出安装建议。
"""
import json
import os
import platform
import shutil
import subprocess
import sys


def run(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15).stdout.strip()
    except Exception:
        return ""


def main():
    print("=" * 62)
    print("ACE-Step / 文生音乐 本机体检")
    print("=" * 62)

    print(f"系统      : {platform.system()} {platform.release()}  ({platform.machine()})")
    print(f"Python    : {sys.version.split()[0]}  ({sys.executable})")
    if sys.version_info[:2] not in [(3, 11), (3, 12)]:
        print("  ⚠️ ACE-Step 1.5 要求 Python 3.11~3.12，当前版本可能装不上依赖")

    chip = run("sysctl -n machdep.cpu.brand_string")
    mem_bytes = 0
    try:
        mem_bytes = int(run("sysctl -n hw.memsize"))
    except Exception:
        pass
    print(f"芯片      : {chip or '未知'}")
    print(f"内存      : {mem_bytes / 1024**3:.1f} GB" if mem_bytes else "内存      : 未知")

    # GPU wired memory limit（16GB 机器上这是决定能不能跑的关键）
    limit = run("sysctl -n iogpu.wired_limit_mb")
    if limit:
        print(f"GPU 可锁定内存上限 : {limit} MB")
        print("  提示：16GB 机器默认约 10~11GB。若反复 OOM，可临时提高：")
        print("        sudo sysctl iogpu.wired_limit_mb=12288   # 重启后失效")

    disk = shutil.disk_usage(os.path.expanduser("~"))
    print(f"用户目录剩余空间 : {disk.free / 1024**3:.1f} GB（模型约需 10GB + 你的数据）")

    print("-" * 62)
    try:
        import torch
        print(f"PyTorch   : {torch.__version__}")
        print(f"MPS 可用  : {torch.backends.mps.is_available()}")
        if torch.backends.mps.is_available():
            print(f"MPS 已构建: {torch.backends.mps.is_built()}")
    except ImportError:
        print("PyTorch   : 未安装（ACE-Step 会用 uv sync 自己装，不用手动管）")

    for pkg in ("librosa", "soundfile", "numpy", "torchaudio"):
        try:
            mod = __import__(pkg)
            print(f"{pkg:<10}: {getattr(mod, '__version__', 'ok')}")
        except ImportError:
            print(f"{pkg:<10}: 未安装")

    print("-" * 62)
    print("结论建议：")
    if mem_bytes and mem_bytes < 18 * 1024**3:
        print("  16GB 档 → DiT 用 acestep-v15-turbo(2B)，LM 用 0.6B 或不启用；")
        print("            单曲时长控制在 120 秒内，batch=1，跑之前先退掉浏览器等大内存 App。")
        print("            不要尝试 ACE-Step v1.0(3.5B) 或 XL(4B) 的本地全量推理。")
    else:
        print("  ≥18GB → 可开 1.7B LM，时长可到 240 秒。")
    print("  训练：LoRA 最低 16GB（长曲会 OOM），优先用 LoKr；数据 8~15 首、每首 ≤90 秒。")
    print("=" * 62)

    # 机器可读输出，方便后面脚本复用
    info = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "chip": chip,
        "mem_gb": round(mem_bytes / 1024**3, 1) if mem_bytes else None,
        "gpu_wired_limit_mb": limit or None,
        "disk_free_gb": round(disk.free / 1024**3, 1),
    }
    with open("env_report.json", "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    print("已写入 env_report.json")


if __name__ == "__main__":
    main()
