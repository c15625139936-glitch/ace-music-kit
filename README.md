# ACE Music Kit · 端侧文生音乐生产管线

在 16 GB Apple Silicon 机器上，把 ACE-Step 1.5 从一个"能出声的玩具"做成"能交付的生产线"：
固定风格 → 多候选生成 → 人味后处理 → 四道质检门 → 交付包。

本仓库只包含**代码、配置、文档**。模型权重（11 GB）与生成出的音频都不在库内，原因见 `NOTICE.md`。

## 目录

| 路径 | 内容 |
|---|---|
| `factory/` | 生产管线：`factory.py`（生成→后处理→质检→交付）、`ops.py`（版本目录/回归基线/多样性）、`run_sv.sh`（短视频 BGM 一条命令跑完）、`plans/`（四个风格配方） |
| `kit/` | 单机工具：环境自检、批量生成、音频评测、LoRA 数据准备、微型模型训练、人味后处理 `05_humanize.py` |
| `tools/` | `tidy_logs.py`（日志盘查）、`home_inventory.py`（家目录按阶段清点） |
| `web/` | 单文件落地页（报价、下单流程，纯前端） |
| `docs/` | 论文初稿与生成脚本 |

## 四个风格配方（plans/）

一个风格 = **caption + 后处理签名 + 质检门限** 三件套。门限必须按风格单独定，不能全局一套。

| plan | 风格 | eq_highshelf | crest 门 | hi8k 门 |
|---|---|---|---|---|
| `citypop_30s.yaml` | City Pop 复古 | 6 | 9–18 | 0.012–0.030 |
| `lofi_30s.yaml` | Lo-fi 低保真 | 2 | 9–18 | 0.006–0.022 |
| `cinematic_30s.yaml` | 电影氛围 | 4 | 12–22 | 0.010–0.028 |
| `electronic_30s.yaml` | 电子未来感 | 8 | 9–16 | 0.014–0.035 |

## 快速开始

依赖本机已装好的 ACE-Step 1.5（仓库与本仓库分开部署）。

```bash
python3 factory/factory.py --plan factory/plans/lofi_30s.yaml --out ~/factory_out/lofi_v1
bash factory/run_sv.sh --style lofi --dur 30 --use cut --candidates 4
```

`run_sv.sh` 的完整参数见 `factory/README.md`。常用：

- `--fresh` 换一批随机种子（避免每次出同一批）
- `--seed 1201` 复现上一批
- `--prompt "..."` 临时覆盖 caption
- `--dur 15|30|60` 交付时长

## 质检四门

| 指标 | 含义 | 为什么 |
|---|---|---|
| `crest` dB | 峰值因数 | 太低 = 糊成一团，太高 = 只有嘶声没有内容 |
| `ms_db` dB | 中侧能量比 | 判断立体声去相关是否真的生效（谐波音乐的时域相关系数天生接近 1，不能用它） |
| `hi8k` | 8 kHz 以上能量占比 | 高频是否被解码器磨平 |
| `ioi_cv` | 起音间隔变异系数 | 节奏是否有变化，还是机械等距 |

## 已知边界（实测，勿重复踩）

- `--steps` 超过 8 会被 turbo 硬钳，产物逐字节相同
- `shift` 提高不了高频，唯一有效的高频后处理是 `highshelf f=4000 g=6`
- 16 GB 机器连续重跑 30 s 生成会累积显存碎片，第三次极易 OOM
- 30 s 单条耗时约 254 s（RTF≈0.118），约 14 条/小时

## 许可

自有代码见 `LICENSE`；上游 ACE-Step 的许可与义务见 `NOTICE.md`，使用前请自行核对上游仓库 LICENSE、README 与 checkpoint 模型卡三处。
