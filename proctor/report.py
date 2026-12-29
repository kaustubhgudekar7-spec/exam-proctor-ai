"""PDF session report (ReportLab)."""
import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .event_engine import EVENT_TYPES

LIMITATIONS = [
    "Events are observable conditions flagged by software. They are not proof of cheating or misconduct.",
    "A human reviewer must interpret every event in context. This report gives no pass/fail verdict.",
    "Head orientation is a 2-D landmark approximation. Eye gaze is not tracked.",
    "Phone detection uses a general-purpose lightweight model and can miss phones or mistake other objects.",
    "Lighting, camera position, occlusion, glasses, masks and hardware speed affect detection.",
    "Absence of events does not show that nothing happened.",
    "No facial recognition, identity matching or emotion inference is performed. No video or images are saved.",
]


def clock(seconds):
    if seconds is None:
        return "-"
    seconds = int(round(seconds))
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _table(rows, widths):
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c2cf")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f9")]),
    ]))
    return table


def build_report(session, events):
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    cell = styles["BodyText"].clone("cell", fontSize=8.5, leading=10)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            title=f"Exam session report {session['id']}")
    story = [Paragraph("Exam Proctor AI - Session Report", styles["Title"])]
    if session["mode"] == "synthetic":
        story.append(Paragraph("<b>SYNTHETIC SAMPLE DATA - not a real monitoring session.</b>", body))
    story += [Spacer(1, 4 * mm), _table([
        ["Field", "Value"],
        ["Session ID", session["id"]],
        ["Candidate label", Paragraph(escape(session["label"]) or "-", cell)],
        ["Source", session["mode"]],
        ["Status", session["status"]],
        ["Started (UTC)", session["started_at"] or "-"],
        ["Ended (UTC)", session["ended_at"] or "-"],
        ["Monitored duration", clock(session["duration_seconds"])],
        ["Frames analysed", str(session["frames_processed"])],
    ], [45 * mm, 130 * mm])]

    counts = [["Event type", "Count"]]
    counts += [[title, str(sum(e["event_type"] == code for e in events))]
               for code, title in EVENT_TYPES.items()]
    review = [["Review status", "Count"]]
    review += [[s.title(), str(sum(e["review_status"] == s for e in events))]
               for s in ("pending", "reviewed", "dismissed")]
    story += [Paragraph("Event counts", styles["Heading2"]), _table(counts, [130 * mm, 45 * mm]),
              Paragraph("Human review status", styles["Heading2"]), _table(review, [130 * mm, 45 * mm]),
              Paragraph("Timeline", styles["Heading2"])]

    if events:
        rows = [["At", "Event", "Duration", "Conf.", "Review", "Reviewer note"]]
        for e in events:
            rows.append([
                clock(e["offset_seconds"]), Paragraph(e["title"], cell), clock(e["duration_seconds"]),
                "-" if e["confidence"] is None else f"{e['confidence']:.2f}",
                e["review_status"], Paragraph(escape(e["review_note"]), cell)])
        story.append(_table(rows, [17 * mm, 55 * mm, 18 * mm, 13 * mm, 19 * mm, 53 * mm]))
    else:
        story.append(Paragraph("No events were recorded in this session.", body))

    story.append(Paragraph("Limitations", styles["Heading2"]))
    story += [Paragraph(f"- {line}", body) for line in LIMITATIONS]
    doc.build(story)
    return buffer.getvalue()
