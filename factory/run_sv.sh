#!/usr/bin/env bash
set -eo pipefail

PY=${PY:-$HOME/ACE-Step-1.5/.venv/bin/python}
MF_DIR=${MF_DIR:-$HOME/music_factory}
FACTORY=${FACTORY:-$MF_DIR/factory.py}
PLAN_DIR=${PLAN_DIR:-$MF_DIR/plans}
KIT=${KIT:-$HOME/mac_music_kit}
REPO=${REPO:-$HOME/ACE-Step-1.5}

STYLE=""
PLAN=""
OUT=""
DUR=30
USE="oral"
CANDS=""
MODEL_ID=""
REUSE=0
FROM_WAV=""
PROMPT=""
SEED=""
FRESH=0

usage() {
  echo "run_sv.sh — 短视频 BGM：定档 → 生成 → 筛片 → 响度 → 裁切 → 打包"
  echo ""
  echo "  --style lofi|electronic|cinematic|citypop   选风格"
  echo "  --plan  <path>                              直接指定 plan"
  echo "  --out   <dir>                               输出目录"
  echo "  --dur   15|30|60                            成片时长（60 用循环拼接）"
  echo "  --use   oral|cut|opening                    用途，决定挑片规则"
  echo "  --candidates N                              本次生成几个候选"
  echo "  --reuse                                     复用已有候选，不重新生成"
  echo "  --from-wav <wav>                            跳过生成，直接走流程"
  echo "  --prompt <text>                             直接用这句当提示词（覆盖 plan 的 caption）"
  echo "  --seed <int>                                固定起始 seed（复现上一批用）"
  echo "  --fresh                                     随机换一批 seed（默认行为其实也是换）"
  echo "  --model-id <id>                             版本标识"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --style) STYLE="$2"; shift 2 ;;
    --plan) PLAN="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --dur) DUR="$2"; shift 2 ;;
    --use) USE="$2"; shift 2 ;;
    --candidates) CANDS="$2"; shift 2 ;;
    --model-id) MODEL_ID="$2"; shift 2 ;;
    --reuse) REUSE=1; shift ;;
    --from-wav) FROM_WAV="$2"; shift 2 ;;
    --prompt) PROMPT="$2"; shift 2 ;;
    --seed) SEED="$2"; shift 2 ;;
    --fresh) FRESH=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数：$1"; usage; exit 1 ;;
  esac
done

case "$DUR" in 15|30|60) ;; *) echo "--dur 只支持 15 / 30 / 60"; exit 1 ;; esac
case "$USE" in oral|cut|opening) ;; *) echo "--use 只支持 oral / cut / opening"; exit 1 ;; esac

if [ -n "$PLAN" ]; then
  if [ ! -f "$PLAN" ]; then echo "plan 不存在：$PLAN"; exit 1; fi
else
  if [ -z "$STYLE" ]; then echo "必须给 --style 或 --plan"; usage; exit 1; fi
  PLAN="$PLAN_DIR/${STYLE}_30s.yaml"
  if [ ! -f "$PLAN" ]; then
    echo "没有这个风格的 plan：$PLAN"
    echo "现有 plan："
    ls -1 "$PLAN_DIR" 2>/dev/null || echo "  （目录不存在：$PLAN_DIR）"
    exit 1
  fi
fi

if [ -z "$OUT" ]; then OUT="$HOME/factory_out/sv_$(date +%H%M%S)"; fi
mkdir -p "$OUT"

echo "=========================================="
echo " bash: $BASH_VERSION"
echo " plan: $PLAN"
echo " 时长: ${DUR}s   用途: $USE   输出: $OUT"
echo "=========================================="

# ---------- 1. 定档（不改原 plan，生成临时副本） ----------
cat > "$OUT/_mk_plan.py" <<'PYEOF'
import sys, yaml, random, time
src, dst, cands, prompt, seed, fresh = sys.argv[1:7]
d = yaml.safe_load(open(src, encoding="utf-8")) or {}
if cands:
    d["candidates"] = int(cands)
if prompt:
    d["caption_text"] = prompt
if seed:
    d["base_seed"] = int(seed)
elif fresh == "1":
    d["base_seed"] = random.randint(1, 10 ** 6)
yaml.safe_dump(d, open(dst, "w", encoding="utf-8"), allow_unicode=True, sort_keys=False)
print(d.get("id", "track"))
print(d.get("candidates", 4))
PYEOF

RUN_PLAN="$OUT/plan_run.yaml"
INFO=$("$PY" "$OUT/_mk_plan.py" "$PLAN" "$RUN_PLAN" "$CANDS" "$PROMPT" "$SEED" "$FRESH")
SLUG=$(echo "$INFO" | head -1)
NCAND=$(echo "$INFO" | tail -1)
if [ -z "$MODEL_ID" ]; then MODEL_ID="${SLUG}_v$(date +%Y%m%d)"; fi
SEED_USED=$("$PY" -c "import sys,yaml;print(yaml.safe_load(open(sys.argv[1],encoding='utf-8'))['base_seed'])" "$RUN_PLAN")
echo "[1/6] 定档：$SLUG  candidates=$NCAND  base_seed=$SEED_USED  -> $RUN_PLAN"
if [ -n "$PROMPT" ]; then echo "     提示词（自由文本）：$PROMPT"; fi

# ---------- 2. 生成 ----------
EXTRA=""
if [ "$REUSE" = "1" ]; then EXTRA="$EXTRA --reuse"; fi
if [ -n "$FROM_WAV" ]; then EXTRA="$EXTRA --from-wav $FROM_WAV"; fi
echo "[2/6] 生成/复用……（新生成约 4 分钟/条，别中断）"
if [ -d "$REPO" ]; then cd "$REPO"; fi
"$PY" "$FACTORY" --plan "$RUN_PLAN" --out "$OUT" --model-id "$MODEL_ID" $EXTRA

# ---------- 3. 筛片 ----------
cat > "$OUT/_pick.py" <<'PYEOF'
import sys, os, glob, importlib.util
out_dir, use, kit = sys.argv[1], sys.argv[2], sys.argv[3]
spec = importlib.util.spec_from_file_location("humanize", os.path.join(kit, "05_humanize.py"))
h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
rows = []
for w in sorted(glob.glob(os.path.join(out_dir, "post", "*_post.wav"))):
    y, sr = h.load(w)
    d = h.metrics(y, sr)
    rows.append({"path": w, "density": float(d.get("onset_per_sec") or 0.0),
                 "hi8k": float(d.get("hi8k") or 0.0), "crest": float(d.get("crest_db") or 0.0)})
if not rows:
    sys.exit("没有找到 post/*_post.wav")
alive = [r for r in rows if r["hi8k"] > 0.0015] or rows
if use == "cut":
    pick = max(alive, key=lambda r: r["density"])
elif use == "opening":
    pick = min(alive, key=lambda r: r["density"])
else:
    pick = min(alive, key=lambda r: r["density"])
for r in rows:
    mark = "*" if r["path"] == pick["path"] else " "
    sys.stderr.write("   %s %-16s density=%.2f/s hi8k=%.4f crest=%.2f\n" % (
        mark, os.path.basename(r["path"]), r["density"], r["hi8k"], r["crest"]))
print(pick["path"])
PYEOF
CHOSEN=$("$PY" "$OUT/_pick.py" "$OUT" "$USE" "$KIT")
echo "[3/6] 按用途 $USE 选出：$(basename "$CHOSEN")"

# ---------- 4. 响度统一 ----------
PKG="$OUT/pkg"
mkdir -p "$PKG"
cp "$CHOSEN" "$PKG/master.wav"
ffmpeg -v error -y -i "$PKG/master.wav" -af loudnorm=I=-14:TP=-1.5:LRA=11 \
  -ar 48000 -ac 2 -c:a pcm_s16le "$PKG/norm.wav"
echo "[4/6] 响度：loudnorm I=-14 TP=-1.5 -> norm.wav"

# ---------- 5. 裁切 / 循环 ----------
BASE="$PKG/bgm_${DUR}s"
if [ "$DUR" = "15" ]; then
  ffmpeg -v error -y -i "$PKG/norm.wav" -t 15 -c:a pcm_s16le "$BASE.wav"
elif [ "$DUR" = "30" ]; then
  cp "$PKG/norm.wav" "$BASE.wav"
else
  ffmpeg -v error -y -i "$PKG/norm.wav" -i "$PKG/norm.wav" \
    -filter_complex "[0:a][1:a]acrossfade=d=0.5" -c:a pcm_s16le "$BASE.wav"
fi
ffmpeg -v error -y -i "$BASE.wav" -c:a libmp3lame -b:a 320k "${BASE}.mp3"
DUR_REAL=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$BASE.wav")
echo "[5/6] 成片：$(basename "$BASE").wav、.mp3  实际时长 ${DUR_REAL}s"

# ---------- 6. 打包 ----------
cp "$OUT/deliver/$SLUG/qc_report.md" "$PKG/" 2>/dev/null || true
cp "$OUT/deliver/$SLUG/manifest.json" "$PKG/" 2>/dev/null || true
cat > "$PKG/交付说明.txt" <<TXT
短视频 BGM 交付包
风格：$SLUG
时长：${DUR} 秒（实际 ${DUR_REAL} 秒）
用途：$USE
版本：$MODEL_ID
base_seed：$SEED_USED
响度：-14 LUFS / TP -1.5 dB / 48 kHz 立体声

包含文件
  bgm_${DUR}s.wav   剪辑用母版（不要再压一次 mp3）
  bgm_${DUR}s.mp3   发布用
  qc_report.md      质检报告（crest / 中侧比 / hi8k / IOI-CV）
  manifest.json     生成参数、seed、授权与 AI 标识

使用与合规
  1. 本音频由生成式模型产出，发布时请按平台要求勾选"AI 生成内容"声明。
  2. 授权范围见 manifest.json 的 license 字段；未填授权主体的先补再交付。
  3. 不承诺与特定艺人或作品相似。
TXT
ZIP="$OUT/bgm_${SLUG}_${DUR}s.zip"
( cd "$PKG" && zip -qr "$ZIP" . )
echo "[6/6] 打包：$ZIP"
echo ""
echo "完成。交付目录：$PKG"
ls -lh "$PKG"
