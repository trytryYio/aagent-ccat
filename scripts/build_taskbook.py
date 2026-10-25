# -*- coding: utf-8 -*-
"""生成《广东东软学院本科毕业论文（设计、作品）任务书》填写稿。

用法：
    python scripts/build_taskbook.py <模板.docx> <输出.docx>

参考文献：中文为主（中文 7 篇 : 英文 3 篇），全部逐条核实（期刊官网 / arXiv / PMLR 原文页），
作者、年卷期页可查证；英文只保留 RAG、CLIP、BGE-M3 这类课题必须引用的原始方法论文。
"""

from __future__ import annotations

import copy
import sys

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

FONT_CN = "宋体"
FONT_SIZE = Pt(12)          # 小四
LINE_SPACING = 1.5
FIRST_LINE_INDENT = Pt(24)  # 小四字号下 2 字符

# ---------------------------------------------------------------- 填写内容

TITLE = "基于 LangGraph 的多模态 RAG 电商导购 Agent 的设计与实现"

# 学生基本信息（按导师/教务要求填写）
STUDENT_NAME = "欧阳源"
STUDENT_ID = "25215150425"
MAJOR = "软件工程"
CLASS_NAME = "25软件工程专升本4班"
ADVISOR = "蒋洁"

EXPECTED_RESULTS = [
    "基于 LangGraph 的多模态 RAG 电商导购 Agent 及毕业设计论文。",
    "系统部分包含：FastAPI 后端服务、Vue 3 网页端和 Android 拍照识图客户端；"
    "支持图片或文字输入，返回相似商品卡片与带引用的文字推荐，文字边生成边显示；"
    "内含商品数据采集与清洗脚本、CLIP 与 BGE-M3 双向量索引（Qdrant）、"
    "LangGraph 流程编排、四层记忆以及 SSE 流式交互。",
    "论文部分包含：毕业论文正文（不少于 10000 字），以及开题报告、接口说明和部署说明等配套材料。",
    "配套测试材料：单元测试代码一套和压测脚本（用于论文第 6 章系统测试与评估）。",
]

# 正文引用角标与 REFERENCES 序号严格对应：
# [1][2] RAG 综述  [3] 智能问答  [4] 多模态检索  [5] RAG 推荐
# [6] 大模型推荐  [7] 向量数据库 ANNS  [8] RAG 原始论文
# [9] CLIP  [10] BGE-M3
MAIN_CONTENT = [
    "（1）项目背景。运动鞋服的系列名和中底科技名称比较专业，比如“䨻”“飞电”“驭帅”，"
    "很多鞋外观差别很小，用户拍了一张照片却说不出型号；想用文字描述需求，"
    "又常常是“500 元以内、宽脚、缓震好”这种几个条件叠在一起的说法。"
    "电商平台现有的搜索主要靠关键词匹配，图片搜不出来，复合条件也不好表达。"
    "大语言模型能对话，但它不知道具体商品的信息，回答容易编造，"
    "检索增强生成（RAG）通过先检索外部知识再生成回答来缓解这一问题[1,2,8]。"
    "本课题想解决的就是这个问题：让系统既能看懂用户拍的鞋，又能根据商品真实信息给出推荐。",

    "（2）工作内容。本课题以运动鞋服电商为具体场景，做一个多模态 RAG 导购 Agent，范围控制在这几块："
    "一、数据与检索。用 Playwright 采集商品图文，清洗后建立商品库；"
    "图片用 CLIP 转成 512 维向量[9]，文字用 BGE-M3 转成 1024 维向量[10]，"
    "存入 Qdrant 的两个向量空间，其底层依赖近似最近邻搜索[7]；"
    "检索时两路结果做多模态融合排序[4]，再经过一层精排和过滤。"
    "二、流程编排。用 LangGraph 的状态图把意图识别、查询改写、槽位提取、多模态检索、"
    "置信度判断、澄清追问、生成回答、反思检查这些步骤串起来，每一步是一个节点，"
    "整体沿用智能问答系统的常见组织方式[3]。"
    "三、四层记忆。用状态对象保存单次请求的信息（工作记忆），用 Redis 保存会话历史（情景记忆），"
    "从历史里提取预算、品类等偏好存成用户画像（语义记忆），图片和文本向量作为感知记忆。"
    "四、交互。后端通过 SSE 把检索进度、商品卡片、引用片段和生成的文字分批推给前端，"
    "网页端和 Android 端按同一套事件格式对接。",

    "（3）预期效果。同款识别这类问题，目标是 Top-1 能基本命中；"
    "近似替代和知识问答更难，命中率会明显低一些，论文里会如实给出实测数值。"
    "响应时间希望控制在 2 秒到 3 秒，其中检索置信度高的时候跳过精排，能省下几百毫秒。"
    "回答里的推荐理由都要能对应到具体商品和知识片段，不能凭空生成，"
    "这也是 RAG 类系统在推荐与导购场景中的主要价值[5,6]。"
    "另外会做一套固定的测试集，方便后面调参时对比效果。",
]

BASIC_REQUIREMENTS = [
    "1. 对本课题的要求：先熟悉运动鞋服电商的基本业务流程，弄清楚用户会怎么用这个系统；"
    "学会用 Python 写异步服务，掌握 FastAPI 的基本用法；"
    "学会用 LangGraph 和 LangChain 搭流程，理解状态图、节点和条件分支；"
    "会用 CLIP、BGE-M3 这类开源模型做向量化，会用 Qdrant 做向量检索和过滤；"
    "按软件工程的流程走完需求分析、设计、编码、测试和部署，每一步留下文档；"
    "按时提交开题报告、中期材料、论文和答辩材料。",

    "2. 本课题是实践性选题，具体安排是：商品数据自己采集、清洗和入库，"
    "数据来源为公开可访问的商品页面，不爬取需要登录或明确禁止抓取的内容；"
    "自己整理一套测试问题，覆盖同款、近似替代、知识问答三类；"
    "测出命中率和响应时间，和不同检索方式的版本做对比；"
    "系统要能用 Docker 部署起来并现场演示。这些工作也适用于其他垂直品类的导购场景。",

    "学生所呈交的毕业论文（设计、作品），应是学生本人在指导老师的指导下，独立进行的设计（研究）"
    "工作及取得的成果，论文中引用他人的文献、数据、图件、资料均已明确标注出，"
    "论文中的结论和结果为学生本人独立完成，不包含他人已经发表或撰写的作品及成果。"
    "对本研究作出贡献的个人和集体，均应在论文中作明确的说明。",

    "学生所使用人工智能工具均符合学校规定，未在禁用环节使用。所有内容均经学生本人审核、修改与验证，"
    "确保内容的真实性、准确性和合规性，相关辅助内容已在文中适当标注，确认符合学术要求和原创性标准。",

    "学生应加强与老师的沟通，在规定时间内按要求完成各个阶段材料的撰写、提交和归档工作。",

    "毕业论文应根据《广东东软学院本科毕业论文（设计、作品）工作手册（2026版）》的要求及论文参考格式"
    "进行撰写。论文正文不得少于 10000 字，通过论文查重检测（文字复制比小于 30%）。"
    "论文中引用上述参考文献时，须在正文相应位置标注引用角标（如[1]、[2]），"
    "角标编号与文末参考文献表一一对应，确保引用规范、格式统一。",
]

WORK_SCHEDULE = [
    "秋第1-14教学周：查阅检索增强生成、多模态检索和大模型应用方面的文献，"
    "了解运动鞋服电商导购的流程，确定系统要做的功能和用到的技术，完成开题报告。",

    "秋第8-15教学周：做数据部分。采集商品信息和图片，清洗去重后整理成商品表；"
    "完成 CLIP 和 BGE-M3 的向量化，把数据导入 Qdrant，建立图片和文本两个索引。",

    "秋第16教学周-春第3教学周：做系统主体。用 LangGraph 把各个环节的节点写好并连成流程，"
    "实现混合检索、置信度判断和澄清追问；实现 SSE 流式输出，完成网页端和 Android 端的对接。",

    "春第4-5教学周：测试和调优。补充单元测试和接口测试，用测试集跑出命中率和耗时数据，"
    "和不同检索方案做对比；根据结果调整阈值和排序策略；完成 Docker 部署并做并发压测。",

    "秋第15-16教学周：参加学院的中期检查，提交中期材料，把发现的问题记下来及时处理。",

    "秋第17教学周-春第6教学周：在老师指导下完成论文定稿，按时上传系统；"
    "配合完成查重，查重率符合学校要求。",

    "春第7-11教学周：准备答辩材料，整理系统演示内容和演示环境，按流程参加答辩。",

    "春第11-15教学周：论文符合要求的，配合参加教务部组织的优秀论文评选。",

    "春第15-17教学周：按系部要求做好材料存档和工作总结。",

    "在后续阶段，积极配合校、学院两级督导和校外专家抽查学生论文的工作。",
]

# 全部条目均已核实：作者、期刊、年卷期页可查证（期刊官网原文页）
# 中文为主：中文 7 篇 : 英文 3 篇，英文只保留课题必须引用的原始方法论文
REFERENCES = [
    "［1］刘雪颖, 云静, 李博, 等. 基于大型语言模型的检索增强生成综述[J]. 计算机工程与应用, "
    "2025, 61(13): 1-25.",
    "［2］王星臣, 田夫蓉, 孙琼巍, 等. 检索增强生成的概念、核心技术与面临挑战的综述[J]. 计算机应用, "
    "2025. DOI: 10.11772/j.issn.1001-9081.2024121793.",
    "［3］任海玉, 刘建平, 王健, 等. 基于大语言模型的智能问答系统研究综述[J]. 计算机工程与应用, "
    "2025, 61(7): 1-24.",
    "［4］金涛, 金冉, 侯腾达, 等. 多模态检索研究综述[J]. 计算机工程与应用, 2024, 60(5): 62-75.",
    "［5］吴国栋, 谢东辰, 黄雯婧, 等. 检索增强生成推荐及其研究进展[J]. 智能系统学报, "
    "2026, 21(3): 577-597.",
    "［6］谢广明, 白彦冰, 吴子昂, 等. 基于大语言模型的推荐系统综述[J]. 智能系统学报, "
    "2025, 20(6): 1520-1533.",
    "［7］宋子文, 王斌, 张喜瑞, 等. 向量数据库中近似最近邻搜索关键技术综述[J]. 软件学报, "
    "2026, 37(3): 971-1005.",
    "［8］Lewis P, Perez E, Piktus A, et al. Retrieval-Augmented Generation for Knowledge-Intensive "
    "NLP Tasks[C]//Advances in Neural Information Processing Systems (NeurIPS), 2020: 9459-9474.",
    "［9］Radford A, Kim J W, Hallacy C, et al. Learning Transferable Visual Models From Natural "
    "Language Supervision[C]//Proceedings of the 38th International Conference on Machine Learning "
    "(ICML), PMLR, 2021, 139: 8748-8763.",
    "［10］Chen J, Xiao S, Zhang P, et al. BGE M3-Embedding: Multi-Lingual, Multi-Functionality, "
    "Multi-Granularity Text Embeddings Through Self-Knowledge Distillation[J]. arXiv preprint "
    "arXiv:2402.03216, 2024.",
]


# ---------------------------------------------------------------- 排版工具

def _style_runs(cell, first_bold: bool = False) -> None:
    """统一设置单元格内所有段落格式为宋体小四、1.5 倍行距、首行缩进 2 字符。"""
    for idx, para in enumerate(cell.paragraphs):
        pf = para.paragraph_format
        pf.line_spacing = LINE_SPACING
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        if idx == 0 and first_bold and para.text.strip().endswith(("内容", "要求", "安排", "文献", "成果物")):
            # 小标题行：不缩进、加粗
            pf.first_line_indent = Pt(0)
            para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        else:
            pf.first_line_indent = FIRST_LINE_INDENT
            para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        for run in para.runs:
            run.font.name = FONT_CN
            run.font.size = FONT_SIZE
            run.font.color.rgb = None
            rpr = run._element.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                rfonts = rpr.makeelement(qn("w:rFonts"), {})
                rpr.insert(0, rfonts)
            rfonts.set(qn("w:eastAsia"), FONT_CN)
            rfonts.set(qn("w:ascii"), FONT_CN)
            rfonts.set(qn("w:hAnsi"), FONT_CN)


def _new_para(cell, template_para, text: str, bold: bool = False):
    """在单元格末尾追加一个段落，复制模板段落的段落属性以保留缩进/行距。"""
    new_p = copy.deepcopy(template_para._p)
    # 清空原段落里的 run
    for child in list(new_p):
        if child.tag == qn("w:r") or child.tag == qn("w:hyperlink") or child.tag == qn("w:bookmarkStart"):
            new_p.remove(child)
    cell._tc.append(new_p)
    para = cell.paragraphs[-1]
    run = para.add_run(text)
    run.bold = bold
    return para


def _clear_body(cell, keep_headings: int, template_index: int = 1):
    """删除单元格中 keep_headings 之后的所有段落（保留小标题与红字说明段用于取格式）。"""
    paras = cell.paragraphs
    # 保留第一个段落（小标题）与模板段落
    template_p = paras[template_index]._p
    for p in paras[keep_headings:]:
        if p._p is template_p:
            continue
        p._p.getparent().remove(p._p)
    return cell.paragraphs[template_index]


def _set_distinct_cells_text(table, row_idx: int, col_idx: int, lines: list[str],
                             title: str | None = None) -> None:
    """把一行中合并后的一个大单元格重写为 title + 多段落正文。"""
    cell = table.rows[row_idx].cells[col_idx]
    template = cell.paragraphs[1] if len(cell.paragraphs) > 1 else cell.paragraphs[0]
    template_p = copy.deepcopy(template._p)

    # 清空整个单元格，重建成 title + 正文
    tc = cell._tc
    for child in list(tc):
        if child.tag != qn("w:tcPr"):
            tc.remove(child)

    title_para = cell.add_paragraph()
    if title:
        r = title_para.add_run(title)
        r.bold = True

    for line in lines:
        p = cell.add_paragraph()
        p.add_run(line)

    # 套格式
    for idx, para in enumerate(cell.paragraphs):
        pf = para.paragraph_format
        pf.line_spacing = LINE_SPACING
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        if idx == 0:
            pf.first_line_indent = Pt(0)
            para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        else:
            pf.first_line_indent = FIRST_LINE_INDENT
            para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        for run in para.runs:
            run.font.name = FONT_CN
            run.font.size = FONT_SIZE
            rpr = run._element.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                rfonts = rpr.makeelement(qn("w:rFonts"), {})
                rpr.insert(0, rfonts)
            rfonts.set(qn("w:eastAsia"), FONT_CN)
            rfonts.set(qn("w:ascii"), FONT_CN)
            rfonts.set(qn("w:hAnsi"), FONT_CN)


def _set_simple_cell_text(cell, lines: list[str], align=WD_ALIGN_PARAGRAPH.CENTER) -> None:
    """填空型单元格：清空后写入，居中，宋体小四。"""
    tc = cell._tc
    for child in list(tc):
        if child.tag != qn("w:tcPr"):
            tc.remove(child)
    for line in lines:
        p = cell.add_paragraph()
        p.add_run(line)
    for para in cell.paragraphs:
        para.alignment = align
        pf = para.paragraph_format
        pf.line_spacing = LINE_SPACING
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        for run in para.runs:
            run.font.name = FONT_CN
            run.font.size = FONT_SIZE
            rpr = run._element.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                rfonts = rpr.makeelement(qn("w:rFonts"), {})
                rpr.insert(0, rfonts)
            rfonts.set(qn("w:eastAsia"), FONT_CN)
            rfonts.set(qn("w:ascii"), FONT_CN)
            rfonts.set(qn("w:hAnsi"), FONT_CN)


def _mark_choice(cell, keyword: str) -> None:
    """只把包含 keyword 的那一个“名称（）”括号填成“名称（√）”。

    同一行常有两个选项（如“毕业设计（）  毕业论文（）”），不能整行 replace。
    """
    done = False
    for para in cell.paragraphs:
        if done or keyword not in para.text:
            continue
        # 只在 keyword 之后出现的第一个“（）”上打勾，避免命中前面的选项
        idx = para.text.index(keyword) + len(keyword)
        for run in para.runs:
            pos = run.text.find("（）")
            if pos == -1:
                idx -= len(run.text)
                continue
            if idx - len(run.text) > 0:
                idx -= len(run.text)
                continue
            run.text = run.text.replace("（）", "（√）", 1)
            done = True
            break
        if not done:
            # 括号被拆在多个 run 里：合并后重写整段
            new_text = para.text[:idx] + para.text[idx:].replace("（）", "（√）", 1)
            for run in para.runs[1:]:
                run.text = ""
            para.runs[0].text = new_text
            done = True


# ---------------------------------------------------------------- 主流程

def build(template_path: str, out_path: str) -> None:
    doc = docx.Document(template_path)
    table = doc.tables[0]

    # --- 基本信息（学院已预填计算机学院）---
    _set_simple_cell_text(table.rows[0].cells[3], [MAJOR])         # 专业
    _set_simple_cell_text(table.rows[0].cells[6], [CLASS_NAME])    # 班级
    _set_simple_cell_text(table.rows[1].cells[1], [STUDENT_ID])    # 学生学号
    # 学号 11 位，单元格偏窄会折行，单独缩到小五让它在一行内显示
    for run in table.rows[1].cells[1].paragraphs[0].runs:
        run.font.size = Pt(9)
    _set_simple_cell_text(table.rows[1].cells[3], [STUDENT_NAME])  # 学生姓名
    _set_simple_cell_text(table.rows[1].cells[6], [ADVISOR])       # 指导教师

    # --- 选题 ---
    _set_simple_cell_text(table.rows[2].cells[1], [TITLE], align=WD_ALIGN_PARAGRAPH.CENTER)

    # --- 选题类型 / 选题性质 / 选题来源（来源：非立项）---
    _mark_choice(table.rows[3].cells[1], "毕业设计")
    _mark_choice(table.rows[4].cells[1], "实践性课题")
    _mark_choice(table.rows[5].cells[4], "非立项")

    # --- 预期成果物 ---
    cell = table.rows[6].cells[1]
    _set_simple_cell_text(cell, EXPECTED_RESULTS, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    for para in cell.paragraphs:
        para.paragraph_format.first_line_indent = Pt(0)
        para.paragraph_format.line_spacing = LINE_SPACING

    # --- 一、主要内容（第 7 行，七个单元格合并为一格）---
    _set_distinct_cells_text(table, 7, 0, MAIN_CONTENT, title="一、主要内容")

    # --- 二、基本要求 ---
    _set_distinct_cells_text(table, 8, 0, BASIC_REQUIREMENTS, title="二、基本要求")

    # --- 三、工作进度安排 ---
    _set_distinct_cells_text(table, 9, 0, WORK_SCHEDULE, title="三、工作进度安排")

    # --- 四、应收集的资料及主要参考文献 ---
    _set_distinct_cells_text(table, 10, 0, REFERENCES, title="四、应收集的资料及主要参考文献")

    # --- 落款：清空签名日期，留给本人手填 ---
    for para in doc.paragraphs:
        if para.text.strip().startswith("任务下达日期"):
            for run in para.runs:
                run.text = ""

    doc.save(out_path)
    print(f"saved: {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    build(sys.argv[1], sys.argv[2])
