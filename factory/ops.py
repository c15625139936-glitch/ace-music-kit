#!/usr/bin/env python3
"""
ops.py — 模型/签名的「运营三件套」：版本目录、回归基线、runs 落库。

registry 目录默认 ~/model_registry/
  registry.db           sqlite：models / baselines / runs 三张表
  <model_id>/meta.json  版本快照（权重 sha、plan sha、依赖版本、时间）

命令：
  snapshot --name micro_v5 --weights ~/micro_out_v5/micro.pt --plan plans/citypop_30s.yaml
  baseline --model-id <id> --plan plans/x.yaml --out ~/factory_out/x
  check    --model-id <id> --plan plans/x.yaml --out ~/factory_out/x [--tol 0.05]
  report   [--model-id <id>]
  models
"""
import argparse
import glob
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import time

import numpy as np

REG = os.path.expanduser("~/model_registry")
DB = os.path.join(REG, "registry.db")
KIT = os.path.expanduser("~/mac_music_kit")


def _load_humanize():
    for c in (os.path.join(KIT, "05_humanize.py"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mac_music_kit", "05_humanize.py")):
        if os.path.exists(c):
            spec = importlib.util.spec_from_file_location("humanize", c)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            return m
    raise SystemExit("找不到 05_humanize.py")


def db():
    os.makedirs(REG, exist_ok=True)
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS models(
      model_id TEXT PRIMARY KEY, name TEXT, weights_path TEXT, weights_sha TEXT,
      plan_path TEXT, plan_sha TEXT, deps TEXT, note TEXT, created TEXT);
    CREATE TABLE IF NOT EXISTS baselines(
      model_id TEXT, plan_id TEXT, key TEXT, metrics TEXT, created TEXT,
      PRIMARY KEY(model_id, plan_id, key));
    CREATE TABLE IF NOT EXISTS runs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, model_id TEXT, plan_id TEXT, seed TEXT,
      qc_score REAL, passed INTEGER, metrics TEXT, gen_s REAL, created TEXT);
    """)
    return c


def sha(path, chunk=1 << 20):
    if not path or not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()[:16]


def deps_sig():
    out = {}
    for mod in ("numpy", "torch", "librosa", "soundfile"):
        try:
            out[mod] = getattr(__import__(mod), "__version__", "?")
        except Exception:
            out[mod] = None
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


def plan_id_of(plan_path):
    import yaml
    with open(plan_path, "r", encoding="utf-8") as f:
        return (yaml.safe_load(f) or {}).get("id") or os.path.basename(plan_path)


def cmd_snapshot(a):
    c = db()
    pid = plan_id_of(a.plan) if a.plan else None
    mid = a.name
    rec = {"model_id": mid, "name": a.name, "weights_path": os.path.abspath(a.weights) if a.weights else None,
           "weights_sha": sha(a.weights), "plan_path": os.path.abspath(a.plan) if a.plan else None,
           "plan_sha": sha(a.plan), "deps": json.loads(deps_sig()), "note": a.note,
           "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
    c.execute("INSERT OR REPLACE INTO models VALUES(?,?,?,?,?,?,?,?,?)",
              (mid, a.name, rec["weights_path"], rec["weights_sha"], rec["plan_path"],
               rec["plan_sha"], json.dumps(rec["deps"], ensure_ascii=False), a.note, rec["created"]))
    c.commit()
    d = os.path.join(REG, mid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)
    if a.plan:
        target = os.path.join(d, "plan_" + os.path.basename(a.plan))
        with open(a.plan, "r", encoding="utf-8") as src, open(target, "w", encoding="utf-8") as dst:
            dst.write(src.read())
    print("[snapshot] %s  权重sha=%s  plan=%s(%s)  -> %s" % (mid, rec["weights_sha"], pid,
                                                             rec["plan_sha"], d))


def collect_metrics(out_dir):
    h = _load_humanize()
    res = {}
    for w in sorted(glob.glob(os.path.join(out_dir, "post", "*_post.wav"))):
        key = os.path.basename(w)[:-len("_post.wav")]
        y, sr = h.load(w)
        d = h.metrics(y, sr)
        res[key] = {k: (round(float(d[k]), 4) if isinstance(d.get(k), (int, float)) else None)
                    for k in ("crest_db", "ms_db", "hi8k", "ioi_cv", "rms", "peak")}
    return res


def cmd_baseline(a):
    m = collect_metrics(a.out)
    if not m:
        raise SystemExit("没有找到 %s/post/*_post.wav" % a.out)
    c = db()
    pid = plan_id_of(a.plan) if a.plan else "unknown"
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    for k, v in m.items():
        c.execute("INSERT OR REPLACE INTO baselines VALUES(?,?,?,?,?)",
                  (a.model_id, pid, k, json.dumps(v, ensure_ascii=False), ts))
    c.commit()
    print("[baseline] %s / %s  记录 %d 条" % (a.model_id, pid, len(m)))
    for k, v in list(m.items())[:4]:
        print("  %s  crest=%.2f ms=%.1f hi8k=%.4f cv=%.3f" % (k, v["crest_db"] or 0, v["ms_db"] or 0,
                                                             v["hi8k"] or 0, v["ioi_cv"] or 0))


def cmd_check(a):
    cur = collect_metrics(a.out)
    if not cur:
        raise SystemExit("没有找到 %s/post/*_post.wav" % a.out)
    c = db()
    pid = plan_id_of(a.plan) if a.plan else "unknown"
    rows = c.execute("SELECT key, metrics FROM baselines WHERE model_id=? AND plan_id=?",
                     (a.model_id, pid)).fetchall()
    if not rows:
        raise SystemExit("没有基线。先跑 baseline。")
    base = {k: json.loads(v) for k, v in rows}
    bad = 0
    print("[check] %s / %s  容差 %.1f%%" % (a.model_id, pid, a.tol * 100))
    for key, m in cur.items():
        if key not in base:
            print("  %s  (无基线，跳过)" % key)
            continue
        b = base[key]
        line, flags = [], []
        for metric in ("crest_db", "ms_db", "hi8k", "ioi_cv"):
            bv, cv = b.get(metric), m.get(metric)
            if bv is None or cv is None:
                continue
            denom = abs(bv) if abs(bv) > 1e-6 else 1e-6
            rel = abs(cv - bv) / denom
            ok = rel <= a.tol
            line.append("%s %.4f->%.4f(%+.1f%%)" % (metric, bv, cv, (cv - bv) / denom * 100))
            if not ok:
                flags.append(metric)
        if flags:
            bad += 1
        print("  %s  %s  %s" % (key, "FAIL " + ",".join(flags) if flags else "OK",
                                "  ".join(line)))
    print("[check] %s" % ("通过" if bad == 0 else "%d 条漂移" % bad))
    return 1 if bad else 0


def log_run(model_id, plan_id, seed, qc_score, passed, metrics, gen_s=None):
    """factory 调用：把每次质检结果落库。"""
    c = db()
    c.execute("INSERT INTO runs(model_id, plan_id, seed, qc_score, passed, metrics, gen_s, created) VALUES(?,?,?,?,?,?,?,?)",
              (model_id, plan_id, str(seed), float(qc_score or 0), 1 if passed else 0,
               json.dumps(metrics, ensure_ascii=False), gen_s, time.strftime("%Y-%m-%dT%H:%M:%S")))
    c.commit()
    c.close()


def cmd_report(a):
    c = db()
    q = "SELECT model_id, plan_id, qc_score, passed, gen_s, created FROM runs"
    args = []
    if a.model_id:
        q += " WHERE model_id=?"
        args.append(a.model_id)
    q += " ORDER BY id DESC LIMIT 200"
    rows = c.execute(q, args).fetchall()
    if not rows:
        print("还没有 runs 记录。")
        return
    total = len(rows)
    passed = sum(r[3] for r in rows)
    avg = sum(r[2] for r in rows) / total
    gs = [r[4] for r in rows if r[4]]
    print("[report] 近 %d 次  过门率 %.1f%%  平均分 %.2f  平均生成 %.0fs"
          % (total, passed / total * 100, avg, (sum(gs) / len(gs)) if gs else 0))
    for r in rows[:8]:
        print("  %s  %-12s score=%.2f %s  %s" % (r[5], r[0], r[2], "PASS" if r[3] else "REVIEW", r[1]))


def cmd_diversity(a):
    """跨候选的听感相似度：均值接近 1 说明塌成一个模子。"""
    import librosa
    h = _load_humanize()
    files = sorted(glob.glob(os.path.join(a.out, "post", "*_post.wav")))
    if len(files) < 2:
        raise SystemExit("至少需要 2 个候选才能算多样性")
    vecs = []
    for w in files:
        y, sr = h.load(w)
        m = librosa.feature.mfcc(y=h.mono(y).astype(np.float32), sr=sr, n_mfcc=20)
        v = m.mean(axis=1)
        vecs.append(v / (np.linalg.norm(v) + 1e-9))
    sims, pairs = [], []
    for i in range(len(vecs)):
        for j in range(i + 1, len(vecs)):
            c = float(np.dot(vecs[i], vecs[j]))
            sims.append(c)
            pairs.append((os.path.basename(files[i])[:14], os.path.basename(files[j])[:14], c))
    sims = np.array(sims)
    print("[diversity] %d 个候选  %d 组配对" % (len(files), len(sims)))
    for a1, a2, c in sorted(pairs, key=lambda x: -x[2]):
        print("  %-16s vs %-16s  cos=%.3f" % (a1, a2, c))
    print("  均值 %.3f  最大 %.3f" % (sims.mean(), sims.max()))
    print("  判定：均值 > 0.97 或最大 > 0.99 -> 塌成一个模子，换 seed 或换 caption")
    return 0


def cmd_models(a):
    c = db()
    for r in c.execute("SELECT model_id, weights_sha, plan_sha, created, note FROM models ORDER BY created DESC"):
        print("  %-16s w=%s p=%s  %s  %s" % (r[0], r[1], r[2], r[3], (r[4] or "")[:40]))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot"); s.add_argument("--name", required=True)
    s.add_argument("--weights", default=None); s.add_argument("--plan", default=None)
    s.add_argument("--note", default="")
    s.set_defaults(fn=cmd_snapshot)
    for name, fn in (("baseline", cmd_baseline), ("check", cmd_check)):
        p = sub.add_parser(name); p.add_argument("--model-id", required=True)
        p.add_argument("--plan", default=None); p.add_argument("--out", required=True)
        if name == "check":
            p.add_argument("--tol", type=float, default=0.05)
        p.set_defaults(fn=fn)
    p = sub.add_parser("report"); p.add_argument("--model-id", default=None); p.set_defaults(fn=cmd_report)
    p = sub.add_parser("models"); p.set_defaults(fn=cmd_models)
    p = sub.add_parser("diversity"); p.add_argument("--out", required=True); p.set_defaults(fn=cmd_diversity)
    a = ap.parse_args()
    rc = a.fn(a)
    sys.exit(rc or 0)


if __name__ == "__main__":
    main()
