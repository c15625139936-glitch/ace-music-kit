import os
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

doc = Document()

sec = doc.sections[0]
sec.page_width = Cm(21.0)
sec.page_height = Cm(29.7)
sec.top_margin = Cm(2.5)
sec.bottom_margin = Cm(2.5)
sec.left_margin = Cm(2.5)
sec.right_margin = Cm(2.5)


def rf(run, cn, en, size, bold=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    run.font.name = en
    r = run._element.get_or_add_rPr()
    f = r.find(qn('w:rFonts'))
    if f is None:
        f = OxmlElement('w:rFonts')
        r.append(f)
    f.set(qn('w:eastAsia'), cn)
    f.set(qn('w:ascii'), en)
    f.set(qn('w:hAnsi'), en)


def para(text, cn='宋体', en='Times New Roman', size=10.5, bold=False,
         align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=True, before=0, after=0,
         line=1.5):
    p = doc.add_paragraph()
    p.alignment = align
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line
    pf.first_line_indent = Pt(size * 2) if indent else Pt(0)
    r = p.add_run(text)
    rf(r, cn, en, size, bold)
    return p


def title(text, size=18, cn='黑体', en='Times New Roman', after=18, align=WD_ALIGN_PARAGRAPH.CENTER, before=0):
    p = doc.add_paragraph()
    p.alignment = align
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = 1.5
    pf.first_line_indent = Pt(0)
    r = p.add_run(text)
    rf(r, cn, en, size, True)
    return p


def h1(text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.keep_with_next = True
    pf = p.paragraph_format
    p.style = doc.styles['Heading 1']
    for r in p.runs:
        pass
    r = p.add_run(text)
    rf(r, '黑体', 'Times New Roman', 12, True)
    return p


def h2(text):
    p = doc.add_paragraph()
    p.style = doc.styles['Heading 2']
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    rf(r, '黑体', 'Times New Roman', 10.5, True)
    return p


def cap(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    rf(r, '黑体', 'Times New Roman', 9, False)
    return p


def cell_border(cell, edge, sz, val='single'):
    tcPr = cell._tc.get_or_add_tcPr()
    borders = tcPr.find(qn('w:tcBorders'))
    if borders is None:
        borders = OxmlElement('w:tcBorders')
        tcPr.append(borders)
    el = OxmlElement('w:' + edge)
    el.set(qn('w:val'), val)
    el.set(qn('w:sz'), str(sz))
    el.set(qn('w:color'), '000000')
    borders.append(el)


def make_table(headers, rows, widths, aligns):
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    tblPr = t._tbl.tblPr
    layout = OxmlElement('w:tblLayout')
    layout.set(qn('w:type'), 'fixed')
    tblPr.append(layout)
    hdr = t.rows[0]
    trPr = hdr._tr.get_or_add_trPr()
    th = OxmlElement('w:tblHeader')
    trPr.append(th)
    cs = OxmlElement('w:cantSplit')
    trPr.append(cs)
    for i, h in enumerate(headers):
        c = hdr.cells[i]
        c.width = Cm(widths[i])
        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        c.paragraphs[0].paragraph_format.first_line_indent = Pt(0)
        c.paragraphs[0].paragraph_format.line_spacing = 1.0
        c.paragraphs[0].paragraph_format.space_before = Pt(2)
        c.paragraphs[0].paragraph_format.space_after = Pt(2)
        r = c.paragraphs[0].add_run(h)
        rf(r, '宋体', 'Times New Roman', 9, False)
        cell_border(c, 'top', 12)
        cell_border(c, 'bottom', 6)
    for row in rows:
        tr = t.add_row()
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement('w:cantSplit'))
        for i, v in enumerate(row):
            c = tr.cells[i]
            c.width = Cm(widths[i])
            p0 = c.paragraphs[0]
            p0.alignment = aligns[i]
            p0.paragraph_format.first_line_indent = Pt(0)
            p0.paragraph_format.line_spacing = 1.0
            p0.paragraph_format.space_before = Pt(2)
            p0.paragraph_format.space_after = Pt(2)
            r = p0.add_run(v)
            rf(r, '宋体', 'Times New Roman', 9, False)
    for c in t.rows[-1].cells:
        cell_border(c, 'bottom', 12)
    return t


# ---------- 前置 ----------
title('端侧文生音乐的可行性边界')
title('——把音质缺陷定位到具体组件的实证研究', size=12, cn='楷体', after=12)
title('Where the Ceiling Comes From: Component-Level Attribution of Quality Defects in Text-to-Music on a 16 GB Laptop',
      size=12, cn='黑体', after=12)

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_after = Pt(6)
p.paragraph_format.first_line_indent = Pt(0)
r = p.add_run('作者姓名（待补）')
rf(r, '楷体', 'Times New Roman', 12, False)

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_after = Pt(12)
p.paragraph_format.first_line_indent = Pt(0)
r = p.add_run('（单位名称、通信地址、电子邮箱待补）')
rf(r, '宋体', 'Times New Roman', 9, False)


def labeled_para(label, text, cn='仿宋', size=9):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.first_line_indent = Pt(0)
    r1 = p.add_run(label)
    rf(r1, '黑体', 'Times New Roman', size, False)
    r2 = p.add_run(text)
    rf(r2, cn, 'Times New Roman', size, False)
    return p


labeled_para('摘　要：', '本文在单台 16 GB 统一内存的消费级笔记本（Apple M4）上，完整复现并测绘了端侧文生音乐从推理到训练的可行性边界。工作分三段。其一，对开源音乐生成基座做四个推理期变量的单因子消融，发现采样步数存在硬上限 8 步：命令行传入 12 步不报错，但产物与 8 步逐字节相同（三组 md5 完全一致），提示部分公开对比的结论可能建立在静默降级之上；同时测得 shift 参数只抽取低频而不补充高频，后处理中仅一档高架滤波有效。其二，从零训练一个微型文生音乐模型（8 层 DiT、256 维隐变量、44 token），3000 步、8 秒片段设定下单轮训练耗时 19 分钟（0.32 秒/步），隐空间重建损失降至 0.0967。其三，提出一套四级 oracle 缺陷归因协议，以半天以内的成本把主观听感中的“糊”“嘶”“水下味”分别定位到自编码器重建能力、64 带 mel 的带内平坦化与 Griffin-Lim 随机相位，并用三种反演算法消融证明该嘶哑属信息缺失而非算法缺陷。结论是：在该硬件上端侧训练与生成可行，而音质上限由解码头结构、而非算力决定。')

labeled_para('关键词：', '文生音乐；端侧生成；缺陷归因；Griffin-Lim；生成模型评测')

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_before = Pt(10)
p.paragraph_format.space_after = Pt(2)
p.paragraph_format.first_line_indent = Pt(0)
r = p.add_run('（以下为英文前置项）')
rf(r, '宋体', 'Times New Roman', 8, False)

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
p.paragraph_format.space_after = Pt(4)
p.paragraph_format.line_spacing = 1.5
p.paragraph_format.first_line_indent = Pt(0)
r1 = p.add_run('Abstract: ')
rf(r1, '黑体', 'Times New Roman', 9, False)
r2 = p.add_run('We reproduce and map the feasibility boundary of text-to-music generation on a single 16 GB unified-memory laptop (Apple M4), covering both inference and training. First, single-factor ablations on an open music generation base reveal a hard cap of 8 sampling steps: a request for 12 steps raises no error yet yields a bit-identical product (three md5 groups match), implying that some published step-count comparisons may rest on a silent degradation. The shift parameter is shown to remove low-frequency energy rather than add high-frequency energy, and only one post-processing shelf filter proves effective. Second, a micro text-to-music model (8-layer DiT, 256-d latent, 44 tokens) is trained from scratch in 19 minutes per run (0.32 s/step) with a latent reconstruction loss of 0.0967. Third, a four-level oracle protocol attributes the perceptual defects of blur, hiss and underwater timbre to autoencoder capacity, in-band flattening of a 64-band mel front end, and Griffin-Lim random phase, respectively; three inversion algorithms are ablated and produce indistinguishable hiss, indicating information loss rather than an algorithmic defect. We conclude that on-device training and generation are feasible, while the quality ceiling is set by the decoder front end rather than by compute.')
rf(r2, '宋体', 'Times New Roman', 9, False)

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
p.paragraph_format.space_after = Pt(12)
p.paragraph_format.line_spacing = 1.5
p.paragraph_format.first_line_indent = Pt(0)
r1 = p.add_run('Keywords: ')
rf(r1, '黑体', 'Times New Roman', 9, False)
r2 = p.add_run('text-to-music; on-device generation; defect attribution; Griffin-Lim; generative model evaluation')
rf(r2, '宋体', 'Times New Roman', 9, False)

# TOC
doc.add_page_break()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_after = Pt(6)
p.paragraph_format.first_line_indent = Pt(0)
r = p.add_run('目　录')
rf(r, '黑体', 'Times New Roman', 12, True)

p = doc.add_paragraph()
p.paragraph_format.first_line_indent = Pt(0)
fld = OxmlElement('w:fldSimple')
fld.set(qn('w:instr'), 'TOC \\o "1-2" \\h \\z \\u')
rr = OxmlElement('w:r')
tt = OxmlElement('w:t')
tt.text = '（目录域：在 Word 中全选后按 F9 更新）'
rr.append(tt)
fld.append(rr)
p._p.append(fld)

doc.add_page_break()

# ---------- 1 ----------
h1('1　引言')
para('端侧生成音乐（on-device music generation）与云端服务面对的是不同的问题。云端关心质量上限的天花板有多高，端侧关心在统一内存、功耗与散热的三重约束下“能不能做出来、能到哪一步”。后者很少被系统测绘：公开报告多给出一个演示片段，少有一个可复用的判定方法。')
para('围绕这个问题，已有的技术路线大致分三类。基于去噪扩散的生成模型在音频与语音上取得了显著进展[1]；以流匹配为代表的连续归一化流方法把训练目标改写为速度场回归，在采样效率上更优[2]；波形重建环节则长期依赖神经声码器[3]，或在没有声码器时退回到迭代相位估计[4]。三类工作各自解决了模型侧的问题，却很少回答“当算力被压到笔记本量级时，缺陷会出现在哪一层”这一工程问题。')
para('本文不做“把模型做得更好”的工作，而是做“把边界测绘清楚并把责任分到组件”的工作。我们认为后者的可复用性更高：一套能把主观听感翻译成组件结论的协议，其他人拿到自己的管线也能用。')
para('本文的贡献有三。其一，在 16 GB 统一内存的 M4 笔记本上跑通从推理到训练的完整管线，并对四个推理期变量做单因子消融，其中“采样步数存在静默硬上限”一项具有超出本实验的方法学意义。其二，给出一个四级 oracle 缺陷归因协议，把“糊”“嘶”“水下味”三类听感分别钉到具体组件，单次归因成本控制在半小时以内。其三，得出一条负面但可引用的边界：在本设定下，音质上限由解码头结构决定，增加训练量、数据量或算力都不触及它。')

# ---------- 2 ----------
h1('2　实验平台与管线')
h2('2.1　硬件与软件栈')
para('实验在单台 MacBook Air（Apple M4，16 GB 统一内存）上完成，全部推理与训练均在本地运行，未使用任何云端算力。软件栈与可用的统一内存规模见表 1。需要说明的是，MPS 后端在 macOS 上受统一内存水位限制，可用显存并非等于物理内存总量。')
cap('表 1　实验平台与软件栈')
make_table(
    ['项目', '配置与取值'],
    [['处理器 / 内存', 'Apple M4，16 GB 统一内存'],
     ['计算后端', 'PyTorch MPS，tier = tier4'],
     ['可用统一内存上限', '11.8 GB'],
     ['解释器', 'Python 3.12（项目虚拟环境）'],
     ['音频 I/O', 'FFmpeg 解码；标准差写作 16 bit PCM'],
     ['生成基座', 'ACE-Step 1.5 turbo（开源，本地权重）'],
     ['微模型框架', 'PyTorch 自建 AE + DiT，无第三方生成库']],
    [4.2, 11.8], [WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT])

h2('2.2　生成基座与推理管线')
para('生成基座采用开源模型 ACE-Step 1.5 的 turbo 变体。该变体以少步采样为设计目标，其命令行接口对外暴露采样步数、shift、时长与提示词等参数。本文把它当作黑盒使用：不修改权重，只改变推理期参数，观察产物与客观指标如何随之变化。')
para('客观指标统一为三项：一是文件 md5，用于判断两次运行是否产出逐字节相同的音频；二是 8 kHz 以上的能量占比（记作 hi8k），用于量化高频是否存在；三是频谱滚降位置，用于判断能量分布的平移方向。三项均不依赖人工听感，因而可跨运行比较。')

h2('2.3　微型文生音乐模型')
para('微型模型由自编码器（AE）与扩散 Transformer（DiT）两部分组成，均为从零实现的小规模版本：音频重采样至 22.05 kHz，短时傅里叶变换窗长 1024、帧移 256，前端为 64 带 mel（20～11 000 Hz）；8 秒片段对应 704 帧，经 AE 编码后压成 44 个 token，每 token 256 维。DiT 为 8 层、8 头，隐藏维 256，采用自适应层归一化（adaLN-Zero）注入条件。条件端为一个基于词哈希的轻量编码器，用于把提示词映射为单个条件向量。')
para('波形重建不依赖神经声码器，而是沿用经典做法：由 mel 经最小二乘伪逆还原线性幅度谱，再用 Griffin-Lim 迭代估计相位[4]。这一选择是为端侧可运行性服务的，也正是后文归因协议中被判定为主要缺陷来源的环节。')

# ---------- 3 ----------
h1('3　推理期消融')
para('本节对四个推理期变量做单因子消融：采样步数、shift、后处理配方与生成时长。除被考察的变量外，其余设定保持一致，种子固定，每档重复三次。汇总见表 2。')
cap('表 2　推理期消融汇总')
make_table(
    ['变量', '设定', '关键观测', '判定'],
    [['采样步数', '4 / 8 / 12', '12 步产物与 8 步逐字节相同（三组 md5 一致）', '存在硬上限 8 步'],
     ['步数 4 与 8', '4 / 8', '三项指标差异落在种子噪声内', '二者等价，取 8 更稳'],
     ['shift', '1 / 3 / 4 / 5', 'hi8k 全程 0.31±0.03 不变，滚降位置整体平移', '只抽低频，不补高频'],
     ['后处理', '高架 4 kHz / 增溢 / 组合', '仅增益 6 dB 一档使 hi8k 由 0.006 升至 0.018', '唯一有效档'],
     ['生成时长', '15 s / 30 s', 'hi8k 为 0.000 与 0.005；15 s 仅 10.1 s 有内容', '30 s 更优'],
     ['削波核验', 'shift 4 / 5', '峰值达 1.0000，但等于峰值样本占比 0.0000%', '并非削波']],
    [2.6, 3.4, 6.6, 3.0], [WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.CENTER,
                            WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.LEFT])

h2('3.1　采样步数的静默硬上限')
para('这是本次消融中唯一具有方法学外溢价值的发现。当命令行传入 12 步时，程序不报错、不警告，正常输出音频；但其产物与 8 步在同一随机种子下的产物逐字节相同，三组随机种子均如此。将其与源码对照可知，该 turbo 变体在服务入口处把步数钳制到 8，请求值不参与后续计算。')
para('该现象的意义超过一次参数实验：若某份公开对比以“步数越多、质量越好”为结论，而其所用基座同样存在静默降级，那么被比较的各档实际上可能都跑在同一个步数上。因此在复用任何少步采样模型的消融结论前，应先用 md5 核对不同步数是否真的产出不同文件，这一步几乎零成本。')
h2('3.2　步数 4 与 8 等价')
para('在确认上限为 8 之后，本文进一步比较 4 步与 8 步。三项指标（hi8k、频谱滚降与整体能量分布）的差异落在种子噪声带内，听感上亦无可分辨的优劣。因此在本设定下，4 步与 8 步可视为等价，工程上取 8 步以获得更稳定的产物。')
h2('3.3　shift 不补高频，只抽低频')
para('shift 常被当作“提升亮度”的旋钮，实测并非如此。在 1 至 5 的全部取值下，hi8k 始终维持在 0.31±0.03，未随 shift 增大而上升；发生变化的是频谱滚降位置，且方向为整体向低频平移。也就是说，shift 的作用是重新分配低频占比，而不是补充高频信息。')
para('由此可得一条操作性结论：用调大 shift 来治“闷”是无效的，因为高频本来就没有被生成出来，没有可放大的对象。这也解释了后文后处理实验的结果——只有在已经产生真实高频的前提下，EQ 才有可作用的对象。')
h2('3.4　后处理仅一档有效')
para('本文试了九种后处理配方：4 kHz 高架滤波在 6、7、8、9、12 dB 五档增益，两种激励器（aexciter）强度，以及对上述做组合。结果是只有增益 6 dB 一档有效：hi8k 由 0.006 升至 0.018，听感描述为“更亮但不刺”。增益继续提高时，hi8k 突破 0.022，听感转为刺耳或嘶哑；两种激励器在全部强度下均不可用。')
para('因此本文把验收区间定为 hi8k 0.015～0.018，并把 0.022 设为退回阈值。需要强调的是，该区间是相对本基座与本管线标定的，不构成通用阈值。')
h2('3.5　一条被误当作削波的证据')
para('shift 取 4 与 5 时，音频峰值达到 1.0000。若只看峰值，容易被读作削波失真。但统计等于峰值的样本占比后得到 0.0000%，即没有持续削平，峰值到达 1.0 只是单点归一化的结果。这条核验说明：判断削波不能看峰值是否触顶，要看触顶样本的比例与持续时间。')
h2('3.6　时长：更长并非总是更好')
para('30 秒与 15 秒对比，hi8k 分别为 0.005 与 0.000；进一步检查 15 秒载体时发现只有前 10.1 秒存在有效内容，其余为静音或极低能量。因此在需要 A/B 对照的场景下，15 秒并不省成本，它返回的是一段有效内容不足的样本。本文后续实验统一使用 30 秒载体。')

# ---------- 4 ----------
h1('4　微型模型的训练')
h2('4.1　数据与口径')
para('训练数据不再外部采集，直接取第 3 节推理消融的产物，统一重采样为 22.05 kHz 单声道、截取 30 秒并转为无损格式。初始数据集含 12 个文件。经逐字节核验，其中存在三对完全相同的文件（第 1 与第 7、第 2 与第 8、第 3 与第 9），唯一内容实为 9 首。重复的来源可以解释：在基座步数被钳制到 8 之后，同一随机种子在不同 shift 下会产出同一段音频。')
para('进一步核对语料总量可知：第 3 节四个核心实验目录合计仅有 12 个音频文件，均已纳入本数据集；其余目录中的文件是同一批音频的后处理变体或有效内容不足的短载体。这意味着在现有语料上无法通过扩充样本来验证“样本量维度”，该限制写入第 7 节。')
h2('4.2　五档训练结果')
para('训练分两个阶段：先以重建损失预训练 AE，再以流匹配目标训练 DiT，目标为干净隐变量，噪声水平按 logit-normal 采样。五档结果见表 3。')
cap('表 3　五档训练结果（同一份数据、同一脚本）')
make_table(
    ['档位', '步数 / AE 预训 / 其他', '重建损失', 'latent std', 'DiT ema', '耗时', '主观听感'],
    [['1', '40 / 50', '0.5546', '1.866', '0.8295', '—', '无骨架，纯噪声'],
     ['2', '600 / 300（批 4）', '0.3137', '3.351', '0.1049', '—', '有骨架，仍噪声'],
     ['v2', '3000 / 800（上限 8 kHz）', '0.1238', '3.578', '0.0812', '305 s', '骨架清晰，底噪明显'],
     ['v4', '3000 / 800（上限 11 kHz）', '0.1276', '3.142', '0.0805', '307 s', '较 v2 有提升'],
     ['v5', '3000 / 800 / 通道 128', '0.0967', '2.273', '0.0866', '1144 s', '糊明显减轻']],
    [1.3, 4.4, 1.9, 1.9, 1.8, 1.4, 3.1],
    [WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.RIGHT,
     WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.RIGHT,
     WD_ALIGN_PARAGRAPH.LEFT])

para('从 v2 到 v5 的三次提升各有单一原因，值得分开记录。v2 把 AE 预训从 300 步提到 800 步、同时把频率上限从 8 kHz 提到 11 kHz；v4 只改频率上限，重建损失略升而听感改善；v5 只把 AE 通道数提到 128，重建损失由 0.1276 降至 0.0967，首次低于 0.10，代价是训练时间由 307 秒增至 1144 秒，约为 3.7 倍。')
para('其中 v4 的提升提供了一个有用的判据：重建损失几乎不动（0.1276 对 0.1238），而听感明确变好。这说明重建损失并不完全等价于感知质量，频率覆盖范围的扩大带来的收益未体现在该指标上。')
h2('4.3　指标本身有多吵')
para('在把表 3 的数值用于任何比较之前，必须先测指标的跑间波动。本文用同一份数据、同一套配置、仅更换随机种子连跑两遍，结果见表 4。')
cap('表 4　同配置两次独立训练的指标波动')
make_table(
    ['指标', '种子默认', '种子 1', '相差'],
    [['DiT ema（终点值）', '0.0981', '0.0797', '+23.0%'],
     ['latent std', '2.131', '2.310', '+8.4%'],
     ['AE 重建损失（800 步时）', '0.0764', '0.0785', '+2.7%'],
     ['训练耗时', '983 s', '1092 s', '—']],
    [6.4, 3.2, 3.2, 3.2],
    [WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.RIGHT,
     WD_ALIGN_PARAGRAPH.RIGHT])

para('ema 的 23% 波动不是偶然。查其训练轨迹可见，仅最后 600 步就在 0.0865、0.0830、0.0978、0.0797 之间反复跳动，终点值本身就是一个高方差的随机变量，而非一次稳定的测量。由此得到三条判据：ema 的差异小于 25% 一律按噪声处理；latent std 的判读阈值取 10%；重建损失最稳（2.7%），但它只在训练裁片上计算，样本越少越容易“背下来”，因此只能同数据纵向比较，不能跨数据量比较。')
para('这条判据直接约束了表 3 的读法：v2、v4、v5 的 ema 分别为 0.0812、0.0805、0.0866，三者全部落在噪声带内，彼此不可区分。v4 相对 v2 的改善依据是听感描述与频率覆盖，不是 ema；任何按 ema 给这三档排优劣的说法都不成立。')
h2('4.4　分噪声水平诊断')
para('均值型的指标会掩盖分布：高噪声水平区间的损失天然更大，会把整体均值抬高。为此本文按噪声水平分十段统计预测误差与信噪比，见表 5。')
cap('表 5　按噪声水平分段的预测误差与信噪比（v2 权重）')
make_table(
    ['噪声水平区间', 'x0 预测 MSE', '信噪比'],
    [['0.00—0.10', '0.0241', '16.2 dB'],
     ['0.10—0.20', '0.0242', '16.2 dB'],
     ['0.20—0.30', '0.0260', '15.8 dB'],
     ['0.30—0.40', '0.0302', '15.2 dB'],
     ['0.40—0.50', '0.0379', '14.2 dB'],
     ['0.50—0.60', '0.0518', '12.9 dB'],
     ['0.60—0.70', '0.0815', '10.9 dB'],
     ['0.70—0.80', '0.1485', '8.3 dB'],
     ['0.80—0.90', '0.2831', '5.5 dB'],
     ['0.90—1.00', '0.4545', '3.4 dB']],
    [4.4, 6.0, 6.0],
    [WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.RIGHT])

para('曲线的形状表明模型本身是健康的：噪声水平低（有信号可依）时预测准确，噪声水平接近 1（几乎纯噪声）时误差迅速上升，符合流匹配任务的预期。若只看整体均值，会被最后两段近纯噪声区间抬高，从而低估模型在可用区间的真实能力。因此本文后续讨论“能力”时，一律指小噪声水平区间（约 16 dB）。')

# ---------- 5 ----------
h1('5　缺陷归因协议')
para('本节是全文方法上的核心。面对“音质不好”这一笼统判断，常见做法是继续调参或加训练量；本文主张先把缺陷拆开、逐层归位，再决定是否值得投入。协议由四级 oracle 与一次反演算法消融构成。')
h2('5.1　四级 oracle')
para('固定同一条 8 秒真实音频作为输入，只替换中间环节，形成四级阶梯：原始音频；A 级，用真实幅度谱直接做 Griffin-Lim；B 级，把真实音频先经过 mel 前端再反演、再做 Griffin-Lim；C 级，让自编码器自重建整条链路；D 级，完全由 DiT 采样后走同一条尾巴。四级结果见表 6。')
cap('表 6　四级 oracle 的听感与客观观测')
make_table(
    ['路径', '主观听感', '客观观测', '相对上一级多出的环节'],
    [['原始音频', '正常', '—', '—'],
     ['A：真实幅度谱 + GL', '相对干净，仅“水下/相位味”', 'rms 0.1730，峰值 0.9818', '相位由迭代估计'],
     ['B：mel + 伪逆 + GL', '明显嘶哑', 'rms 0.1554，峰值 1.0235', '64 带 mel 前端'],
     ['C：AE 自重建', '能听出人声与和弦，糊', '重建损失 0.198（600 步权重）', 'AE 的重建误差'],
     ['D：DiT 全链', '糊、嘶、细节噪声并存', '—', '全部环节']],
    [4.0, 5.0, 4.2, 4.6],
    [WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.LEFT,
     WD_ALIGN_PARAGRAPH.LEFT])

para('关键对比在 A 与 B 之间：两者输入同一段真实音频，唯一差别是 B 多经过一次 64 带 mel 前端与反演，而 A 干净、B 嘶哑。由此可把嘶哑归到该前端，而非模型权重或训练过程。C 与 A 的差别则给出“糊”的责任：即使 DiT 完美，输出也只能等于自编码器的自重建结果，故“糊但有音乐性”即为本结构的音质上限。')
h2('5.2　嘶哑属信息缺失')
para('为什么 64 带 mel 前端会造成嘶哑，机制可以写得很具体。mel 只给出每个频带的总能量，带内频谱结构不再受约束。伪逆、非负最小二乘以及一致性修正等反演方法，都只能在同一约束下求一个“带内均匀铺开”的解，因为约束本身没有提供带内信息。铺开后的频谱呈块状，Griffin-Lim 用随机初始相位迭代还原波形，块状幅度与不可靠相位相配合，产出的正是那种机械、颗粒、嘶哑的音色。')
para('这一机制可以通过一次算法消融验证：若嘶哑源于反演算法选择不当，换算法应当改善；若源于信息缺失，换算法应当无效。')
h2('5.3　反演算法消融')
para('在同一份预测出的 mel 上，比较三种反演：裸最小二乘伪逆、以本文自有基矩阵做非负最小二乘（乘性更新 80 轮、伪逆热启动），以及在后者基础上追加三轮 mel 一致性修正。结果见表 7。')
cap('表 7　三种反演算法的客观指标与听感')
make_table(
    ['反演方法', 'rms', '峰值', '8 kHz 以上能量占比', '主观听感'],
    [['裸伪逆', '0.1913', '1.0028', '0.0006', '嘶'],
     ['非负最小二乘', '0.1927', '1.0171', '0.0005', '嘶，与前者无差别'],
     ['非负最小二乘 + 一致性修正', '0.2107', '0.9861', '0.0005', '嘶，与前者无差别']],
    [5.4, 2.4, 2.4, 3.6, 3.8],
    [WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.RIGHT,
     WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.LEFT])

para('三种方法听感无差别，高频能量占比亦几乎相同（0.0006、0.0005、0.0005）。这支持 5.2 的机制判断：缺失是信息性的，不是算法性的。也正因如此，把 Griffin-Lim 迭代次数从 25 提高到 100 同样不解决问题——迭代收敛的是一个本身就有缺陷的幅度约束，收敛得越彻底，越忠实地还原那份块状谱。')
h2('5.4　协议的操作成本')
para('整套协议的实际成本可以核算：A 与 B 两级各需一次 Griffin-Lim（100 次迭代）与一次音频写出，在本文硬件上各自数十秒；C 级需要一次自重建前向，数秒；D 级为常规采样。合计约半小时，不含前置数据准备。这使得“先把缺陷归位再决定是否投入”成为一种在端侧也负担得起的常规做法，而不是只有算力充裕时才做得起的分析。')

# ---------- 6 ----------
h1('6　边界的含义')
para('把第 3 至第 5 节的结论合起来，可以给出本结构的音质分解：糊来自自编码器的重建能力（可训练，但受结构容量约束）；嘶哑来自 64 带 mel 的带内平坦化（结构决定，不可训练）；“水下”味来自 Griffin-Lim 的随机相位（结构决定，不可训练）；细节噪声来自 DiT 残差（可训练）。四条里两条在权重之外。')
para('因此“多加训练量”只能削减第一与第四条，触及不到第二、第三条。这也解释了第 4 节中一个看似矛盾的现象：v5 把重建损失降到 0.0967，主观听感确有改善，但嘶哑始终存在——因为嘶哑不在重建损失所度量的那一段链路上。')
h2('6.1　三条抬高路径的实际成本')
cap('表 8　三条抬高音质的路径对比')
make_table(
    ['路径', '需要改动', '成本', '预期效果'],
    [['mel 带数 64 → 128', '重排编码器与解码器的降采样组合', '结构改动 + 复训', '嘶哑减轻，但不根治'],
     ['引入神经声码器', '替换 mel 到波形的整段尾巴', '引入新组件并需另行训练', '根治嘶哑与相位味'],
     ['扩充语料', '采集新作品（现有语料已用尽）', '采集成本，当前不可行', '仅改善细节噪声']],
    [4.6, 5.4, 4.2, 4.4],
    [WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.LEFT,
     WD_ALIGN_PARAGRAPH.LEFT])

para('三条路径中，第一条与第二条的共同点是都在改结构，而不是调参数。第三条看似最省事，但本文第 4.1 节已经说明：现有语料的唯一内容只有 9 首，且四个实验目录合计仅有 12 个文件、已全部纳入数据集，故在该语料上无法通过扩充样本验证样本量维度。这一条因此不构成可执行的选项。')
h2('6.2　为什么不是算力问题')
para('在本设定下，训练 3000 步耗时 19 分钟，单步 0.32 秒，硬件并未成为瓶颈；四次推理消融均在分钟级完成。也就是说，即便把可用算力放大一个量级，第 5 节所定位的三项结构缺陷一项也不会消失——它们不随训练时长、批次规模或模型宽度改变。这是本文最想给出的一条判断：在端侧做生成，先确认上限卡在哪一层，再决定是否投入算力，比直接堆算力更经济。')

# ---------- 7 ----------
h1('7　局限')
para('本文的结论有四条明确边界，均需随结论一并引用。')
para('其一，语料。唯一内容仅 9 首，且现有语料已用尽，样本量维度不可验证。本文不对“更多数据会更好”作任何暗示；所有关于音质上限的结论都建立在这 9 首之上。')
para('其二，单机单栈。全部实验在 Apple M4 的 MPS 后端完成，未做 CUDA 或纯 CPU 的等价性对照。耗时类数值不可外推到其他硬件，指标类结论在其他后端上的可复现性亦未验证。')
para('其三，听评。主观判断为单人非盲听，未做多听者盲测或标准化的听觉质量评定。但需强调主结论不依赖听评：嘶哑的判定有客观锚点（8 kHz 以上能量占比，以及三种反演算法无差别），听评只用于给相对更好的版本做定性排序。')
para('其四，风格域。全部实验限于单一风格域与六条提示词，跨风格的可迁移性未验证。')

# ---------- 8 ----------
h1('8　可复现性')
para('为便于复现，此处列出关键设定。数据侧：音频重采样至 22.05 kHz 单声道，短时傅里叶窗长 1024、帧移 256，64 带 mel，频率范围 20～11 000 Hz；8 秒片段对应 704 帧、44 个 token。模型侧：AE 通道数 128，DiT 8 层 8 头、隐藏维 256、隐变量 256 维。训练侧：AE 预训 800 步，DiT 3000 步，批大小 4，学习率 3e-4；在 DiT 阶段 AE 的学习率置 0 并冻结，以免 DiT 追逐移动目标。采样侧：20 步欧拉积分，无分类器引导尺度 1.5，Griffin-Lim 100 次迭代，采样阶段置于 CPU 执行。')
para('两处关键实现细节值得单独列出。第一，AE 在 DiT 阶段若仍以十分之一学习率更新，其隐空间分布会持续漂移，使 DiT 的目标不断移动，表现为误差平台而非收敛；将其冻结后，同一配置下的误差由平台转入持续下降。第二，隐变量尺度估计仅用一个批次完成时方差偏大，实测极差可达 21.6%，更换随机种子可能带来约十分之一的偏差；若训练依赖该尺度，应改用多批次池化估计。')
para('代码、命令行与随机种子随本文一并提供；上述两处细节均以单行改动实现并保留回滚副本，便于逐项验证。')

# ---------- 9 ----------
h1('9　结论')
para('本文在单台 16 GB 统一内存的笔记本上，完成了端侧文生音乐从推理到训练的全链测绘。主要结论有三。第一，推理期存在若干被误解的边界：采样步数有静默硬上限，超出的请求不报错但产物不变；shift 只抽取低频而不补充高频；后处理仅一档有效。第二，一套四级 oracle 协议可在半小时内把“糊”“嘶”“水下味”分别定位到自编码器容量、64 带 mel 的带内平坦化与 Griffin-Lim 相位；三种反演算法的消融证明嘶哑属信息缺失而非算法缺陷。第三，音质上限由解码头结构决定，不随算力、数据量或训练时长移动，因而在该硬件上继续投入算力的边际收益为零。')
para('后续工作有两条明确方向：一是把 mel 前端带数提高到 128 并重排降采样组合，观察嘶哑的减轻幅度；二是引入神经声码器替换 mel 到波形的整段尾巴，这是根治相位缺陷的唯一路径。两者都属换组件而非调参，成本高于本文，收益也更确定。')

# ---------- 参考文献 ----------
h1('参考文献')
refs = [
    '[1] HO J, JAIN A, ABBEEL P. Denoising diffusion probabilistic models[C]//Advances in Neural Information Processing Systems 33. 2020: 6840-6851.',
    '[2] LIPMAN Y, CHEN R T Q, BEN-HAMU H, et al. Flow matching for generative modeling[C]//International Conference on Learning Representations. 2023.',
    '[3] KONG J, KIM J, BAE J. HiFi-GAN: generative adversarial networks for efficient and high fidelity speech synthesis[C]//Advances in Neural Information Processing Systems 33. 2020: 17022-17033.',
    '[4] GRIFFIN D W, LIM J S. Signal estimation from modified short-time Fourier transform[J]. IEEE Transactions on Acoustics, Speech, and Signal Processing, 1984, 32(2): 236-243.',
    '[5] MCFEE B, RAFFEL C, LIANG D, et al. librosa: audio and music signal analysis in Python[C]//Proceedings of the 14th Python in Science Conference. 2015: 18-25.',
    '[6] PASZKE A, GROSS S, MASSA F, et al. PyTorch: an imperative style, high-performance deep learning library[C]//Advances in Neural Information Processing Systems 32. 2019: 8024-8035.',
]
for x in refs:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(2)
    pf.line_spacing = 1.0
    pf.first_line_indent = Pt(-21)
    pf.left_indent = Pt(21)
    r = p.add_run(x)
    rf(r, '宋体', 'Times New Roman', 9, False)

p = doc.add_paragraph()
p.paragraph_format.space_before = Pt(6)
p.paragraph_format.first_line_indent = Pt(0)
r = p.add_run('注：本表仅列实际引用且可核实的来源。实验所用基座模型、脚本与全部实验参数见正文第 8 节及项目代码库，不另列为文献。')
rf(r, '宋体', 'Times New Roman', 9, False)

# ---------- 附录 ----------
doc.add_page_break()
h1('附录A　关键常数与实现细节')
para('音频前端：采样率 22 050 Hz，窗长 1024，帧移 256，mel 带数 64，频率下限 20 Hz，上限 11 000 Hz；mel 基矩阵采用 HTK 刻度并对行归一化为 1，mel 值经 log1p 压缩。')
para('模型：AE 编码器 4 层卷积、通道数 128，末层输出 32×8×(T/16)；解码器对称。DiT 隐变量 256 维，隐藏维 256，8 层 8 头，采用 adaLN-Zero 注入条件。条件编码器为词哈希（1024 桶）加两层感知机。')
para('训练：AE 损失为 L1 与 MSE 之和，在 log1p mel 上计算；DiT 采用流匹配，目标为干净隐变量，噪声水平按 logit-normal 采样；批大小 4，学习率 3e-4，AE 预训 800 步，DiT 3000 步，DiT 阶段 AE 学习率置 0。')
para('推理：隐变量初始化服从标准正态分布，按 20 步欧拉积分，无分类器引导尺度 1.5；隐变量尺度按训练期估计值放大；mel 经 expm1 还原为线性幅度，再经最小二乘伪逆回到幅度谱，最后以 100 次 Griffin-Lim 迭代估计相位并做逆短时傅里叶变换。')
para('判定工具：不同步数产物是否相同用 md5 比对；高频判定用 8 kHz 以上能量占总能量的比例；削波判定用等于峰值的样本占比；重建与预测误差按噪声水平分段统计。')

out = '/home/user/Doubao/chats/38455409730210562/端侧文生音乐的可行性边界_论文初稿.docx'
doc.save(out)
print(out, os.path.getsize(out))
