"""PDF report creation for completed interviews."""

from __future__ import annotations

from html import escape
from io import BytesIO
from typing import Any


def _paragraph_text(value: Any) -> str:
    return escape(str(value or "")).replace("\n", "<br/>")


def build_interview_pdf(
    interview: dict, answers: list[dict], dimensions: dict[str, int]
) -> bytes:
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    navy = colors.HexColor("#102A43")
    ink = colors.HexColor("#243B53")
    muted = colors.HexColor("#627D98")
    teal = colors.HexColor("#0E7490")
    teal_light = colors.HexColor("#CFFAFE")
    coral = colors.HexColor("#F97360")
    cream = colors.HexColor("#FFF9F2")
    line = colors.HexColor("#D9E2EC")

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=22 * mm,
        bottomMargin=20 * mm,
        title=f"{interview['role']} Interview Report",
        author="InterviewPilot AI",
    )

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ReportTitle",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=24,
            leading=29,
            textColor=navy,
            alignment=TA_LEFT,
            spaceAfter=5 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="Eyebrow",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=teal,
            uppercase=True,
            spaceAfter=2 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="SectionHeading",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            textColor=navy,
            spaceBefore=5 * mm,
            spaceAfter=3 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="QuestionHeading",
            parent=styles["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=15,
            textColor=navy,
            spaceAfter=2 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="BodySmall",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=13,
            textColor=ink,
            spaceAfter=2 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="MutedSmall",
            parent=styles["BodySmall"],
            textColor=muted,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ScoreLarge",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=29,
            leading=32,
            textColor=teal,
            alignment=TA_CENTER,
        )
    )

    def page_decorations(canvas, doc) -> None:
        canvas.saveState()
        width, height = A4
        canvas.setFillColor(navy)
        canvas.rect(0, height - 8 * mm, width, 8 * mm, stroke=0, fill=1)
        canvas.setFillColor(coral)
        canvas.rect(0, height - 9 * mm, 42 * mm, 1 * mm, stroke=0, fill=1)
        canvas.setStrokeColor(line)
        canvas.line(18 * mm, 14 * mm, width - 18 * mm, 14 * mm)
        canvas.setFillColor(muted)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(18 * mm, 9 * mm, "InterviewPilot AI | Personal interview report")
        canvas.drawRightString(width - 18 * mm, 9 * mm, f"Page {doc.page}")
        canvas.restoreState()

    story = [
        Paragraph("AI INTERVIEW REPORT", styles["Eyebrow"]),
        Paragraph(_paragraph_text(interview["role"]), styles["ReportTitle"]),
    ]

    metadata = [
        ["Candidate", interview.get("candidate_name", "Candidate")],
        ["Skills", interview.get("skills", "")],
        ["Difficulty", str(interview.get("difficulty", "")).title()],
        ["Completed", interview.get("completed_display", "")],
    ]
    meta_table = Table(metadata, colWidths=[30 * mm, 118 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), cream),
                ("TEXTCOLOR", (0, 0), (0, -1), muted),
                ("TEXTCOLOR", (1, 0), (1, -1), ink),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("LEADING", (0, 0), (-1, -1), 12),
                ("GRID", (0, 0), (-1, -1), 0.4, line),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend([meta_table, Spacer(1, 6 * mm)])

    score_card = Table(
        [
            [
                Paragraph(f"{round(float(interview.get('overall_score') or 0))}/100", styles["ScoreLarge"]),
                Paragraph(
                    f"<b>{_paragraph_text(interview.get('readiness', 'Developing'))}</b><br/>"
                    f"{_paragraph_text(interview.get('summary', ''))}",
                    styles["BodySmall"],
                ),
            ]
        ],
        colWidths=[40 * mm, 108 * mm],
    )
    score_card.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), teal_light),
                ("BACKGROUND", (1, 0), (1, 0), colors.white),
                ("BOX", (0, 0), (-1, -1), 0.7, line),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story.append(score_card)

    story.append(Paragraph("Performance chart", styles["SectionHeading"]))
    chart = Drawing(420, 118)
    chart.add(Rect(0, 0, 420, 118, fillColor=cream, strokeColor=line, strokeWidth=0.5))
    labels = ["Accuracy", "Relevance", "Clarity", "Completeness"]
    bar_colors = [teal, colors.HexColor("#2563EB"), coral, colors.HexColor("#8B5CF6")]
    for index, label in enumerate(labels):
        y = 90 - index * 25
        value = int(dimensions.get(label.lower(), 0))
        chart.add(String(12, y + 3, label, fontName="Helvetica-Bold", fontSize=8, fillColor=ink))
        chart.add(Rect(100, y, 270, 10, fillColor=colors.HexColor("#E6EDF3"), strokeColor=None))
        chart.add(
            Rect(
                100,
                y,
                270 * max(0, min(100, value)) / 100,
                10,
                fillColor=bar_colors[index],
                strokeColor=None,
            )
        )
        chart.add(String(382, y + 2, f"{value}%", fontName="Helvetica-Bold", fontSize=8, fillColor=navy))
    story.append(chart)

    strengths = interview.get("strengths_list", [])
    improvements = interview.get("improvements_list", [])
    coaching_data = [
        [
            Paragraph("What worked", styles["QuestionHeading"]),
            Paragraph("What to improve next", styles["QuestionHeading"]),
        ],
        [
            Paragraph(
                "<br/>".join(f"- {_paragraph_text(item)}" for item in strengths),
                styles["BodySmall"],
            ),
            Paragraph(
                "<br/>".join(f"- {_paragraph_text(item)}" for item in improvements),
                styles["BodySmall"],
            ),
        ],
    ]
    coaching = Table(coaching_data, colWidths=[74 * mm, 74 * mm])
    coaching.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#ECFDF5")),
                ("BACKGROUND", (1, 0), (1, -1), colors.HexColor("#FFF1F2")),
                ("BOX", (0, 0), (-1, -1), 0.5, line),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, line),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.extend([Paragraph("Coaching priorities", styles["SectionHeading"]), coaching])

    story.append(Paragraph("Question-by-question feedback", styles["SectionHeading"]))
    for answer in answers:
        header = Table(
            [
                [
                    Paragraph(
                        f"Question {answer['position']} | {_paragraph_text(answer.get('competency', ''))}",
                        styles["QuestionHeading"],
                    ),
                    Paragraph(f"<b>{answer['score']}/100</b>", styles["QuestionHeading"]),
                ]
            ],
            colWidths=[125 * mm, 23 * mm],
        )
        header.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EAF6F8")),
                    ("BOX", (0, 0), (-1, -1), 0.5, line),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        block = [
            header,
            Spacer(1, 2 * mm),
            Paragraph(f"<b>Question:</b> {_paragraph_text(answer['question'])}", styles["BodySmall"]),
            Paragraph(f"<b>Your answer:</b> {_paragraph_text(answer['answer'])}", styles["BodySmall"]),
            Paragraph(f"<b>AI feedback:</b> {_paragraph_text(answer['feedback'])}", styles["BodySmall"]),
            Paragraph(f"<b>Stronger answer:</b> {_paragraph_text(answer['sample_answer'])}", styles["BodySmall"]),
            Spacer(1, 3 * mm),
        ]
        story.append(KeepTogether(block))

    document.build(story, onFirstPage=page_decorations, onLaterPages=page_decorations)
    buffer.seek(0)
    return buffer.getvalue()
