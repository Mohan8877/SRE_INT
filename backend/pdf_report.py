"""PDF generator for immutable, redacted SRE Intelligence incident reports."""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, Line, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

CHARCOAL = colors.HexColor("#1B211E")
CHARCOAL_MUTED = colors.HexColor("#4B5750")
FOREST_GREEN = colors.HexColor("#1F5B3B")
FOREST_TINT = colors.HexColor("#EFF5F1")
BORDER_GRAY = colors.HexColor("#CBD5CE")
ROW_ALT = colors.HexColor("#F8FAF8")
STATUS_OPEN = colors.HexColor("#9E2A36")
STATUS_RESOLVED = colors.HexColor("#1F5B3B")


class NumberedCanvas(canvas.Canvas):
    """Canvas that stamps 'Page X of Y' and subtle footer metadata on every page."""

    def __init__(self, *args: Any, report_label: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._report_label = report_label

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(total_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, total_pages: int) -> None:
        self.saveState()
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.6)
        self.line(0.65 * inch, 0.55 * inch, letter[0] - 0.65 * inch, 0.55 * inch)
        self.setFont("Helvetica", 8)
        self.setFillColor(CHARCOAL_MUTED)
        if self._report_label:
            self.drawString(0.65 * inch, 0.38 * inch, self._report_label)
        self.drawRightString(
            letter[0] - 0.65 * inch,
            0.38 * inch,
            f"Page {self._pageNumber} of {total_pages}",
        )
        self.restoreState()


def _fmt_ns_utc(ns_val: Any) -> str:
    if ns_val is None or ns_val == "":
        return "—"
    try:
        ns = int(ns_val)
        dt = datetime.fromtimestamp(ns / 1_000_000_000, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except (ValueError, TypeError, OverflowError):
        return str(ns_val)


def _fmt_iso_utc(val: Any) -> str:
    if not val:
        return "—"
    if isinstance(val, datetime):
        dt = val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    s = str(val)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return s


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    safe = escape(str(text if text is not None else "—"))
    # Allow long tokens/UUIDs to wrap cleanly inside table cells.
    safe = safe.replace("\n", "<br/>")
    return Paragraph(safe, style)


def _extract_numeric_series(timeline: list[dict[str, Any]]) -> tuple[str, list[tuple[float, float]]]:
    """Return (label, [(idx, value), ...]) only if timeline holds >= 2 numeric metric/anomaly points."""
    latency_pts: list[tuple[float, float]] = []
    score_pts: list[tuple[float, float]] = []
    for idx, ev in enumerate(timeline):
        detail = ev.get("detail") if isinstance(ev.get("detail"), dict) else {}
        if not isinstance(detail, dict):
            continue
        for key in ("mean_latency_ms", "latency_ms", "observed_ms", "value"):
            raw = detail.get(key)
            if isinstance(raw, (int, float)):
                latency_pts.append((float(len(latency_pts) + 1), float(raw)))
                break
        score = detail.get("anomaly_score")
        if isinstance(score, (int, float)):
            score_pts.append((float(len(score_pts) + 1), float(score)))
    if len(latency_pts) >= 2:
        return "Observed Latency Across Timeline (ms)", latency_pts
    if len(score_pts) >= 2:
        return "Anomaly Score Across Timeline", score_pts
    return "", []


def _build_chart_drawing(title: str, pts: list[tuple[float, float]]) -> Drawing:
    width = 6.9 * inch
    height = 1.95 * inch
    drawing = Drawing(width, height)
    drawing.add(String(0, height - 12, title, fontName="Helvetica-Bold", fontSize=9.5, fillColor=CHARCOAL))
    drawing.add(Line(0, height - 17, width, height - 17, strokeColor=FOREST_GREEN, strokeWidth=0.75))

    plot = LinePlot()
    plot.x = 38
    plot.y = 22
    plot.width = width - 54
    plot.height = height - 48
    plot.data = [pts]
    plot.lines[0].strokeColor = FOREST_GREEN
    plot.lines[0].strokeWidth = 1.6
    plot.xValueAxis.valueMin = min(p[0] for p in pts)
    plot.xValueAxis.valueMax = max(p[0] for p in pts)
    plot.xValueAxis.labels.fontName = "Helvetica"
    plot.xValueAxis.labels.fontSize = 7.5
    plot.xValueAxis.labels.fillColor = CHARCOAL_MUTED
    plot.xValueAxis.strokeColor = BORDER_GRAY

    ymin = min(p[1] for p in pts)
    ymax = max(p[1] for p in pts)
    if ymin == ymax:
        ymin = max(0.0, ymin - 1.0)
        ymax = ymax + 1.0
    plot.yValueAxis.valueMin = ymin
    plot.yValueAxis.valueMax = ymax
    plot.yValueAxis.labels.fontName = "Helvetica"
    plot.yValueAxis.labels.fontSize = 7.5
    plot.yValueAxis.labels.fillColor = CHARCOAL_MUTED
    plot.yValueAxis.strokeColor = BORDER_GRAY
    drawing.add(plot)
    return drawing


def render_report_pdf(
    report: dict[str, Any],
    org_name: str = "",
    project_name: str = "",
    service_name: str = "",
) -> bytes:
    """Render an immutable, redacted incident report snapshot to light-themed print-ready PDF bytes."""
    snapshot = report.get("snapshot") or {}
    inc = snapshot.get("incident") or {}
    version = report.get("version", 1)
    incident_id = str(report.get("incident_id") or inc.get("id") or "")
    report_id = str(report.get("id") or "")

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.75 * inch,
        title=f"SRE Intelligence Incident Report v{version}",
        author=str(report.get("author_email") or "SRE Intelligence"),
    )

    base = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=base["Title"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        textColor=CHARCOAL,
        alignment=0,
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "ReportSubtitle",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=CHARCOAL_MUTED,
        spaceAfter=10,
    )
    h2_style = ParagraphStyle(
        "SectionHeading",
        parent=base["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=15,
        textColor=CHARCOAL,
        spaceBefore=12,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "Body",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=9.2,
        leading=13,
        textColor=CHARCOAL,
    )
    cell_style = ParagraphStyle(
        "Cell",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=8.3,
        leading=11,
        textColor=CHARCOAL,
        splitLongWords=1,
    )
    cell_bold = ParagraphStyle(
        "CellBold",
        parent=cell_style,
        fontName="Helvetica-Bold",
    )
    mono_style = ParagraphStyle(
        "Mono",
        parent=cell_style,
        fontName="Courier",
        fontSize=7.8,
        leading=10.5,
        splitLongWords=1,
    )

    story: list[Any] = []
    avail_w = letter[0] - 1.3 * inch

    # Header block
    story.append(Paragraph(f"SRE Intelligence — Incident Report v{escape(str(version))}", title_style))
    story.append(
        Paragraph(
            f"Immutable snapshot archived {_fmt_iso_utc(report.get('created_at'))} by "
            f"{escape(str(report.get('author_email') or 'operator'))} · Timezone: UTC",
            subtitle_style,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.5, color=FOREST_GREEN, spaceAfter=10))

    # Metadata summary grid
    status_val = str(inc.get("status") or "unknown").lower()
    status_color = STATUS_RESOLVED if status_val == "resolved" else STATUS_OPEN
    status_para = Paragraph(
        f'<font color="{status_color.hexval()}"><b>{escape(status_val.upper())}</b></font>',
        cell_style,
    )
    meta_rows = [
        [_p("Organization", cell_bold), _p(org_name or inc.get("org") or "—", cell_style),
         _p("Service", cell_bold), _p(service_name or inc.get("service") or "—", cell_style)],
        [_p("Project", cell_bold), _p(project_name or inc.get("project") or "—", cell_style),
         _p("Environment", cell_bold), _p(inc.get("environment") or "—", cell_style)],
        [_p("Report Version", cell_bold), _p(f"v{version}", cell_style),
         _p("Status / Severity", cell_bold), Paragraph(
             f'<font color="{status_color.hexval()}"><b>{escape(status_val.upper())}</b></font>'
             f' · {escape(str(inc.get("severity") or "—"))}',
             cell_style,
         )],
        [_p("First Seen (UTC)", cell_bold), _p(_fmt_ns_utc(inc.get("first_seen_ns")), cell_style),
         _p("Last Seen (UTC)", cell_bold), _p(_fmt_ns_utc(inc.get("last_seen_ns")), cell_style)],
        [_p("Resolved (UTC)", cell_bold), _p(_fmt_ns_utc(inc.get("resolved_ns")), cell_style),
         _p("Incident ID", cell_bold), _p(incident_id, mono_style)],
    ]
    meta_table = Table(meta_rows, colWidths=[1.15 * inch, 2.3 * inch, 1.2 * inch, 2.25 * inch])
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), FOREST_TINT),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 8))

    # Executive Summary
    story.append(Paragraph("Executive Summary", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=FOREST_GREEN, spaceAfter=6))
    inc_title = inc.get("title") or "Untitled incident"
    trig = snapshot.get("triggering_score")
    trig_text = ""
    if isinstance(trig, dict):
        model = trig.get("model_name") or "anomaly detector"
        ver = trig.get("version") or ""
        score = trig.get("anomaly_score")
        thresh = trig.get("threshold")
        trig_text = f" Triggered by {model} {ver}".strip()
        if score is not None and thresh is not None:
            trig_text += f" (score {score} vs threshold {thresh})."
        else:
            trig_text += "."
    summary_text = (
        f"Incident \"{inc_title}\" on service {service_name or inc.get('service') or 'unknown'} "
        f"({inc.get('environment') or 'default'}) is currently {status_val} with severity "
        f"{inc.get('severity') or 'unknown'}. Shadow mode: {bool(inc.get('shadow_mode'))}; "
        f"healthy streak: {inc.get('healthy_streak', 0)}.{trig_text}"
    )
    story.append(_p(summary_text, body_style))

    # Optional chart only when snapshot contains supporting numeric values
    timeline = snapshot.get("timeline") or []
    chart_title, chart_pts = _extract_numeric_series(timeline)
    if chart_pts:
        story.append(Spacer(1, 10))
        story.append(_build_chart_drawing(chart_title, chart_pts))

    # Hypotheses with uncertainties
    hyps = snapshot.get("hypotheses") or []
    story.append(Paragraph("Hypotheses & Uncertainties", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=FOREST_GREEN, spaceAfter=6))
    if not hyps:
        story.append(_p("No ranked hypotheses were recorded in this snapshot.", body_style))
    else:
        hyp_rows = [[
            _p("Rank", cell_bold),
            _p("Hypothesis", cell_bold),
            _p("Score", cell_bold),
            _p("Evidence & Uncertainties", cell_bold),
        ]]
        for h in hyps:
            ev_list = h.get("supporting_evidence") or []
            unc_list = h.get("uncertainties") or []
            ev_str = "; ".join(str(x) for x in ev_list) if isinstance(ev_list, list) else str(ev_list)
            unc_str = "; ".join(str(x) for x in unc_list) if isinstance(unc_list, list) else str(unc_list)
            detail_parts = []
            if ev_str:
                detail_parts.append(f"Evidence: {ev_str}")
            if unc_str:
                detail_parts.append(f"Uncertainties: {unc_str}")
            hyp_rows.append([
                _p(f"#{h.get('rank', '—')}", cell_bold),
                _p(h.get("title") or h.get("hypothesis_key") or "—", cell_style),
                _p(h.get("confidence_score", "—"), cell_style),
                _p("\n".join(detail_parts) or "—", cell_style),
            ])
        hyp_table = Table(
            hyp_rows,
            colWidths=[0.55 * inch, 1.85 * inch, 0.7 * inch, avail_w - 3.1 * inch],
            repeatRows=1,
        )
        hyp_table.setStyle(_table_style())
        story.append(hyp_table)

    # Supporting Evidence
    ev_rows_data = snapshot.get("supporting_evidence_ids") or []
    story.append(Paragraph("Supporting Evidence", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=FOREST_GREEN, spaceAfter=6))
    if not ev_rows_data:
        story.append(_p("No linked evidence records in this snapshot.", body_style))
    else:
        ev_rows = [[
            _p("Signal", cell_bold),
            _p("Time (UTC)", cell_bold),
            _p("Source Event ID", cell_bold),
            _p("Summary", cell_bold),
        ]]
        for ev in ev_rows_data:
            ev_rows.append([
                _p(ev.get("signal_type") or "—", cell_style),
                _p(_fmt_ns_utc(ev.get("event_ns")), cell_style),
                _p(ev.get("source_event_id") or "—", mono_style),
                _p(ev.get("summary") or "—", cell_style),
            ])
        ev_table = Table(
            ev_rows,
            colWidths=[1.05 * inch, 1.35 * inch, 1.8 * inch, avail_w - 4.2 * inch],
            repeatRows=1,
        )
        ev_table.setStyle(_table_style())
        story.append(ev_table)

    # Timeline
    story.append(Paragraph("Incident Timeline", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=FOREST_GREEN, spaceAfter=6))
    if not timeline:
        story.append(_p("No timeline events recorded in this snapshot.", body_style))
    else:
        tl_rows = [[
            _p("Time (UTC)", cell_bold),
            _p("Signal", cell_bold),
            _p("Detail", cell_bold),
        ]]
        for ev in timeline:
            detail_val = ev.get("detail")
            if isinstance(detail_val, dict):
                detail_str = ", ".join(f"{k}={v}" for k, v in detail_val.items())
            else:
                detail_str = str(detail_val or "—")
            tl_rows.append([
                _p(_fmt_ns_utc(ev.get("event_ns")), cell_style),
                _p(ev.get("signal") or "—", cell_style),
                _p(detail_str, cell_style),
            ])
        tl_table = Table(
            tl_rows,
            colWidths=[1.45 * inch, 1.25 * inch, avail_w - 2.7 * inch],
            repeatRows=1,
        )
        tl_table.setStyle(_table_style())
        story.append(tl_table)

    # Recovery
    recovery = snapshot.get("recovery_evidence") or []
    story.append(Paragraph("Recovery", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=FOREST_GREEN, spaceAfter=6))
    if not recovery:
        story.append(
            _p(
                "No post-anomaly recovery intervals were recorded at the time this snapshot was archived.",
                body_style,
            )
        )
    else:
        rec_rows = [[
            _p("Time (UTC)", cell_bold),
            _p("Signal", cell_bold),
            _p("Detail", cell_bold),
        ]]
        for ev in recovery:
            detail_val = ev.get("detail")
            detail_str = (
                ", ".join(f"{k}={v}" for k, v in detail_val.items())
                if isinstance(detail_val, dict)
                else str(detail_val or "—")
            )
            rec_rows.append([
                _p(_fmt_ns_utc(ev.get("event_ns")), cell_style),
                _p(ev.get("signal") or "—", cell_style),
                _p(detail_str, cell_style),
            ])
        rec_table = Table(
            rec_rows,
            colWidths=[1.45 * inch, 1.25 * inch, avail_w - 2.7 * inch],
            repeatRows=1,
        )
        rec_table.setStyle(_table_style())
        story.append(rec_table)

    # Operator Notes
    notes = snapshot.get("operator_feedback") or []
    story.append(Paragraph("Operator Notes", h2_style))
    story.append(HRFlowable(width="100%", thickness=0.75, color=FOREST_GREEN, spaceAfter=6))
    if not notes:
        story.append(_p("No operator notes were recorded in this snapshot.", body_style))
    else:
        note_rows = [[
            _p("Time (UTC)", cell_bold),
            _p("Author / Category", cell_bold),
            _p("Note", cell_bold),
        ]]
        for n in notes:
            author_cat = f"{n.get('author_email') or '—'}\n[{n.get('category') or 'note'}]"
            note_rows.append([
                _p(_fmt_iso_utc(n.get("created_at")), cell_style),
                _p(author_cat, cell_style),
                _p(n.get("note") or "—", cell_style),
            ])
        note_table = Table(
            note_rows,
            colWidths=[1.35 * inch, 1.65 * inch, avail_w - 3.0 * inch],
            repeatRows=1,
        )
        note_table.setStyle(_table_style())
        story.append(note_table)

    footer_label = f"SRE Intelligence · Report {report_id[:8]} v{version} · Incident {incident_id[:8]}"
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: NumberedCanvas(*args, report_label=footer_label, **kwargs),
    )
    return buf.getvalue()


def _table_style() -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), FOREST_TINT),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ROW_ALT]),
            ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_GRAY),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
    )
