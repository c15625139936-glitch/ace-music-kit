#!/usr/bin/env python3
"""家目录清点：按"阶段"给结论，只归档不动刀。

用法：
  python3 home_inventory.py                 # 只打印汇总（默认）
  python3 home_inventory.py --archive       # 把「退役/备份/垃圾」移进 ~/_archive_<时间>/
"""
import argparse
import datetime as dt
import fnmatch
import os
import shutil
import time

HOME = os.path.expanduser("~")

# 系统与用户目录，永不动
PROTECT = {"Documents", "Downloads", "Desktop", "Pictures", "Movies", "Music",
           "Library", "Applications", "Public", "Doubao", "Library", ".Trash", ".ssh"}

RULES = [
    # (模式, 阶段, 动作, 理由)
    ("ACE-Step*",      "① 仓库/引擎",   "留",     "代码与权重所在，动不得"),
    ("music_factory*", "② 生产管线",   "留",     "factory/ops/run_sv 在这"),
    ("mac_music_kit*", "② 生产管线",   "留",     "环境检查与后处理脚本"),
    ("model_registry*","② 生产管线",   "留",     "版本目录与回归基线库"),
    ("factory_out*",   "② 生产管线",   "留",     "交付产物；只清 30 天前的子目录"),
    ("logs_site*",     "③ 日志归口",   "留",     "新日志固定落这里"),
    ("acestep_data*",  "① 仓库/引擎",   "留",     "模型缓存/数据，删了要重下"),
    ("micro_data*",    "④ 已结项实验", "归档",   "3B 语料 9 首，实验已出结论"),
    ("micro_out*",     "④ 已结项实验", "归档",   "3B 各轮产物，结论已进论文"),
    ("runs",           "④ 已结项实验", "归档",   "3A/3B 探针记录，已汇总进 csv"),
    ("ab3_*",          "④ 已结项实验", "归档",   "单次探针输出"),
    ("*_bak",          "⑤ 备份副本",   "归档",   "备份，主体确认无误后可退役"),
    ("*_dup*",         "⑤ 备份副本",   "归档",   "重复副本"),
    ("*_old",          "⑤ 备份副本",   "归档",   "旧版本"),
    ("*副本*",         "⑤ 备份副本",   "归档",   "Finder 复制出来的副本"),
    ("*.log",          "③ 日志散落",   "归位",   "散落在顶层，应收进 logs_site"),
    ("*dump*.txt",     "③ 日志散落",   "归位",   "源码转储/日志，收进 logs_site"),
    ("*Log.txt",       "③ 日志散落",   "归位",   "清理工具日志，收进 logs_site"),
    ("*.profraw",      "⑥ 系统遗留",   "归档",   "崩溃采样残留，0 字节无意义"),
    ("core.*",         "⑥ 系统遗留",   "归档",   "崩溃转储"),
    (".DS_Store",      "⑥ 系统遗留",   "忽略",   "Finder 元数据"),
]


def classify(name):
    for pat, stage, action, why in RULES:
        if fnmatch.fnmatch(name, pat):
            return stage, action, why
    return "未分类", "人工确认", "不在已知清单内"


def du(path, cap=400000):
    """目录体积与文件数；超过 cap 个文件就估算。"""
    total, files = 0, 0
    for root, dirs, fs in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in fs:
            fp = os.path.join(root, f)
            try:
                total += os.lstat(fp).st_size
                files += 1
            except OSError:
                pass
            if files > cap:
                return total, files, True
    return total, files, False


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return "%.1f %s" % (n, u)
        n /= 1024.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", action="store_true")
    ap.add_argument("--home", default=HOME)
    a = ap.parse_args()
    h = os.path.expanduser(a.home)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")

    rows, stage_bytes, to_archive, to_home_logs = [], {}, [], []
    for name in sorted(os.listdir(h)):
        if name in PROTECT or name.startswith("."):
            continue
        p = os.path.join(h, name)
        if not (os.path.isdir(p) or os.path.isfile(p)):
            continue
        stage, action, why = classify(name)
        if os.path.isdir(p):
            size, files, big = du(p)
        else:
            try:
                size, files = os.lstat(p).st_size, 1
            except OSError:
                size, files = 0, 0
        mt = time.strftime("%m-%d %H:%M", time.localtime(os.stat(p).st_mtime))
        rows.append((name, "目录" if os.path.isdir(p) else "文件", size, files, mt, stage, action, why, p))
        stage_bytes[stage] = stage_bytes.get(stage, 0) + size
        if action == "归档":
            to_archive.append(p)
        elif action == "归位":
            to_home_logs.append(p)

    print("%-26s %-4s %10s %7s %-11s %-13s %s" % ("名称", "类型", "体积", "文件数", "最近改动", "阶段", "动作"))
    print("-" * 118)
    for name, kind, size, files, mt, stage, action, why, p in rows:
        print("%-26s %-4s %10s %7d %-11s %-13s %s" % (name[:26], kind, human(size), files, mt, stage, action))

    print("\n按阶段汇总：")
    for s in sorted(stage_bytes, key=lambda k: -stage_bytes[k]):
        print("  %-16s %s" % (s, human(stage_bytes[s])))

    total = sum(r[2] for r in rows)
    arch = sum(r[2] for r in rows if r[6] == "归档")
    print("\n家目录顶层合计 %s；其中可归档 %s（%.0f%%）"
          % (human(total), human(arch), (arch / total * 100) if total else 0))

    print("\n未分类项（需你人工确认，脚本不碰）：")
    mine = [r for r in rows if r[5] == "未分类"]
    for name, kind, size, files, mt, stage, action, why, p in mine:
        print("  %-26s %10s %s" % (name[:26], human(size), mt))
    if not mine:
        print("  （无）")

    if a.archive and to_home_logs:
        ld = os.path.join(h, "logs_site")
        os.makedirs(ld, exist_ok=True)
        for p in to_home_logs:
            try:
                shutil.move(p, os.path.join(ld, os.path.basename(p)))
            except OSError as e:
                print("  跳过 %s（%s）" % (os.path.basename(p), e.strerror))
        print("已归位到 logs_site：%d 个日志" % len(to_home_logs))
    if a.archive and to_archive:
        box = os.path.join(h, "_archive_%s" % stamp)
        os.makedirs(box, exist_ok=True)
        moved = 0
        for p in to_archive:
            try:
                shutil.move(p, os.path.join(box, os.path.basename(p)))
                moved += 1
            except OSError as e:
                print("  跳过 %s（%s）" % (os.path.basename(p), e.strerror))
        print("\n已移入 %s：%d 项，释放 %s" % (box, moved, human(arch)))
        print("确认无误后：rm -rf %s" % box)
    elif to_archive or to_home_logs:
        print("\n共 %d 项可归档（%s）。确认清单后执行："
              % (len(to_archive), human(arch)))
        print("  python3 ~/music_factory/home_inventory.py --archive")


if __name__ == "__main__":
    main()
