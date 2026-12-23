"""选品报告导出：Markdown 与 PDF 均附带路由、工具调用和容错追溯。"""

from __future__ import annotations

from io import BytesIO
from xml.sax.saxutils import escape

from app import industry
from app.agent.state import AgentState


def build_markdown(state: AgentState) -> str:
    report = state.artifacts.get("report") or {}
    lines = [
        report.get("report_md") or "# 选品分析报告\n\n暂无可展示内容",
        "",
        "---",
        "",
        "## 执行追溯",
        "",
        f"- 会话 ID：{state.session_id}",
        f"- 入口路由：{state.route_label or state.route or '-'}",
        f"- 路由原因：{state.route_reason or '-'}",
        f"- 运行状态：{state.status}",
        "",
        "| 时间 | 类型 | 工具 | 状态 | 摘要 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for event in state.trace:
        if event.type not in {"route", "tool_end", "fallback", "final"}:
            continue
        if event.type == "tool_end":
            status = "成功" if event.ok else "失败"
        else:
            status = "-"
        summary = (event.summary or "").replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {event.timestamp} | {event.type} | {event.tool_name or '-'} | {status} | {summary} |"
        )
    return "\n".join(lines) + "\n"


def build_pdf(state: AgentState) -> bytes:
    """使用 ReportLab CID 中文字体生成可下载 PDF，无需系统字体文件。"""
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"选品分析报告-{state.session_id}",
        author=industry.current_pack().get("name", "电商商品运营") + "选品分析智能体",
    )
    base = ParagraphStyle(
        "ChineseBody",
        fontName="STSong-Light",
        fontSize=10,
        leading=16,
        alignment=TA_LEFT,
        wordWrap="CJK",
        spaceAfter=4,
    )
    title = ParagraphStyle("ChineseTitle", parent=base, fontSize=18, leading=26, spaceAfter=12)
    heading = ParagraphStyle("ChineseHeading", parent=base, fontSize=14, leading=21, spaceBefore=8)
    small = ParagraphStyle("ChineseSmall", parent=base, fontSize=8, leading=12, textColor="#555555")

    story = []
    for raw_line in build_markdown(state).splitlines():
        line = raw_line.rstrip()
        if not line:
            story.append(Spacer(1, 3 * mm))
            continue
        if line.startswith("# "):
            story.append(Paragraph(escape(line[2:]), title))
        elif line.startswith("## "):
            story.append(Paragraph(escape(line[3:]), heading))
        elif line.startswith("### "):
            story.append(Paragraph(escape(line[4:]), heading))
        elif line.startswith("|"):
            story.append(Paragraph(escape(line), small))
        else:
            story.append(Paragraph(escape(line), base))
    doc.build(story)
    return buffer.getvalue()


__all__ = ["build_markdown", "build_pdf"]
