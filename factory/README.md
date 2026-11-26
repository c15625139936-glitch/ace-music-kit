# 自建音乐生产框架（架在 ACE-Step 之上）

## 一、先说清楚"自研"的边界

在这个 16GB M4 上，**不要重训基座**。这不是保守，是你自己已经测出来的结论：

- 3B 微型模型（自建 AE + DiT flow matching，9 首语料）停在"糊 + 嘶"：糊来自 64 带 mel 重建上限，嘶来自带内平坦化 + GL 相位，**换反演算法无效**（B0/B1/B2 三种实测无差）。
- 项目二 LoKr 风格定制已被彻底证伪。
- 语料只有 9 首唯一内容，扩数据不可行。

所以"我自己的框架"不是"我的新主干"，而是**ACE-Step 之上的四层生产系统**：换得掉的是它不管的那部分，换不掉的是它的主干。

```
① 计划层  plan.yaml      结构化条件（风格/编制/情绪/混音/禁止项）+ 生成参数 + 验收门限 + 授权条款
② 生成层  ACE-Step 1.5   8 步 turbo / shift 3 / 30 s / 一次 N 个候选（seed = base + 17k）
③ 后处理层 post 签名     瞬态 → 微时序 → 空间(IR) → 去相关 → 纹理 → 响度对齐
④ 验收层  qc gate        crest / 中侧比 / hi8k / IOI-CV，四项过门才算 PASS
⑤ 交付层  deliver/       audio.wav + manifest.json（模型/seed/参数/授权/AI 标注）+ qc_report.md
```

这套东西的商业价值不在"模型是我的"，而在**每一条音频都能回答三个问题**：怎么生成的、为什么不塑料、客户能用在哪。这是甲方真正付钱的部分。

## 二、跑起来

```bash
export PY=~/ACE-Step-1.5/.venv/bin/python
mkdir -p ~/music_factory && cp -r <本包>/music_factory ~/
$PY -m pip install pyyaml            # 只需一次

# 全流程：生成 4 个候选 → 后处理 → 质检 → 挑选交付
cd ~/ACE-Step-1.5 && $PY ~/music_factory/factory.py \
    --plan ~/music_factory/plans/citypop_30s.yaml --out ~/factory_out/citypop_v1

# 只重跑后处理与质检（改完 yaml 的 post 段用这个，省掉重新生成）
cd ~/ACE-Step-1.5 && $PY ~/music_factory/factory.py \
    --plan ~/music_factory/plans/citypop_30s.yaml --out ~/factory_out/citypop_v1 --reuse

# 不加载模型，拿现成音频验证链路
$PY ~/music_factory/factory.py --plan ... --from-wav some.wav --out /tmp/smoke
```

生成慢、调参快，所以 **`--reuse` 是日常主力**：一次生成 4 个候选，之后所有签名实验都在已有音频上做，不动模型。

## 三、调优只有三条路径，别乱试

1. **caption 顺序即权重**：`genre, era, vocal, instruments` 越靠前越被强调；`avoid` 段只能起弱作用，别指望它救回削波。
2. **签名（post）才是你的"厂牌音色"**：同一批候选，换 `wet / decorr / transient / sat` 四组数，听感差异远大于换 caption。给你的每个风格存一组数，就是你的产品资产。
3. **门限决定返工率**：`qc` 里的区间不是审美，是你对客户的 SLA。收紧要谨慎——先跑 20 条看真实分布，再把区间设成 P10–P90，否则一半交付都进 REVIEW。

响度统一在交付时做，别塞进后处理：

```bash
ffmpeg -i deliver/<slug>/audio.wav -af loudnorm=I=-14:TP=-1.5:LRA=11 -ar 48000 -ac 2 out.wav
```

## 四、商业变现：四条 SKU，一条比一条重

| SKU | 交付物 | 你的边际成本 | 定价锚 |
|---|---|---|---|
| A 定制单曲 | 30 s 成片 + 质检报告 + 授权书 | 近乎零（本地推理） | 人工作曲+制作的 5%–15% |
| B 歌单/批量 | 10–20 首同风格，统一签名 | 批量后 RTF 摊薄 | A 的 0.6–0.7 倍/首 |
| C 长音频配乐 | 有声书/播客按分钟配 | 需要切片与卡点服务 | 按分钟计，含剪辑 |
| D 白标 API | 你的 frame + 你的门限，挂客户系统 | 需要 SLA 与并发 | 月费 + 按量 |

**定价别按成本定。** 本地推理的电费近乎零，按成本定等于自杀。按"客户拿它替代了什么"定价：一条 30 秒品牌 BGM 替代的是 3000–8000 元的外包作曲，你取 5%–15%，再用质检报告和授权书撑住这个价。授权是第二个杠杆：个人使用 / 商用单项目 / 全媒体买断，三档差 3–5 倍，**同一份音频可以卖三次**。

**合同必须写死的四句**：

1. 授权范围（媒介、地域、期限、是否可转授），默认只给"商用单项目 + 全球 + 永久"。
2. **AI 生成标注义务由谁承担**——通常是交付方在元数据里写，发布方在平台侧标注，两边都写清。
3. 不承诺与特定艺人/作品相似（风格模仿类需求的唯一挡箭牌）。
4. 上游许可：把 ACE-Step 的 LICENSE 与 checkpoint 模型卡复印件作为合同附件，**不要自己口头承诺 IP 赔偿**——你无法声明训练数据 provenance。

**许可自查（三处必须一致，不一致按更严的走）**：

```bash
ls -l ~/ACE-Step-1.5/LICENSE*; head -3 ~/ACE-Step-1.5/LICENSE
grep -niE 'license|apache|mit' ~/ACE-Step-1.5/README.md | head -5
ls -l /Users/Zhuanz/pinokio/drive/drives/peers/*/checkpoints/*/ | head
```

## 五、能换的东西 / 不能换的东西

| 想改 | 改哪里 | 代价 |
|---|---|---|
| 换基座（未来换 1.5 之外的模型） | `gen_candidates()` 一个函数 | 低，其余四层不动 |
| 加风格 | 新增一个 plan.yaml + 一组 post 签名 | 低 |
| 改验收标准 | `qc` 段 + `qc()` 里的 check 列表 | 低，且这份门限可直接变成 SLA |
| 提高音质天花板 | 换 1D 波形 VAE / 提高潜帧率 | **高**，属 3C 论文范围，不是产品迭代 |

最后一行是关键：产品迭代的天花板由 ①—⑤ 决定，音质天花板由表征决定。前者一周能改，后者要重训。**先卖前者，别等后者。**
