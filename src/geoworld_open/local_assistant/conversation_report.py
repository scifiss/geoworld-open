"""Local, deterministic conversation-record export (public client infrastructure).

The report is a session snapshot, not a new scientific run. Only visible chat,
validated inputs and recorded run outputs are included; no internal LLM prompts,
credentials or private agent state are collected.
"""
from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import re
import textwrap
from xml.sax.saxutils import escape


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def is_pdf_record_request(prompt: str) -> bool:
    """Recognize standalone export commands, not scientific research plans."""
    phrase = " ".join(re.sub(r"[^\w\s-]", " ", prompt.lower()).split())
    phrase = re.sub(r"^(please |can you |could you |would you )+", "", phrase)
    phrase = re.sub(r" please$", "", phrase)
    if re.fullmatch(r"(?:generate|create|export|download|save|produce|make|print) (?:a |the |my )?pdf(?: (?:record|report))?", phrase):
        return True
    if not re.match(r"^(generate|create|export|download|save|produce|make|print)\b", phrase):
        return False
    if re.match(r"^(generate|create|produce|make)\b", phrase) and not re.match(
        r"^(generate|create|produce|make) (?:(?:a|an|the|my|our|this|all|current|complete|full|entire|whole|cumulative|chronological|detailed) )*(?:pdf|report|record|conversation|chat|session|transcript|summary|history|interaction|discussion|prompts)\b", phrase):
        return False
    return bool(re.search(r"\bpdf\b", phrase) and (
        re.search(r"\b(?:conversation|chat|session|transcript|interaction|interactive process|discussion|entire history|full history|all history|whole history)\b", phrase)
        or re.search(r"\ball (?:the )?prompts\b", phrase)))


def history_entry(role, content, **metadata):
    return {"role": role, "content": str(content), "timestamp": utc_now(), **metadata}


def prepared_parameters(task):
    """Snapshot parameters rather than retaining mutable plan objects."""
    result = {"plan": task.plan.model_dump(mode="json", exclude_none=True)}
    if task.scenario is not None:
        result["prepared_geospec"] = task.scenario.model_dump(mode="json")
    for attr in ("source_dir", "parent_dir", "model_dir"):
        value = getattr(task, attr, None)
        if value is not None:
            result[attr.replace("_dir", "_run")] = value.name
    if task.plan.action == "research":
        from geoworld_open.local_assistant.research import resolved_options
        result["resolved_steps"] = [dict(kind=q.kind, **resolved_options(q)) for q in task.plan.research.steps]
    return result


def build_conversation_pdf(history, runs, *, pending=None) -> bytes:
    """Create a paginated, locally generated PDF, without Ollama or re-execution.

    Reverify stored receipts and figures before reproducing them. A missing or
    altered run is noted rather than misrepresented or allowed to abort export.
    Older sessions without per-message run links are matched by their exact run
    IDs in completion messages; any remaining runs are explicitly appended.
    """
    from matplotlib import get_data_path
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Preformatted, Image, Spacer, KeepTogether, Table, TableStyle
    from reportlab.lib.utils import ImageReader
    from geoworld_open.local_assistant.local_agent import verify_local

    fonts = Path(get_data_path()) / "fonts" / "ttf"
    for name, filename in (("GWText", "DejaVuSans.ttf"), ("GWBold", "DejaVuSans-Bold.ttf"), ("GWMono", "DejaVuSansMono.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(fonts / filename)))
    navy = colors.HexColor("#18334A")
    teal = colors.HexColor("#16736D")
    muted = colors.HexColor("#536475")
    width = A4[0] - 88
    base = ParagraphStyle("body", fontName="GWText", fontSize=9.5, leading=14, textColor=navy, spaceAfter=8, splitLongWords=1)
    heading = ParagraphStyle("heading", parent=base, fontName="GWBold", fontSize=15, leading=20, spaceBefore=12, spaceAfter=6, keepWithNext=True)
    sub = ParagraphStyle("sub", parent=base, fontName="GWBold", fontSize=10, leading=14, textColor=teal, spaceBefore=8, spaceAfter=5, keepWithNext=True)
    small = ParagraphStyle("small", parent=base, fontSize=8, leading=11, textColor=muted)
    code = ParagraphStyle("code", fontName="GWMono", fontSize=7.5, leading=10.2, textColor=navy, backColor=colors.HexColor("#F1F5F7"), spaceAfter=9)
    title = ParagraphStyle("title", parent=heading, fontSize=24, leading=29, spaceBefore=0, spaceAfter=10)
    story = []
    # Escape unsupported characters reversibly rather than silently rendering
    # missing glyphs (the bundled DejaVu faces cover common scientific symbols).
    def supported(value, font):
        cmap = pdfmetrics.getFont(font).face.charWidths
        return "".join(c if c in "\n\t" or ord(c) in cmap else f"\\U{ord(c):08X}" for c in str(value))

    def para(value, style=base):
        raw = supported(value, style.fontName).replace("\r", "").replace("\t", "    ")
        story.append(Paragraph(escape(raw).replace("\n", "<br/>"), style))

    def data(label, value):
        raw = supported(json.dumps(value, indent=2, ensure_ascii=False, default=str), "GWMono")
        lines = []
        for line in raw.splitlines():
            lines.extend(textwrap.wrap(line, width=106, replace_whitespace=False,
                                       drop_whitespace=False, break_long_words=True,
                                       break_on_hyphens=False) or [""])
        # Keep only the heading and first few lines together. Keeping the
        # entire JSON block with its heading creates unnecessary blank pages.
        lead = Paragraph(escape(supported(label, "GWBold")), sub.clone("block_label", keepWithNext=False))
        first = Preformatted("\n".join(lines[:4]), code.clone("code_start", spaceAfter=0))
        story.append(KeepTogether([lead, first]))
        if len(lines)>4:
            story.append(Preformatted("\n".join(lines[4:]), code))
        else:
            story.append(Spacer(1, 9))

    run_by_id = {r.path.name: r for r in runs}
    seen = set()

    def result(rid):
        if rid in seen:
            para(f"Run {rid}: details reproduced at its first occurrence in this record.", small)
            return
        seen.add(rid)
        para(f"Scientific result | {rid}", sub)
        run = run_by_id.get(rid)
        if run is None:
            para("The historical run object is not available in this session. No result is inferred.", small)
            return
        try:
            receipt = verify_local(run.path)
            if receipt.get("run_id") != rid:
                raise ValueError("Receipt run ID does not match the selected run.")
            manifest = json.loads((run.path / "local-manifest.json").read_text())
            inventory = {item["path"]: item for item in manifest["artifacts"]}
        except Exception as exc:
            para(f"Previously recorded run could not be reverified at export: {exc}. "
                 "Figures and numerical evidence are omitted; the original conversation remains recorded.", small)
            return
        para(f"Integrity rechecked at export: {len(inventory)} manifest-listed artifacts. "
             f"Action: {receipt.get('action', 'unknown')}.", small)
        para(receipt.get("scope", "Local reference science."), small)
        # Compact, readable comparison in addition to exact computed values.
        metrics = receipt.get("metrics", {})
        methods = metrics.get("methods", []) if isinstance(metrics, dict) else []
        if receipt.get("action") == "poststack" and methods:
            para("Migration benchmark | reflector positioning", sub)
            rows = [["Case / gradient", "Method", "MAE (m)", "RMSE (m)", "Bias (m)", "Time (s)"]]
            def number(value):
                return f"{value:.3f}" if isinstance(value, (int, float)) else "—"
            for m in methods:
                rows.append([f"{m.get('case', '')} / {m.get('lateral_gradient_s_inv', '')}",
                             str(m.get("method", "")), number(m.get("mae_m")), number(m.get("rmse_m")),
                             number(m.get("bias_m")), number(m.get("runtime_s"))])
            t = Table(rows, colWidths=[103, 125, 65, 68, 63, 68], repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), navy),
                                   ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                                   ("FONTNAME", (0,0), (-1,0), "GWBold"),
                                   ("FONTNAME", (0,1), (-1,-1), "GWText"),
                                   ("FONTSIZE", (0,0), (-1,-1), 8),
                                   ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F1F5F7")]),
                                   ("ALIGN", (2,1), (-1,-1), "RIGHT"),
                                   ("BOTTOMPADDING", (0,0), (-1,-1), 6),
                                   ("TOPPADDING", (0,0), (-1,-1), 6)]))
            story.extend([t, Spacer(1, 8)])
        # Reproduce quantitative summaries before full receipt. Every figure
        # visible in the scientific workspace is embedded, not just the latest.
        reproduced = set()
        for key, label in (("effective_parameters", "Effective parameters"), ("metrics", "Computed metrics"),
                           ("comparison", "Comparison"), ("interpretation", "Computed interpretation"),
                           ("limitations", "Scientific limitations"), ("arrays", "Array descriptions")):
            if key in receipt:
                data(label, receipt[key])
                reproduced.add(key)
        for name in run.figures:
            if name not in inventory:
                para(f"Figure not included (not manifest-listed): {name}", small)
                continue
            try:
                # Read and validate bytes again to avoid including a file changed
                # between the initial integrity check and embedding.
                import hashlib
                figure_path = run.path / name
                if figure_path.is_symlink() or not figure_path.resolve().is_relative_to(run.path.resolve()):
                    raise ValueError("unsafe figure path")
                raw = figure_path.read_bytes()
                info = inventory[name]
                if len(raw) != info["bytes"] or hashlib.sha256(raw).hexdigest() != info["sha256"]:
                    raise ValueError("figure changed since verification")
                w, h = ImageReader(BytesIO(raw)).getSize()
                scale = min(width / w, 610 / h)
                graphic = Image(BytesIO(raw), width=w*scale, height=h*scale)
                graphic.hAlign = "CENTER"
                caption = Paragraph(escape(supported(name, "GWText")), small)
                story.append(KeepTogether([caption, graphic, Spacer(1, 10)]))
            except Exception as exc:
                para(f"Could not embed {name}: {exc}", small)
        data("Complete computed receipt (remaining fields; other fields reproduced above)",
             {k: v for k, v in receipt.items() if k not in reproduced})
        para("Verified artifact inventory (raw data and other files remain in the run folder)", sub)
        for name, info in inventory.items():
            para(f"{name} | {info['bytes']:,} bytes", small)

    para("GeoWorld", small)
    para("Agentic conversation record", title)
    para(f"Snapshot: {utc_now()}  |  {len(history)} conversation entries  |  {len(run_by_id)} recorded runs", small)
    para("Chronological transcript of user requests, assistant responses, validated inputs, execution decisions and scientific outputs. "
         "Assistant interpretations are recorded as displayed; only reverified numerical artifacts are identified as verified. "
         "Raw datasets remain in their original local run folders. Unsupported font characters are represented by Unicode escapes.", base)
    if not history:
        para("No conversation messages have been recorded yet.")
    for i, item in enumerate(history, 1):
        role = str(item.get("role", "unknown")).title()
        para(f"{i:03d}  |  {role}", heading)
        timestamp = item.get("timestamp")
        status = item.get("event")
        if timestamp or status:
            para("  |  ".join(str(x) for x in (timestamp, status) if x),
                 small.clone("entry_meta", keepWithNext=len(str(item.get("content", "")))<900))
        para(item.get("content", ""))
        if item.get("parameters") is not None:
            data("Validated task parameters (not proof of execution)", item["parameters"])
        rid = item.get("run_id")
        if not rid and item.get("role") == "assistant":
            # Migration path for old in-memory transcripts.
            content = item.get("content", "")
            if content.startswith("**Computation completed.**") or content.startswith("Resumed verified research state"):
                rid = next((key for key in run_by_id if key in content), None)
        if rid:
            result(rid)
    if pending is not None:
        para("Pending task at time of export | NOT EXECUTED", heading)
        data("Current validated parameters", prepared_parameters(pending))
    remaining = [rid for rid in run_by_id if rid not in seen]
    if remaining:
        para("Historical runs without a linked conversation entry", heading)
        para("These runs were retained in the current workspace, but their exact message position is unavailable.", small)
        for rid in remaining:
            result(rid)

    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=44, rightMargin=44, topMargin=49, bottomMargin=46,
                            title="GeoWorld Agentic Conversation Record", author="GeoWorld Local Assistant")
    def page(canvas, doc):
        w, h = A4
        canvas.setStrokeColor(colors.HexColor("#D4DDE2"))
        canvas.line(44, h-35, w-44, h-35)
        canvas.line(44, 35, w-44, 35)
        canvas.setFillColor(muted)
        canvas.setFont("GWText", 8)
        canvas.drawString(44, h-29, "GEOWORLD  /  LOCAL ASSISTANT")
        canvas.drawString(44, 22, "Conversation snapshot  |  Local reference science")
        canvas.drawRightString(w-44, 22, f"Page {doc.page}")
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return out.getvalue()
