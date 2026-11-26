# 16GB MacBook Air M4 · 文生音乐轻量实战包

四个脚本 + 一份手册，目标：**不租卡、不装 CUDA、不折腾 Linux**，只用这台 16GB M4 把三个项目走完。

| 文件 | 干什么 | 什么时候用 |
|---|---|---|
| `00_check_env.py` | 体检：芯片/内存/磁盘/MPS/依赖，写 `env_report.json` | 第一次，以及每次 OOM 之后 |
| `01_batch_gen.py` | 批量生成 + 固定 seed + 记录 RTF（项目一核心） | 项目一、项目三消融 |
| `02_eval_audio.py` | 八项 DSP 指标 + 硬伤标签 + 跨 seed 一致性 | 每次生成之后 |
| `03_prep_lora_data.sh` | 把一堆音频整理成 ACE-Step 1.5 LoRA 训练集 | 项目二第 1 步 |
| `04_micro_music.py` | 从零训一个 15M 参数的微型文生音乐模型（flow matching + 微型 VAE + DiT） | 项目三 3B |
| `prompts.json` | 6 条对照 prompt（中/英/器乐/说唱/民谣/交响） | 直接可用 |

> 脚本已在 Linux + CPU torch 上做过冒烟验证（训练 loss 从 1.45 降到 0.20，采样出声 8s、RMS 0.069）。Mac 上第一次跑请按下面顺序，不要跳步。

---

## 0. 为什么不是 ACE-Step v1.0

上一版报告里推荐的 v1.0 是 3.5B 参数，fp32 权重约 14GB。在 16GB 统一内存的 M4 上，它会把系统挤进 swap，生成一首 30 秒的曲子要几分钟到十几分钟，跑三次就想放弃。

**改用 ACE-Step 1.5**：2B turbo DiT + 0.6B LM（Qwen3），DiT-only 最低 4GB，LLM+DiT 最低 6GB，官方提供了 macOS 的 MLX 后端和启动脚本。你 16GB 的位置刚好在「能跑、但必须守纪律」的档位。

---

## 1. 环境准备（一次性，约 30 分钟，约 10GB 磁盘）

```bash
# 1) 基础工具
brew install uv ffmpeg python@3.12
uv --version && ffmpeg -version | head -1

# 2) 拉 1.5（注意是 ACE-Step-1.5，不是老的 ACE-Step）
cd ~/code && git clone https://github.com/ACE-Step/ACE-Step-1.5.git
cd ACE-Step-1.5 && uv sync

# 3) 体检（把本包脚本放进来或直接指定路径）
python3 ~/mac_music_kit/00_check_env.py

# 4) 下模型：先用最小的 2B turbo，国内走 modelscope 更快
uv run acestep-download --download-source modelscope
#   只要 DiT、不要 LM（最省内存）：
# uv run acestep-download --model acestep-v15-turbo

# 5) 启动（macOS 专用脚本会自动设 ACESTEP_LM_BACKEND=mlx --backend mlx）
./start_gradio_ui_macos.sh
# 浏览器打开 http://127.0.0.1:7860
```

第一次生成请用：**duration 30s、inference_steps 8、turbo 配置、先不要歌词**。成功出声再往上加。

**内存纪律（16GB 三条铁律）**
1. 生成前关掉 Chrome 的大项目标签、Docker、IDE 索引；`Activity Monitor` 里看「内存压力」要是绿的。
2. 单曲时长 ≤60 秒起步，稳定后再试 120 秒；600 秒是模型能力上限，不是你这台机器的能力上限。
3. 训练和生成不要同时开；Gradio 训练完必须**重启进程**再回去生成（官方教程明确要求，不然内存碎片会让你下一次 OOM）。

---

## 2. 项目一：跑通 + 建评测台（半天）

目标不是「听个响」，是产出一张**可复现的 baseline 表**。

### 步骤

```bash
cd ~/code/ACE-Step-1.5

# 1) 单曲跑通（GUI 里点一次，记下 Activity Monitor 的内存峰值）
#    参数：30s / 8 steps / seed 固定 1000

# 2) 批量：6 条 prompt × 2 seed，DiT-only 最快档
python3 ~/mac_music_kit/01_batch_gen.py --out ./runs/p1_ditonly \
    --no-lm --duration 30 --steps 8 --seeds 2

# 3) 加 LM 再跑一遍（LM 负责把 caption 扩写成结构化描述 + 规划歌词）
python3 ~/mac_music_kit/01_batch_gen.py --out ./runs/p1_lm \
    --duration 30 --steps 8 --seeds 2 --lm-model acestep-5Hz-lm-0.6B

# 4) 评测
python3 ~/mac_music_kit/02_eval_audio.py --runs ./runs/p1_ditonly --csv ./runs/eval_ditonly.csv
python3 ~/mac_music_kit/02_eval_audio.py --runs ./runs/p1_lm      --csv ./runs/eval_lm.csv
```

### 你要填的表（这张表就是项目一的交付物）

| 配置 | 30s 平均耗时 | RTF | 硬伤数 | 跨 seed 相似度 | 主观 1-5 |
|---|---|---|---|---|---|
| 2B turbo, no-LM, 8 步 | | | | | |
| 2B turbo + 0.6B LM, 8 步 | | | | | |
| 2B turbo, 16 步 | | | | | |

**判读规则（脚本已经内置）**
- `CLIP` 削波 / `SILENCE` 静音 / `NOISY` 噪声化 / `QUIET` 过轻 / `FLAT` 频谱过平 / `PSEUDO_STEREO` 假立体声 → 属于**硬伤**，直接判失败，不用听。
- `mean_sim > 0.97` → 同一 prompt 不同 seed 几乎一样，说明模式坍缩，多样性不合格。
- `tempo_bpm = nan` 在器乐/氛围类正常，别当 bug。

### 验收标准
1. 同一 prompt 同 seed 两次生成，`elapsed_s` 差异 <20%，说明可复现。
2. 6 条 prompt 里至少 4 条无硬伤标签。
3. 你能说出「加 LM 之后哪一项指标变好了、代价是多少秒」——这句话就是研究问题的雏形。

---

## 3. 项目二：LoRA / LoKr 风格定制（1–2 天）

16GB 的关键选择：**用 LoKr，不用 LoRA**。官方数据：1 小时 → 约 5 分钟，显存/内存占用低一个档。质量略逊于全 LoRA，但在你这台机器上「能跑完」比「理论上更好」重要。

### 第 1 步：准备数据（10–15 首，每首 ≤90 秒）

风格要**窄**：不要「我喜欢的歌」，要「2019 年以后的 City Pop 女声、副歌有明显 sax」这种能一句话说清的。

```bash
# 把你的音频丢进一个目录，命名随意；有歌词就放同名 .txt
python3 ~/mac_music_kit/03_prep_lora_data.sh \
    --in ~/Music/my_style --out ~/acestep_data/my_style_lora --max-sec 90

# 它会输出：xxx.mp3（44.1k 立体声、≤90s）+ .lyrics.txt + .caption.txt + .json + manifest.csv
# 先看 manifest.csv 的总时长：10–45 分钟最合适，超过 60 分钟你这台机器容易在 preprocess 阶段挂
```

### 第 2 步：在 Gradio 里训练

1. 打开 `LoRA Training` 标签页 → `Scan` 指向 `~/acestep_data/my_style_lora`。
2. 点 `Auto Label`：让 LM 给每首生成 caption。**BPM/Key 不要信 LM**，它会幻觉；有 Key-BPM-Finder 导出的 csv 就导入，没有就留空。
3. `Save Dataset`（生成 JSON）→ `Preprocess`（出 tensor，这一步最吃内存，别开别的 app）。
4. **重启 Gradio**（关掉进程重开，清内存）。
5. `Train` 页签选 **LoKr**：
   - batch 1
   - epochs：10–20 首 → 800；接近 100 首 → 500
   - 学习率用默认
6. 训练中如果卡住或报内存错：立刻停，重启进程，把曲长降到 60 秒，减到 8 首重来。

### 第 3 步：A/B 验收（这一步决定项目二算不算完成）

```bash
# 同一个 prompt、同一个 seed，各生成 3 条：base vs lora
python3 ~/mac_music_kit/01_batch_gen.py --out ./runs/p2_base --no-lm --duration 30 --seeds 3 --limit 2
python3 ~/mac_music_kit/01_batch_gen.py --out ./runs/p2_lora --no-lm --duration 30 --seeds 3 --limit 2 \
    --config acestep-v15-turbo-lora   # 具体 lora 配置名以训练页输出为准

python3 ~/mac_music_kit/02_eval_audio.py --audio ./runs/p2_base/*.flac ./runs/p2_lora/*.flac
```

**盲听**：把 6 个文件改名为 a1..a6，随机构造一个对照表，自己听两遍再对答案。如果盲听分不出，说明这次 LoRA 是「拟合了数据但没学到风格」——常见原因是 caption 写得太笼统、数据里风格不统一。

---

## 4. 项目三：消融与小模型（1 个周末）

### 3A 推理期消融（本地可做，是真研究）

固定 prompt 和 seed，只改一个变量，每组 3 个 seed：

| 变量 | 取值 | 想验证什么 |
|---|---|---|
| `inference_steps` | 8 / 16 / 32 | 蒸馏模型加到多少步开始边际收益归零 |
| `shift` | 1.0 / 3.0 / 5.0 | 采样调度对长曲结构的影响 |
| LM | on / off | 结构化描述对「歌词-旋律对齐」的贡献 |
| duration | 30 / 60 / 120 | 时长拉长后质量是否塌（看硬伤率） |

```bash
for s in 8 16 32; do
  python3 ~/mac_music_kit/01_batch_gen.py --out ./runs/p3_steps$s --no-lm --steps $s --seeds 3 --duration 30
  python3 ~/mac_music_kit/02_eval_audio.py --runs ./runs/p3_steps$s --csv ./runs/eval_steps$s.csv
done
```

这张「steps vs 硬伤率/相似度/耗时」的曲线，比任何综述都值钱——因为它是你自己测的。

### 3B 微模型：30 分钟从零训一个文生音乐模型

```bash
# 训练（默认 8s 片段、dim 256、8 层，CPU 约 0.6s/步；M4 的 MPS 会更快）
python3 ~/mac_music_kit/04_micro_music.py --mode train \
    --data ~/acestep_data/my_style_lora --out ~/micro_out --steps 600

# 生成
python3 ~/mac_music_kit/04_micro_music.py --mode sample --out ~/micro_out \
    --caption "citypop, warm female vocal, analog synth, 80s chorus" --n-samples 3 --cfg 1.5

# 消融：关掉 CFG
python3 ~/mac_music_kit/04_micro_music.py --mode sample --out ~/micro_out --cfg 1.0 --n-samples 3
```

它里面有：微型 VAE（时间压缩 16×、频率 8×，对应 ACE 的 DCAE）、DiT + adaLN 条件注入（对应 ACE 的 DiT）、flow matching 目标（`x_σ=(1-σ)x0+σε`，预测 x0）、CFG、Griffin-Lim 出声。

**注意**：它频率上限 8kHz，所以 `02_eval_audio.py` 一定会给它打 `DULL` 标签——这不是 bug，是评测台正常工作，也正好演示「指标能抓出模型的物理上限」。它的意义是**验证管线**（数据→latent→训练→采样→出声→评测全链路），不是产出好听的音乐。

### 3C 如果目标是把结果写成论文
租按小时的 4090（约 2–3 元/小时），只做两件事：跑 2B/4B 的正式消融、跑一次全 LoRA 对照。本地只负责出假设和数据。

---

## 5. 七天时间表（每天 2–3 小时）

| 天 | 任务 | 产出 |
|---|---|---|
| D1 | 环境 + 单曲跑通 | 一段 30s 音频 + 内存峰值记录 |
| D2 | 项目一批量 + 评测 | baseline 三行表 |
| D3 | 数据整理（10–15 首） | `manifest.csv`（总时长 10–45min） |
| D4 | LoKr 训练 + 重启纪律 | 一个 lora 权重 |
| D5 | A/B 盲听 + 评测 | A/B 结论（学到 / 没学到） |
| D6 | 3A 消融（steps / shift） | 两张曲线 |
| D7 | 3B 微模型 + 写一页总结 | 微模型 + 结论 |

---

## 6. 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 生成到一半卡死 / 系统转菊花 | 统一内存被吃满，开始 swap | 降 duration 到 30s；`--no-lm`；`--offload-to-cpu`；重启 Gradio |
| `MPS backend out of memory` | MPS 有 wired limit | `PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0` 环境变量；或换 `--device cpu`（慢但能跑） |
| 安装时报 Python 版本不对 | 1.5 要求 3.11–3.12 | `uv python install 3.12`，在仓库里 `uv sync` |
| 模型下载卡住 | 官方源在境外 | `--download-source modelscope` |
| 训练 loss 不降 | 数据 caption 太笼统 / 音频太长 | 重写 caption 到「风格+乐器+情绪」；裁到 60s；减到 8 首 |
| 训练后生成没变化 | LoRA 强度低 / epoch 不足 | 提高 lora scale；epochs +200；确认 A/B 用的是同一个 seed |
| 评测报 `nan` tempo | 无节拍（氛围/器乐） | 正常，忽略该列 |
| `librosa` 装不上 | numpy 版本冲突 | `pip install -U librosa soundfile`，或 `uv pip install librosa` |

---

## 7. 一句话总结

16GB M4 做不了「训练一个基座」，但完全做得了「跑通一个 2B 基座 + 定制一个风格 + 做一组真实消融 + 从零训一个微模型」。这三个项目加起来，正好覆盖一个文生音乐研究者需要的第一年基本功：**可复现的推理、可控的条件、可测量的指标**。
