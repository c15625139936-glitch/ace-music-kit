#!/usr/bin/env python3
"""日志盘查：分类 / 抽取关键行 / 生成 digest / 可选归档到 _trash（绝不 rm）。

用法：
  python tidy_logs.py --dir ~/ACE-Step-1.5/logs          # 只看清单（dry-run）
  python tidy_logs.py --dir ~/ACE-Step-1.5/logs --apply  # 把"可删"的移进 _trash_<date>/
"""
import argparse
import datetime as dt
import os
import re
import shutil
import tarfile

MUSIC = re.compile(rb"ACE-Step|acestep|generate_music|gradio_outputs|MLX-")
OOM = re.compile(rb"MPS backend out of memory|RuntimeError|OutOfMemory")
CODE = re.compile(rb"^===== *[A-Za-z0-9_./]+\.(py|sh|yaml) *=====", re.M)
SCAN = re.compile(rb"adapter-ip|nocapture|resume-index|ports *= *1-65535")
CLEANER = re.compile(rb"getDeleteRateString|\"fullPath\": ?\"/System/Volumes|overWriteVol")
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".mp4", ".mov",
            ".wav", ".mp3", ".flac", ".m4a", ".dmg", ".pkg", ".app", ".pdf",
            ".db", ".sqlite", ".pt", ".safetensors", ".bin", ".ckpt"}
KEY = re.compile(
    r"MPS backend out of memory|Saved audio to |generate_music\] Done|tier=tier4|"
    r"Offloaded .* to CPU|MLX-DiT\] Native|GPU Configuration Detected|"
    r"Traceback \(most recent call last\)|RuntimeError"
)


def sniff(path):
    with open(path, "rb") as f:
        head = f.read(8192)
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 8192))
        tail = f.read()
    with open(path, "rb") as f:
        body = f.read() if size < 4 * 1024 * 1024 else head + tail
    return {
        "size": size,
        "music": bool(MUSIC.search(body)),
        "oom": bool(OOM.search(body)),
        "code": bool(CODE.search(body)),
        "scan": bool(SCAN.search(body)),
        "cleaner": bool(CLEANER.search(body)),
    }


LOGNAME = re.compile(r"(.+\.log(\.\d+)?$)|((log|dump|trace|debug|error|out).*\.txt$)|"
                     r"^(acestep|clean_?log|run_?\d|err)", re.I)
MUSICPKG = re.compile(r"music_factory|文生音乐|mac_music|music_kit|bgm_", re.I)


def is_log_name(name):
    return bool(LOGNAME.match(name))


def verdict(name, s):
    """-> (decision, reason, merge_with, participates)
    原则：非日志类文件永不给"可删"，避免把业务数据误判。"""
    if s["scan"]:
        return "可删", "网络扫描工具的续跑断点，与本项目无关", "", True
    if s["cleaner"]:
        return "可删", "第三方清理工具的删除记录，与音乐无关", "", True
    if s["code"]:
        return "可删", "仓库源码转储，可从仓库随时重现", "", True
    if is_log_name(name):
        if s["music"] and s["oom"]:
            return "合并", "音乐日志，含 OOM 证据 + 栈帧噪声", "case_oom", True
        if s["music"]:
            return "保留", "音乐日志，含时间线/产物路径", "", True
        return "待定", "是日志，但未检出音乐特征", "", True
    if MUSICPKG.search(name):
        return "过期", "本项目旧打包，脚本已迭代", "", True
    return "非日志", "不属于日志类，不参与清理（业务数据/工具/安装包请自行保管）", "", False


def keylines(path, limit=40):
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for i, ln in enumerate(f, 1):
                ln = ln.rstrip()
                if len(ln) > 260:
                    ln = ln[:240] + " …"
                if KEY.search(ln):
                    out.append((i, ln))
                    if len(out) >= limit:
                        break
    except OSError:
        pass
    return out


def suggest(path):
    """目录不存在时，就近搜候选日志并给出可复制的命令。"""
    import time
    base = path
    while base and not os.path.isdir(base) and base != os.path.dirname(base):
        base = os.path.dirname(base)
    if not base or not os.path.isdir(base):
        base = os.path.expanduser("~")
    print("不是目录：%s" % path)
    print("就近在 %s 下找日志（深度 3）...\n" % base)
    hits, now = [], time.time()
    for root, dirs, files in os.walk(base):
        if root.count(os.sep) - base.count(os.sep) > 2:
            dirs[:] = []
            continue
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in
                   ("node_modules", ".venv", "venv", "__pycache__", "site-packages")]
        for f in files:
            if not f.lower().endswith((".log", ".log.1", ".txt", ".out")):
                continue
            fp = os.path.join(root, f)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            if st.st_size < 512:
                continue
            hits.append((st.st_mtime, st.st_size, fp))
    if not hits:
        print("没找到 .log/.txt。可能日志只输出到终端，没落盘——")
        print("重跑时加 tee 收集：bash run.sh 2>&1 | tee ~/acestep_$(date +%m%d).log")
        return
    hits.sort(reverse=True)
    print("%-58s %8s  %s" % ("路径", "体积", "最后修改"))
    for mt, sz, fp in hits[:15]:
        print("%-58s %8s  %s" % (fp.replace(os.path.expanduser("~"), "~")[:58],
                                 human(sz),
                                 time.strftime("%Y-%m-%d %H:%M", time.localtime(mt))))
    print("\n多数日志集中在：%s" % os.path.dirname(hits[0][2]))
    print("直接跑：\npython3 ~/music_factory/tidy_logs.py --dir %s"
          % os.path.dirname(hits[0][2]).replace(os.path.expanduser("~"), "~"))


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return "%.1f %s" % (n, u)
        n /= 1024.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    d = os.path.expanduser(a.dir)
    if not os.path.isdir(d):
        suggest(d)
        return
    out = a.out or os.path.join(os.path.expanduser("~/factory_out"), "logs_digest")
    os.makedirs(out, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")

    rows, keep, merge, trash, skipped = [], [], [], [], 0
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if not os.path.isfile(p) or name.startswith("_"):
            continue
        if os.path.splitext(name)[1].lower() in SKIP_EXT:
            skipped += 1
            continue
        s = sniff(p)
        dec, why, tag, part = verdict(name, s)
        try:
            lines = sum(1 for _ in open(p, "rb"))
        except OSError:
            lines = 0
        rows.append((name, s, dec, why, lines, part))
        if dec == "保留":
            keep.append(p)
        elif dec == "合并":
            merge.append((p, tag))
        elif dec in ("可删", "过期") and part:
            trash.append(p)

    print("%-34s %9s %7s  %-4s %s" % ("文件", "体积", "行数", "判定", "理由"))
    print("-" * 110)
    for name, s, dec, why, lines, part in rows:
        print("%-34s %9s %7d  %-4s %s" % (name[:34], human(s["size"]), lines, dec, why))

    kept = len(keep) + len(merge)
    freed = sum(r[1]["size"] for r in rows if r[2] in ("可删", "过期") and r[5])
    if skipped:
        print("\n（已跳过 %d 个图片/音视频/模型类文件，它们不属于日志）" % skipped)
    print("\n合计：保留/合并 %d 个，可清 %d 个，可释放 %s" % (kept, len(trash), human(freed)))

    md = [ "# 日志盘查 · %s" % stamp, "", "目录：`%s`" % d, "",
           "| 文件 | 体积 | 行数 | 判定 | 理由 |", "|---|---|---|---|---|" ]
    for name, s, dec, why, lines, part in rows:
        md.append("| %s | %s | %d | %s | %s |" % (name, human(s["size"]), lines, dec, why))
    md += ["", "合计释放：%s" % human(freed), ""]

    if merge:
        md += ["## 从「合并」类抽取的关键行", ""]
        for p, tag in merge:
            md += ["### %s" % os.path.basename(p), "", "```"]
            for i, ln in keylines(p):
                md.append("L%-5d %s" % (i, ln))
            md += ["```", ""]

    dg = os.path.join(out, "digest_%s.md" % stamp)
    open(dg, "w", encoding="utf-8").write("\n".join(md))
    print("digest ->", dg)

    if keep or merge:
        tg = os.path.join(out, "keep_%s.tar.gz" % stamp)
        with tarfile.open(tg, "w:gz") as t:
            for p in keep:
                t.add(p, arcname=os.path.basename(p))
        print("归档 ->", tg)

    risky = os.path.basename(d.rstrip("/")).lower() in (
        "downloads", "desktop", "documents", "pictures", "movies", "music")
    if a.apply and risky and not a.force:
        print("\n拒绝执行：%s 是个人目录，不是日志目录。" % d)
        print("本工具只判断日志类文件；业务数据、安装包、项目文件一律不该由它清。")
        print("确认无误确要在此执行，加 --force，且只会移动上面标「可删/过期」的那几个。")
        return
    if a.apply and trash:
        box = os.path.join(d, "_trash_%s" % stamp)
        os.makedirs(box, exist_ok=True)
        for p in trash:
            shutil.move(p, os.path.join(box, os.path.basename(p)))
        print("已移入 %s（未删除，确认无误后自行 rm -rf）" % box)
    elif trash:
        print("\n以上「可删」未动。确认清单无误后加 --apply 再跑一次（移进 _trash 而不是删除）。")


if __name__ == "__main__":
    main()
