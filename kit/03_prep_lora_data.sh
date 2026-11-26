#!/usr/bin/env bash
# 03_prep_lora_data.sh — 把一堆音频整理成 ACE-Step 1.5 LoRA 训练集
#
# 用法：
#   chmod +x 03_prep_lora_data.sh
#   ./03_prep_lora_data.sh --in ~/Music/my_style --out ~/acestep_data/my_style_lora --max-sec 90
#
# 它会产出（每个音频一组、同名）：
#   xxx.mp3            统一转 44.1kHz 立体声（可选裁到 90 秒内，16GB 机器必须裁）
#   xxx.lyrics.txt     歌词（如果你放了 .txt / .lrc 会自动转换；纯器乐留空文件也会生成）
#   xxx.caption.txt    风格描述（来自 captions.csv，没有就留空，之后用 Gradio 的 Auto Label 补）
#   xxx.json           元数据（duration / bpm / keyscale / timesignature / language）
#   manifest.csv       总表，训练前扫一眼就知道哪条缺东西
#
# captions.csv 格式（可选，表头固定）：
#   file,caption,bpm,keyscale,timesignature,language
#   01.mp3,"citypop, warm female vocal, 80s chorus",92,C Major,4,zh

set -euo pipefail

IN_DIR=""
OUT_DIR=""
MAX_SEC=90
LANG_CODE="zh"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --in) IN_DIR="$2"; shift 2;;
    --out) OUT_DIR="$2"; shift 2;;
    --max-sec) MAX_SEC="$2"; shift 2;;
    --lang) LANG_CODE="$2"; shift 2;;
    *) echo "未知参数: $1"; exit 1;;
  esac
done

[[ -z "$IN_DIR" || -z "$OUT_DIR" ]] && { echo "用法: $0 --in <音频目录> --out <输出目录> [--max-sec 90] [--lang zh]"; exit 1; }
command -v ffmpeg >/dev/null || { echo "需要 ffmpeg： brew install ffmpeg"; exit 1; }
mkdir -p "$OUT_DIR"

CAPTION_CSV="$IN_DIR/captions.csv"
echo "file,duration_s,bpm,keyscale,timesignature,language,caption" > "$OUT_DIR/manifest.csv"

shopt -s nullglob
for f in "$IN_DIR"/*.{mp3,wav,flac,m4a,aac,ogg,opus}; do
  [[ -e "$f" ]] || continue
  base="$(basename "$f")"
  name="${base%.*}"
  # 文件名做成安全 slug：保留中文、去掉空格与特殊符号
  slug="$(echo "$name" | tr ' ' '_' | tr -cd '[:alnum:]_一-龥-')"
  out="$OUT_DIR/$slug.mp3"

  # 1) 转码 + 限长（超过 max-sec 的裁掉，避免 16GB 训练 OOM）
  ffmpeg -hide_banner -loglevel error -y -i "$f" -t "$MAX_SEC" -ar 44100 -ac 2 -b:a 192k "$out"

  # 2) 歌词：同名 .txt / .lrc；lrc 去掉时间轴
  lyric_src=""
  for cand in "$IN_DIR/$name.txt" "$IN_DIR/$name.lyrics.txt" "$IN_DIR/$name.lrc"; do
    [[ -f "$cand" ]] && lyric_src="$cand" && break
  done
  if [[ -n "$lyric_src" ]]; then
    if [[ "$lyric_src" == *.lrc ]]; then
      sed -E 's/\[[0-9:.]+\]/ /g' "$lyric_src" | sed '/^\s*$/d' > "$OUT_DIR/$slug.lyrics.txt"
    else
      cp "$lyric_src" "$OUT_DIR/$slug.lyrics.txt"
    fi
  else
    : > "$OUT_DIR/$slug.lyrics.txt"
  fi

  # 3) caption / 元数据：从 captions.csv 查（没有就留空给 Gradio 自动标注）
  cap=""; bpm=""; key=""; tsig="4"; lang="$LANG_CODE"
  if [[ -f "$CAPTION_CSV" ]]; then
    row="$(python3 - "$CAPTION_CSV" "$base" <<'PY'
import csv, sys
path, target = sys.argv[1], sys.argv[2]
with open(path, encoding='utf-8-sig') as f:
    for r in csv.DictReader(f):
        if r.get('file','').strip() == target:
            print('|'.join([r.get('caption',''), r.get('bpm',''), r.get('keyscale',''),
                            r.get('timesignature',''), r.get('language','')]))
            break
PY
)"
    if [[ -n "$row" ]]; then
      IFS='|' read -r cap bpm key tsig lang <<< "$row"
      [[ -z "$lang" ]] && lang="$LANG_CODE"
    fi
  fi

  dur="$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$out")"

  # caption 优先级：captions.csv > 已有的同名 .caption.txt > 留空（交给 Auto Label）
  if [[ -z "$cap" && -f "$IN_DIR/$name.caption.txt" ]]; then
    cap="$(cat "$IN_DIR/$name.caption.txt")"
  fi
  printf '%s' "$cap" > "$OUT_DIR/$slug.caption.txt"

  # 4) json 元数据（Gradio 的 Scan 会读它）
  python3 - "$OUT_DIR/$slug.json" "$cap" "$dur" "$bpm" "$key" "$tsig" "$lang" <<'PY'
import json, sys
p, cap, dur, bpm, key, tsig, lang = sys.argv[1:8]
data = {
    "caption": cap,
    "duration": round(float(dur), 2),
    "bpm": int(float(bpm)) if bpm.strip() else None,
    "keyscale": key or "",
    "timesignature": tsig or "",
    "language": lang or "",
}
open(p, "w", encoding="utf-8").write(json.dumps(data, ensure_ascii=False, indent=2))
PY

  echo "$slug.mp3,$dur,$bpm,$key,$tsig,$lang,$cap" >> "$OUT_DIR/manifest.csv"
  echo "✓ $slug  ${dur}s"
done

# 汇总检查
n_audio=$(ls "$OUT_DIR"/*.mp3 2>/dev/null | wc -l | tr -d ' ')
n_lyric=$(find "$OUT_DIR" -name '*.lyrics.txt' -size +0c | wc -l | tr -d ' ')
n_cap=$(find "$OUT_DIR" -name '*.caption.txt' -size +0c | wc -l | tr -d ' ')
tot=$(awk -F, 'NR>1{s+=$2}END{print s/60}' "$OUT_DIR/manifest.csv")

echo "------------------------------------------------"
echo "音频 $n_audio 首 | 有歌词 $n_lyric | 有 caption $n_cap | 总时长 ${tot} 分钟"
echo "建议：首次训练用 8~15 首、总时长 10~45 分钟；caption 缺失可在 Gradio 里点 Auto Label 补齐。"
echo "输出目录：$OUT_DIR"
