"""Build the MPK Property Desk client-demo deck (16:9, editable shapes/text).

Run with the bundled Python (has python-pptx + Pillow):

    "C:/Users/PC/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe" scripts/build_demo_deck.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "MPK_Property_Desk_Demo.pptx"

# --- palette (matches the app) ------------------------------------------------
BG = "F7F5F0"
CARD = "FFFDF9"
INK = "1E1C17"
MUTED = "6F685B"
BRAND = "0F4D40"
BRAND2 = "166A55"
BRAND_SOFT = "E4EFE9"
ACCENT = "C06A24"
ACCENT_SOFT = "F7E8D6"
BORDER = "E2DBCE"
SUCCESS = "2C7A4E"
SUCCESS_SOFT = "E2F1E7"
DANGER = "B03A3A"
WHITE = "FFFFFF"
CREAM = "F4EAD8"
PALE = "CFE0D9"

FONT = "Segoe UI"
SW, SH = 13.333, 7.5

prs = Presentation()
prs.slide_width = Inches(SW)
prs.slide_height = Inches(SH)
BLANK = prs.slide_layouts[6]


def rgb(hex_value: str) -> RGBColor:
    return RGBColor.from_string(hex_value)


def set_bg(slide, color: str) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = rgb(color)


def rect(slide, x, y, w, h, *, fill=CARD, line=BORDER, radius=0.08, line_w=0.75, shape=MSO_SHAPE.ROUNDED_RECTANGLE):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = rgb(fill)
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = rgb(line)
        shp.line.width = Pt(line_w)
    shp.shadow.inherit = False
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        try:
            shp.adjustments[0] = radius
        except Exception:
            pass
    shp.text_frame.text = ""
    return shp


def text(slide, x, y, w, h, value, *, size=12, color=INK, bold=False, italic=False,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.1, margin=0.0):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(margin)
    tf.margin_top = tf.margin_bottom = Inches(0)
    tf.vertical_anchor = anchor
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = spacing
    run = p.add_run()
    run.text = value
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = rgb(color)
    return box


def rich(slide, x, y, w, h, lines, *, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.12):
    """lines: list of dicts {runs: [(text, style)], size, space_after, align}"""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    tf.vertical_anchor = anchor
    for index, line in enumerate(lines):
        p = tf.paragraphs[0] if index == 0 else tf.add_paragraph()
        p.alignment = line.get("align", align)
        p.line_spacing = line.get("spacing", spacing)
        p.space_after = Pt(line.get("space_after", 4))
        p.space_before = Pt(line.get("space_before", 0))
        for run_text, style in line["runs"]:
            run = p.add_run()
            run.text = run_text
            run.font.name = FONT
            run.font.size = Pt(style.get("size", line.get("size", 12)))
            run.font.bold = style.get("bold", False)
            run.font.italic = style.get("italic", False)
            run.font.color.rgb = rgb(style.get("color", line.get("color", INK)))
    return box


def bullets(slide, x, y, w, h, items, *, size=11.5, color=INK, gap=7, bullet_color=ACCENT, spacing=1.1):
    lines = []
    for item in items:
        if isinstance(item, tuple):
            lead, rest = item
            runs = [("•  ", {"color": bullet_color, "bold": True, "size": size}),
                    (lead, {"bold": True, "color": color, "size": size}),
                    (rest, {"color": color, "size": size})]
        else:
            runs = [("•  ", {"color": bullet_color, "bold": True, "size": size}),
                    (item, {"color": color, "size": size})]
        lines.append({"runs": runs, "space_after": gap, "spacing": spacing})
    return rich(slide, x, y, w, h, lines)


def chip(slide, x, y, w, h, label, *, fill=BRAND_SOFT, color=BRAND, size=9, bold=True, line=None):
    shp = rect(slide, x, y, w, h, fill=fill, line=line or fill, radius=0.5)
    tf = shp.text_frame
    tf.word_wrap = False
    tf.margin_left = tf.margin_right = Inches(0.06)
    tf.margin_top = tf.margin_bottom = Inches(0)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run = p.add_run()
    run.text = label
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = rgb(color)
    return shp


def header(slide, kicker, title, subtitle=None):
    text(slide, 0.6, 0.34, 12.1, 0.28, kicker.upper(), size=9.5, color=ACCENT, bold=True)
    text(slide, 0.6, 0.58, 12.1, 0.62, title, size=26, color=INK, bold=True, spacing=1.0)
    if subtitle:
        text(slide, 0.6, 1.16, 12.1, 0.34, subtitle, size=11.5, color=MUTED)
    # accent line
    line = rect(slide, 0.6, 1.49, 0.85, 0.055, fill=ACCENT, line=None, shape=MSO_SHAPE.RECTANGLE)
    return slide


def footer(slide, number, total=16, dark=False):
    color = PALE if dark else MUTED
    text(slide, 0.6, 7.12, 8.5, 0.24, "MPK Property Desk  ·  Private & Confidential  ·  Pune real-estate operations", size=8, color=color)
    text(slide, 11.9, 7.12, 0.85, 0.24, f"{number:02d} / {total}", size=8, color=color, align=PP_ALIGN.RIGHT)


def notes(slide, value: str):
    slide.notes_slide.notes_text_frame.text = value


def new_slide(kicker: str, title: str, subtitle: str | None = None):
    slide = prs.slides.add_slide(BLANK)
    set_bg(slide, BG)
    header(slide, kicker, title, subtitle)
    footer(slide, len(prs.slides))
    return slide


def add_image(slide, filename: str, x, y, w, h):
    path = ROOT / "docs" / "screenshots" / filename
    if not path.exists():
        return
    rect(slide, x - 0.07, y - 0.07, w + 0.14, h + 0.14, fill=WHITE, line=BORDER, radius=0.04)
    slide.shapes.add_picture(str(path), Inches(x), Inches(y), width=Inches(w), height=Inches(h))


# =============================================================================
# 01 · TITLE
# =============================================================================
slide = prs.slides.add_slide(BLANK)
set_bg(slide, BRAND)
# decorative shapes
rect(slide, 9.2, -2.4, 6.4, 6.4, fill=BRAND2, line=None, shape=MSO_SHAPE.OVAL)
rect(slide, -1.6, 5.6, 4.2, 4.2, fill="0C4035", line=None, shape=MSO_SHAPE.OVAL)
text(slide, 0.8, 0.85, 7.2, 0.3, "CLIENT DEMO  ·  DECEMBER 2026", size=10.5, color="D99A4E", bold=True)
text(slide, 0.8, 1.35, 7.3, 1.0, "MPK Property Desk", size=46, color=WHITE, bold=True, spacing=0.95)
text(slide, 0.8, 2.55, 7.1, 1.0, "From WhatsApp chaos to\nclean property data.", size=25, color=CREAM, bold=False, spacing=1.05)
text(slide, 0.8, 3.85, 6.8, 0.9,
     "An AI-powered operations desk built for a Pune real-estate business — capturing every lead, cleaning every record, matching buyers and answering questions in plain English.",
     size=12.5, color=PALE, spacing=1.25)
labels = ["WhatsApp", "Calls", "Website form", "DeepSeek + ElevenLabs", "PostgreSQL"]
x = 0.8
for label in labels:
    width = 0.22 + 0.095 * len(label)
    chip(slide, x, 5.15, width, 0.36, label, fill=None, color=CREAM, size=9.5, line="4F8A7B")
    x += width + 0.12
text(slide, 0.8, 6.35, 7.0, 0.3, "Prepared for MPK Realty · Pune", size=10.5, color=PALE)
text(slide, 0.8, 6.65, 7.0, 0.3, "Private & Confidential — for client evaluation only", size=9, color="8FB5AA")
add_image(slide, "dashboard.png", 8.05, 1.55, 4.55, 4.43)
notes(slide, "Opening (30 seconds): This is MPK Property Desk — an AI-powered operations desk for a Pune real-estate business. The one-line story: every WhatsApp message, voice note, call and website lead lands in one place, gets understood by AI, is cleaned into trustworthy property/buyer data, and can be queried in plain English. Everything runs on the owner's laptop, and nothing goes to a customer without approval. Today I'll show the architecture, the key features, and a live walkthrough.")

# =============================================================================
# 02 · PROBLEM
# =============================================================================
slide = new_slide("Why this exists", "Valuable leads are lost in the noise")
cards = [
    ("01", "Scattered conversations", "Buyers, sellers and brokers reach out on WhatsApp text, voice notes, phone calls and the website — all in different places."),
    ("02", "Manual note-taking", "Details get copied into notebooks or re-typed into Excel. Half the fields are missing and nothing is searchable."),
    ("03", "Duplicates & bad data", "The same flat arrives from three brokers. Prices, areas and pincodes are inconsistent. RERA and survey numbers are missed."),
    ("04", "No matching or insight", "Buyers wait for a callback. No one knows which listing fits whom, or how many 2 BHKs are actually available in Kothrud."),
]
x = 0.6
for num, title, body in cards:
    rect(slide, x, 1.72, 2.95, 2.6)
    text(slide, x + 0.2, 1.9, 1.0, 0.4, num, size=20, color=ACCENT, bold=True)
    text(slide, x + 0.2, 2.42, 2.55, 0.66, title, size=13.5, color=INK, bold=True, spacing=1.05)
    text(slide, x + 0.2, 3.12, 2.55, 1.05, body, size=9.8, color=MUTED, spacing=1.18)
    x += 3.07
rect(slide, 0.6, 4.62, 12.1, 1.28, fill=BRAND, line=None)
text(slide, 0.95, 4.82, 11.5, 0.92,
     "Every day: dozens of messages, voice notes and calls. The information exists — but it never becomes a usable business asset.",
     size=16.5, color=CREAM, bold=True, anchor=MSO_ANCHOR.MIDDLE, spacing=1.1)
for idx, (label, fill, color) in enumerate([
    ("Lost leads", "2B1C16", "F0B27A"),
    ("Duplicate effort", "2B1C16", "F0B27A"),
    ("No visibility", "2B1C16", "F0B27A"),
]):
    chip(slide, 0.6 + idx * 2.15, 6.12, 1.95, 0.4, label, fill=ACCENT_SOFT, color="8A4A14", size=9.5)
notes(slide, "Problem framing (1 minute): The business is not short of leads — it is short of a system. Four specific pains: scattered channels, manual notes, duplicate/invalid data, and no matching or reporting. Ask the client: 'which of these hurts most today?' and let them answer; the rest of the demo maps back to their answer.")

# =============================================================================
# 03 · SOLUTION
# =============================================================================
slide = new_slide("The idea", "One desk that captures, cleans and acts on every lead")
steps = [
    ("01", "Capture", "WhatsApp text, voice notes, calls and website enquiries land in one Inbox — plus imports of existing sheets and chat exports."),
    ("02", "Understand", "AI extracts the listing or buyer requirement in English, Hindi or Marathi — prices in lakh/crore, land in guntha/acre, Pune localities."),
    ("03", "Clean", "Normalise, remove duplicates, run 33 integrity checks, flag uncertainty for human review and score the database 0–100."),
    ("04", "Act", "Match buyers to properties with reasons, draft replies for approval, track follow-ups and answer business questions in plain English."),
]
x = 0.6
for num, title, body in steps:
    rect(slide, x, 1.72, 2.95, 3.15)
    chip(slide, x + 0.2, 1.94, 0.55, 0.42, num, fill=BRAND, color=WHITE, size=12)
    text(slide, x + 0.2, 2.52, 2.55, 0.5, title, size=18, color=BRAND, bold=True)
    text(slide, x + 0.2, 3.12, 2.55, 1.55, body, size=10.2, color=MUTED, spacing=1.22)
    x += 3.07
rect(slide, 0.6, 5.2, 12.1, 1.05, fill=BRAND_SOFT, line="CFE2D9")
rich(slide, 0.95, 5.36, 11.45, 0.8, [
    {"runs": [("Built for the owner, not for engineers. ", {"bold": True, "color": BRAND, "size": 13}),
              ("Runs on one laptop, one click to start, no new habits to learn — and nothing is sent to a customer without approval.", {"color": "2F4F45", "size": 11.2})], "space_after": 0},
], anchor=MSO_ANCHOR.MIDDLE)
text(slide, 0.6, 6.55, 12.1, 0.3, "One laptop  ·  one click  ·  zero new habits", size=12, color=MUTED, bold=True)
notes(slide, "Solution framing (45 seconds): Four verbs — Capture, Understand, Clean, Act. Each maps to a part of the demo: Inbox (capture), AI extraction (understand), Data quality (clean), Matches + Ask + follow-ups (act). Emphasise: this is a workflow product, not a chatbot.")

# =============================================================================
# 04 · ARCHITECTURE
# =============================================================================
slide = new_slide("Architecture", "How the pieces fit together", "A local-first app on the owner's laptop, with AI and messaging as pluggable services.")
rows_top = 1.7
row_h = 0.62
gap = 0.24
label_x = 0.6
boxes_x = 0.6
total_w = 12.1


def row(slide, index, label, boxes, y, box_h=row_h, x0=0.6, width=12.1, arrow=True):
    text(slide, x0, y - 0.17, 4.0, 0.18, label.upper(), size=7.5, color=ACCENT, bold=True)
    n = len(boxes)
    gap_w = 0.14
    w = (width - gap_w * (n - 1)) / n
    x = x0
    for title, sub in boxes:
        rect(slide, x, y, w, box_h, fill=CARD, line=BORDER, radius=0.09)
        text(slide, x + 0.11, y + 0.07, w - 0.22, 0.22, title, size=9.5, color=INK, bold=True, spacing=1.0)
        if sub:
            text(slide, x + 0.11, y + 0.29, w - 0.22, 0.3, sub, size=7.2, color=MUTED, spacing=1.05)
        x += w + gap_w
    # down arrow at right edge in gap (between rows only)
    if arrow:
        arrow_shape = slide.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(x0 + width - 0.18), Inches(y + box_h + 0.025), Inches(0.18), Inches(0.19))
        arrow_shape.fill.solid(); arrow_shape.fill.fore_color.rgb = rgb("B9C9C2"); arrow_shape.line.fill.background(); arrow_shape.shadow.inherit = False


row(slide, 1, "1 · Channels — where messages come from", [
    ("WhatsApp Cloud API", "Text · voice notes · media · templates"),
    ("Twilio Voice", "Phone calls · recordings · transcripts"),
    ("Website form", "Public /api/public/enquiry"),
    ("Test Console + Imports", "Simulator · CSV · WhatsApp export"),
], rows_top)
row(slide, 2, "2 · Ingestion & pipeline", [
    ("Webhook gateway", "Signature check · idempotency · raw event log"),
    ("Pipeline orchestrator", "Contact → conversation → message → media/STT → extract → apply → reply draft"),
], rows_top + (row_h + gap))
row(slide, 3, "3 · AI layer (pluggable)", [
    ("DeepSeek LLM", "Extraction · replies · summaries · SQL"),
    ("ElevenLabs", "Scribe STT (voice notes) · multilingual TTS"),
    ("Rules fallback", "Built-in extractor when no AI key is set"),
    ("Local AI adapters", "faster-whisper · IndicTTS · Ollama/vLLM"),
], rows_top + 2 * (row_h + gap))
row(slide, 4, "4 · Data engineering", [
    ("Normalise", "₹ lakh/crore · guntha/acre→sq ft · E.164 · pincode"),
    ("Dedupe & merge", "Fingerprints + scoring · audited merges"),
    ("Integrity rules", "33 checks → human review queue"),
    ("Explainable matching", "0–100 score with reasons · budget guards"),
    ("Quality score", "Completeness · validity · uniqueness · freshness"),
], rows_top + 3 * (row_h + gap))
row(slide, 5, "5 · Storage", [
    ("PostgreSQL 17 / SQLite · 22 tables", "Contacts · properties · requirements · conversations · calls · reviews · tasks · audit"),
    ("Media, logs & backups", "data/media · audit_log · sql_query_log · encrypted settings · daily backups"),
], rows_top + 4 * (row_h + gap))
row(slide, 6, "6 · Experience — browser on the owner's laptop (127.0.0.1:8787)", [
    ("React UI — Dashboard · Inbox · Properties · Requirements · Matches · Data quality · Ask your data · Follow-ups · Imports · Settings", ""),
], rows_top + 5 * (row_h + gap), arrow=False)
text(slide, 0.6, 6.62, 12.1, 0.3,
     "Security rail: localhost-only  ·  tunnel allow-list (webhooks, health, website form)  ·  signed webhooks  ·  encrypted & masked keys  ·  guarded read-only SQL  ·  human approval  ·  audit log",
     size=8.2, color=BRAND, bold=True)
notes(slide, "Architecture (2 minutes): Walk top to bottom. Channels → ingress → AI → data engineering → storage → experience. Key point: the AI is one replaceable layer behind interfaces; the value is the pipeline and the clean data model. Mention the security rail: only webhooks/health/website form are public when a tunnel is on; data endpoints return 403. All customer data stays on the laptop.")

# =============================================================================
# 05 · MESSAGE JOURNEY
# =============================================================================
slide = new_slide("How it works", "The journey of one message", "From a WhatsApp voice note to a cleaned property, a match and a reply draft — in seconds.")
steps = [
    ("01", "Receive", "WhatsApp webhook, call, website form or Test Console — signature checked, duplicates ignored."),
    ("02", "Understand the channel", "Save contact, conversation and message; download media; transcribe voice notes; detect language."),
    ("03", "Extract with AI", "DeepSeek returns strict JSON: intent, fields, missing fields, confidence. Rules extractor takes over if the AI is unavailable."),
    ("04", "Normalise", "₹ lakh/crore, guntha/acre → sq ft, Pune locality + pincode, +91 phone, type vocabulary, generated title."),
    ("05", "Clean & verify", "Dedupe scoring, 33 integrity rules, review queue for anything uncertain, 0–100 quality score."),
    ("06", "Match", "Score against open buyer requirements / active listings with human-readable reasons."),
    ("07", "Draft & show", "Business replies drafted in the customer's language for approval; everything appears live in the UI."),
]
y = 1.72
for num, title, body in steps:
    chip(slide, 0.6, y + 0.03, 0.46, 0.44, num, fill=BRAND_SOFT, color=BRAND, size=10)
    text(slide, 1.2, y - 0.01, 1.75, 0.3, title, size=11.5, color=INK, bold=True)
    text(slide, 2.95, y - 0.01, 4.35, 0.52, body, size=9.2, color=MUTED, spacing=1.1)
    y += 0.63

# example card
ex_x, ex_y, ex_w, ex_h = 8.0, 1.68, 4.7, 4.55
rect(slide, ex_x, ex_y, ex_w, ex_h, fill=CARD, line=BORDER)
text(slide, ex_x + 0.22, ex_y + 0.17, ex_w - 0.44, 0.25, "REAL EXAMPLE", size=8.5, color=ACCENT, bold=True)
rect(slide, ex_x + 0.22, ex_y + 0.5, ex_w - 0.44, 0.82, fill=BRAND_SOFT, line="CFE2D9", radius=0.12)
text(slide, ex_x + 0.38, ex_y + 0.6, ex_w - 0.76, 0.64,
     "\u201cPlot 2.5 guntha in Hinjawadi, 45 lakh, survey no 123/4, clear title\u201d",
     size=10.5, color=BRAND, italic=True, spacing=1.15)
text(slide, ex_x + 0.22, ex_y + 1.45, ex_w - 0.44, 0.22, "EXTRACTED → PROPERTY", size=8.5, color=ACCENT, bold=True)
fields = [
    ("Sale · Plot", "transaction & type"),
    ("Hinjawadi", "locality + pincode"),
    ("2.5 guntha = 2,722.5 sq ft", "original unit preserved"),
    ("₹45,00,000", "price in rupees"),
    ("Survey 123/4", "land record field"),
]
fy = ex_y + 1.74
for value, hint in fields:
    rect(slide, ex_x + 0.22, fy, ex_w - 0.44, 0.42, fill=BG, line=None, radius=0.15)
    text(slide, ex_x + 0.36, fy + 0.02, 2.55, 0.38, value, size=9.4, color=INK, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(slide, ex_x + 2.95, fy + 0.02, 1.45, 0.38, hint, size=7.4, color=MUTED, anchor=MSO_ANCHOR.MIDDLE)
    fy += 0.48
chip(slide, ex_x + 0.22, fy + 0.08, 1.35, 0.32, "Property created", fill=SUCCESS_SOFT, color=SUCCESS, size=8)
chip(slide, ex_x + 1.67, fy + 0.08, 1.15, 0.32, "Draft ready", fill=BRAND_SOFT, color=BRAND, size=8)
chip(slide, ex_x + 2.92, fy + 0.08, 1.45, 0.32, "Quality checks run", fill=ACCENT_SOFT, color="8A4A14", size=8)
text(slide, 0.6, 6.36, 7.0, 0.5,
     "General chat is stored but creates no records and no draft. Contacts marked personal are never sent to the AI.",
     size=9.2, color=MUTED, italic=True)
notes(slide, "Message journey (1.5 minutes): Tell the story once with the land example — 'Plot 2.5 guntha in Hinjawadi, 45 lakh, survey 123/4'. It becomes a Sale Plot in Hinjawadi, 2,722.5 sq ft (original guntha kept), ₹45 lakh, survey 123/4 — plus a reply draft and quality checks. Stress the two safety rules: general chat creates nothing; personal contacts never reach the AI.")

# =============================================================================
# 06 · INBOX
# =============================================================================
slide = new_slide("Feature 01 · Unified Inbox", "One Inbox for WhatsApp, voice notes, calls and website leads")
bullets(slide, 0.6, 1.78, 6.7, 3.9, [
    ("Every channel, one thread. ", "Text, voice notes with transcripts, calls and website enquiries — searchable by name, phone or message."),
    ("AI extraction card. ", "Intent, confidence, language, extracted fields, missing info, linked property — with one-click Re-extract."),
    ("Drafts in English, Hindi and Marathi. ", "Edit, approve or discard. Nothing is sent without the owner."),
    ("Contact 360. ", "Roles, linked properties/requirements, call history, notes — and Mark as personal for friends/family."),
    ("Calls included. ", "Missed calls, recordings, transcripts, summaries and next actions."),
], size=10.2, gap=9)
chip(slide, 0.6, 5.85, 6.6, 0.42, "Demo data: 10 conversations  ·  42 messages  ·  3 drafts awaiting approval", fill=BRAND_SOFT, color=BRAND, size=9.2)
add_image(slide, "inbox.png", 7.55, 1.68, 5.2, 5.06)
notes(slide, "Demo · Inbox (2.5 minutes): Open Sunita Patil's conversation — Marathi messages, a voice note, the extraction card (2 BHK Kothrud, 1,010 sq ft, ₹1.55 Cr) and the pending Marathi draft at the top. Explain the approval workflow. Then open the contact drawer and point out Mark as personal. Mention pending replies panel. Client takeaway: 'the AI does the reading and drafting; you stay in control.'")

# =============================================================================
# 07 · EXTRACTION
# =============================================================================
slide = new_slide("Feature 02 · Extraction", "AI that understands Indian real estate", "DeepSeek does the reasoning; a deterministic rules extractor is the safety net and works with no key.")
cards = [
    ("English · Hindi · Marathi", "Hinglish and code-switched messages, Devanagari numerals (१.२५ कोटी), Marathi locality names."),
    ("Indian price formats", "85 lakh · 1.25 Cr · ₹75,00,000 · 35k rent · deposits · maintenance — all converted to rupees."),
    ("Land units → sq ft", "Guntha, acre, hectare, sqm, gaj, bigha, cent — converted to canonical sq ft while keeping the original unit."),
    ("Pune gazetteer", "80+ localities with aliases, pincodes, coordinates and ₹/sq ft bands — drives recognition and price sanity."),
    ("Legal & land fields", "RERA ID, 7/12 survey number, CTS, khata, land use, title-clear notes, availability and possession."),
    ("Never invents data", "Missing fields stay empty and are flagged. Low confidence → review queue. General chat → no record."),
]
positions = [(0.6, 1.72), (4.69, 1.72), (8.78, 1.72), (0.6, 3.28), (4.69, 3.28), (8.78, 3.28)]
for (cx, cy), (title, body) in zip(positions, cards):
    rect(slide, cx, cy, 3.95, 1.4, fill=CARD, line=BORDER)
    text(slide, cx + 0.18, cy + 0.14, 3.6, 0.3, title, size=11.8, color=BRAND, bold=True)
    text(slide, cx + 0.18, cy + 0.5, 3.6, 0.82, body, size=8.9, color=MUTED, spacing=1.15)

rect(slide, 0.6, 4.92, 5.25, 1.72, fill=CARD, line=BORDER)
text(slide, 0.8, 5.04, 4.9, 0.22, "MESSAGE IN", size=8.2, color=ACCENT, bold=True)
text(slide, 0.8, 5.34, 4.85, 1.1, "\u201c2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh, semi furnished, 3rd floor\u201d", size=11.2, color=INK, italic=True, spacing=1.2)
arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(5.98), Inches(5.62), Inches(0.42), Inches(0.3))
arrow.fill.solid(); arrow.fill.fore_color.rgb = rgb(BRAND); arrow.line.fill.background(); arrow.shadow.inherit = False
rect(slide, 6.52, 4.92, 6.18, 1.72, fill=BRAND, line=None)
text(slide, 6.74, 5.04, 5.8, 0.22, "STRUCTURED RECORD", size=8.2, color="D99A4E", bold=True)
text(slide, 6.74, 5.32, 5.85, 0.34, "Sale  ·  Flat  ·  Kothrud  ·  2 BHK  ·  950 sq ft  ·  ₹85,00,000", size=11.2, color=WHITE, bold=True)
text(slide, 6.74, 5.72, 5.85, 0.34, "Semi-furnished  ·  3rd floor  ·  pincode 411038  ·  confidence 0.9x", size=9.4, color=PALE)
chips = [("Property created", "4F8A7B"), ("Draft in English", "4F8A7B"), ("Quality checks", "4F8A7B")]
cxp = 6.74
for label, _ in chips:
    width = 0.26 + 0.1 * len(label)
    chip(slide, cxp, 6.14, width, 0.32, label, fill="1B5A4B", color=CREAM, size=8.2, line="4F8A7B")
    cxp += width + 0.1
notes(slide, "Extraction (1.5 minutes): This is the 'understands India' slide. Prices in lakh/crore, land in guntha/acre, Marathi locality names, RERA/survey fields. Emphasise the last card: it does not hallucinate — missing fields are flagged and uncertain ones go to review. The rules fallback means the product works even without an AI key.")

# =============================================================================
# 08 · DATA QUALITY
# =============================================================================
slide = new_slide("Feature 03 · Data engineering", "From messages to trustworthy records")
stats = [("96", "/100 quality"), ("4", "duplicate groups"), ("11", "integrity issues"), ("18", "open reviews")]
sx = 0.6
for value, label in stats:
    rect(slide, sx, 1.74, 1.55, 0.82, fill=CARD, line=BORDER)
    text(slide, sx + 0.14, 1.82, 1.3, 0.36, value, size=19, color=BRAND, bold=True)
    text(slide, sx + 0.14, 2.2, 1.32, 0.24, label, size=8.2, color=MUTED)
    sx += 1.68
bullets(slide, 0.6, 2.82, 6.7, 3.5, [
    ("Normalise on write. ", "Phone → +91…, price → rupees, area → sq ft, locality + pincode, consistent vocabulary."),
    ("Deduplicate with evidence. ", "Fingerprints + weighted scoring (price, area, address, references, source). Merge fills gaps and keeps an audit trail."),
    ("33 integrity rules. ", "Price vs locality ₹/sq ft band, rent-vs-sale confusion, pincode mismatch, impossible floors, BHK/area coherence, land/RERA checks, budgets."),
    ("Review queue, not silent guesses. ", "Uncertain records wait for a human decision; auto-merge is off by default."),
    ("Score the database. ", "Completeness 99 · validity 92 · uniqueness 92 · freshness 100 → 96/100, with scan history."),
], size=9.8, gap=8)
add_image(slide, "quality.png", 7.55, 1.68, 5.2, 5.06)
notes(slide, "Demo · Data quality (2 minutes): Open Data quality. Show the 96/100 ring and sub-scores, then the 14-day trend and issues-by-rule. Open a duplicate group (e.g., Kharadi triple) and merge with master selection; show one integrity item (e.g., 3 BHK in 380 sq ft / missing survey). Click Run scan to show live results. Message: 'the database cleans itself, and you decide the edge cases.'")

# =============================================================================
# 09 · MATCHING
# =============================================================================
slide = new_slide("Feature 04 · Matching", "Buyers matched to properties — with reasons, not a black box")
rect(slide, 0.6, 1.74, 6.7, 1.28, fill=BRAND, line=None)
text(slide, 0.86, 1.86, 1.85, 0.62, "98.6", size=32, color=WHITE, bold=True)
text(slide, 0.89, 2.48, 1.8, 0.28, "OUT OF 100", size=8, color=PALE, bold=True)
text(slide, 2.72, 1.88, 4.4, 0.3, "3 BHK in Viman Nagar · buyer budget ₹2.3 Cr", size=10.8, color=CREAM, bold=True)
chips = [("Within budget +25", 1.35), ("Locality match +25", 1.45), ("3 BHK as asked +15", 1.55)]
cxp = 2.72
for label, width in chips:
    chip(slide, cxp, 2.3, width, 0.32, label, fill="1B5A4B", color=CREAM, size=8, line="4F8A7B")
    cxp += width + 0.1
text(slide, 2.72, 2.7, 4.3, 0.24, "+ type, area, freshness, furnishing  →  explainable score", size=8, color=PALE)
bullets(slide, 0.6, 3.22, 6.7, 3.1, [
    ("Hard guards first. ", "Intent must match (buy↔sale, rent↔rent); budget above 125% is excluded; property type and locality overlap are enforced."),
    ("Weighted, transparent score. ", "Budget 25 · locality 25 · BHK 15 · type 10 · area 10 · freshness 10 · extras 5."),
    ("Reasons the owner can repeat. ", "“Within budget”, “Locality match”, “3 BHK as requested”, “Area fit”."),
    ("Simple workflow. ", "Suggested → Shared → Interested / Rejected / Visited — one click each; matches refresh automatically."),
], size=9.7, gap=8)
add_image(slide, "matches.png", 7.55, 1.68, 5.2, 5.06)
notes(slide, "Demo · Matching (1.5 minutes): Open Requirements → a buyer (e.g., Neha Agarwal, Kharadi/Viman Nagar, budget ₹2.3 Cr). Show the 98.6 match and the reasons. Explain the guards and weights briefly — the point is explainability, not magic. Show Share / Interested buttons, then the Matches page. Say: 'the owner can defend every recommendation to the buyer.'")

# =============================================================================
# 10 · ASK YOUR DATA
# =============================================================================
slide = new_slide("Feature 05 · Text-to-SQL", "Ask your data in plain English — safely")
bullets(slide, 0.6, 1.78, 6.7, 2.95, [
    ("Plain English → SQL → answer. ", "Results table, auto chart, CSV download, the exact SQL shown, and timing."),
    ("Read mode is locked down. ", "One SELECT · allow-listed tables and columns · forced LIMIT · read-only session · 8s timeout · optional read-only PostgreSQL role."),
    ("Change-data mode. ", "AI proposes a plan → owner sees current vs proposed values → confirms → parameterised apply → audit log. Mass edits are refused."),
    ("Helpful extras. ", "Saved queries; recent questions; rules-based answers for common questions even with no AI key."),
], size=9.9, gap=9)
rect(slide, 0.6, 5.0, 6.7, 1.36, fill=BRAND_SOFT, line="CFE2D9")
text(slide, 0.84, 5.12, 6.2, 0.24, "TRY IT IN THE DEMO", size=8.2, color=ACCENT, bold=True)
rich(slide, 0.84, 5.4, 6.25, 0.86, [
    {"runs": [("\u201cHow many active sale listings are there in Kothrud?\u201d", {"color": BRAND, "bold": True, "size": 10.5})], "space_after": 3},
    {"runs": [("\u201cAverage price per sq ft by locality for sale listings\u201d", {"color": BRAND, "bold": True, "size": 10.5})], "space_after": 0},
], spacing=1.1)
add_image(slide, "ask.png", 7.55, 1.68, 5.2, 5.06)
notes(slide, "Demo · Ask your data (1.5 minutes): Ask 'How many active sale listings are there in Kothrud?' then 'Average price per sq ft by locality for sale listings'. Point out the SQL, the guardrail notes, chart and CSV. Show a malicious question ('delete all properties') gets blocked, then mention the Change data mode preview → confirm. Message: business owners get answers without SQL skills; developers keep control.")

# =============================================================================
# 11 · DASHBOARD / OPERATIONS
# =============================================================================
slide = new_slide("Feature 06 · Operations", "The owner's cockpit: what needs attention, today")
bullets(slide, 0.6, 1.78, 6.7, 3.9, [
    ("Seven KPIs at a glance. ", "Active listings, new requirements, match suggestions, open reviews, messages today, AI processed, quality score."),
    ("Needs your attention. ", "Six action groups — resolve reviews, merge duplicates, complete details, verify listings, find matches, follow-ups due."),
    ("Trends & mix. ", "7-day listings and messages, status donut, top localities, recent activity, top matches."),
    ("Follow-ups. ", "Tasks with priority, due dates and overdue highlighting, linked to contacts."),
    ("Imports & exports. ", "CSV templates, WhatsApp chat export, filtered property CSV, website form leads — all in one pipeline."),
], size=10.0, gap=9)
chip(slide, 0.6, 5.85, 6.6, 0.42, "One screen answers: what changed, what is dirty, and what should I do next?", fill=BRAND_SOFT, color=BRAND, size=9)
add_image(slide, "dashboard.png", 7.55, 1.68, 5.2, 5.06)
notes(slide, "Demo · Overview (1.5 minutes): Start or return here. Show the KPIs and 'Needs your attention' — every row is clickable and leads to the fix. Mention charts and the quality card. Point out 3 follow-ups due and the imports/website-form flow. Message: the owner starts the day here and always knows what to do next.")

# =============================================================================
# 12 · CHANNELS & INTEGRATIONS
# =============================================================================
slide = new_slide("Channels & integrations", "Built for the tools the business already uses", "Provider-agnostic by design — swap AI or messaging providers without rewriting the app.")
items = [
    ("Meta WhatsApp Cloud API", "Live path verified", "Text, voice notes, media, templates, calling webhooks. Production needs: publish app, real business number, permanent token.", "Working"),
    ("Twilio Voice + WhatsApp", "Integration built", "Inbound/outbound calls, recordings → transcript → extraction; WhatsApp fallback. Needs a Twilio account + number.", "Needs account"),
    ("Website enquiry form", "Live", "POST /api/public/enquiry — honeypot, 5/IP/10 min, same Inbox + extraction pipeline; toggle in Settings.", "Working"),
    ("DeepSeek", "Working", "Extraction, reply drafting, call summaries and Text-to-SQL. Structured JSON, validated output, rules fallback.", "Working"),
    ("ElevenLabs", "STT works · TTS needs key permission", "Scribe transcribes Marathi/Hindi/English voice notes; multilingual TTS for spoken replies.", "Partial"),
    ("Data & local AI", "PostgreSQL 17 or SQLite", "Local-first storage; adapters for faster-whisper, AI4Bharat IndicTTS and Ollama/vLLM for on-device AI later.", "Ready"),
]
positions = [(0.6, 1.7), (4.69, 1.7), (8.78, 1.7), (0.6, 3.86), (4.69, 3.86), (8.78, 3.86)]
for (cx, cy), (title, sub, body, status) in zip(positions, items):
    rect(slide, cx, cy, 3.95, 2.0, fill=CARD, line=BORDER)
    text(slide, cx + 0.18, cy + 0.14, 2.7, 0.32, title, size=11.8, color=INK, bold=True)
    tone = SUCCESS if status == "Working" else (ACCENT if status in ("Partial", "Needs account") else BRAND)
    chip(slide, cx + 2.68, cy + 0.16, 1.1, 0.27, status, fill=SUCCESS_SOFT if status == "Working" else ACCENT_SOFT, color=tone, size=7.4)
    text(slide, cx + 0.18, cy + 0.52, 3.6, 0.26, sub, size=8.6, color=BRAND, bold=True)
    text(slide, cx + 0.18, cy + 0.82, 3.6, 1.05, body, size=8.8, color=MUTED, spacing=1.15)
rect(slide, 0.6, 6.08, 12.1, 0.68, fill=BRAND_SOFT, line="CFE2D9")
text(slide, 0.86, 6.2, 11.6, 0.44,
     "One rule: customer data stays local. Only the text/audio needed for a specific AI call leaves the laptop — and never for contacts marked personal.",
     size=10.4, color=BRAND, bold=True, anchor=MSO_ANCHOR.MIDDLE)
notes(slide, "Integrations (1 minute): Be honest about status: WhatsApp Cloud API and ElevenLabs STT are verified; TTS needs a permission toggle on the key; Twilio needs the client's account; Meta production needs publishing + real number. The architecture means these are configuration steps, not rebuilds. Mention website form and local-AI readiness.")

# =============================================================================
# 13 · SECURITY
# =============================================================================
slide = new_slide("Security & privacy", "Secure by architecture — the owner stays in control", "Local-first design, least-privilege exposure, and a human in the loop for every external action.")
sec = [
    ("Local-first", "Server binds to 127.0.0.1. Database, media, logs and backups live on the owner's laptop."),
    ("Keys protected", "API keys encrypted at rest (Settings) or in git-ignored .env; masked in every response; never sent to the browser."),
    ("Tunnel allow-list", "Only webhooks, health and the website form are public. Properties, contacts, settings, Ask, media and docs return 403 to outsiders."),
    ("Signed webhooks", "Meta X-Hub-Signature-256 and Twilio HMAC checked; unsigned public webhook traffic is refused (fail-closed)."),
    ("Guarded Text-to-SQL", "AST allow-list, single read-only SELECT, forced LIMIT, timeout, optional read-only DB role; writes need preview + confirmation."),
    ("Human in the loop", "Replies require approval; duplicate auto-merge is off; uncertain extractions go to review."),
    ("Personal-chat controls", "Intent gating, Mark as personal, optional keyword pre-filter — personal chat never reaches the AI."),
    ("Audit & recovery", "Audit log for edits/merges/extractions/SQL; one-click backups and a 14-day rolling backup script."),
]
positions = [(0.6, 1.68), (3.72, 1.68), (6.84, 1.68), (9.96, 1.68), (0.6, 3.7), (3.72, 3.7), (6.84, 3.7), (9.96, 3.7)]
for (cx, cy), (title, body) in zip(positions, sec):
    rect(slide, cx, cy, 2.95, 1.82, fill=CARD, line=BORDER)
    rect(slide, cx + 0.18, cy + 0.2, 0.28, 0.28, fill=BRAND, line=None, radius=0.2)
    text(slide, cx + 0.18, cy + 0.56, 2.6, 0.32, title, size=11.2, color=INK, bold=True)
    text(slide, cx + 0.18, cy + 0.9, 2.6, 0.84, body, size=8.5, color=MUTED, spacing=1.13)
rect(slide, 0.6, 5.78, 12.1, 0.98, fill=BRAND, line=None)
rich(slide, 0.9, 5.92, 11.5, 0.72, [
    {"runs": [("What leaves the laptop?  ", {"bold": True, "color": "D99A4E", "size": 11.5}),
              ("Only the message text or audio needed for a specific DeepSeek/ElevenLabs call. Not the database, not contacts, not personal chats.", {"color": CREAM, "size": 10.8})], "space_after": 0},
], anchor=MSO_ANCHOR.MIDDLE)
notes(slide, "Security (1.5 minutes): Lead with 'local-first' and the tunnel allow-list — this is usually the client's biggest worry. Explain that keys are encrypted and never shown to the browser, webhooks are signature-verified and fail closed, SQL is guarded, and no reply sends without approval. Mention personal-chat controls and audit/backups. Don't oversell: no multi-user login today; recommend BitLocker and a private repository. Offer SECURITY.md for their technical reviewer.")

# =============================================================================
# 14 · ROADMAP
# =============================================================================
slide = new_slide("Product roadmap", "What's shipped today, and what comes next", "The architecture is designed so each next step is an addition — not a rebuild.")
cols = [
    ("Shipped · v0.1", BRAND, BRAND_SOFT, [
        "WhatsApp text, voice notes, media; website form; Test Console",
        "DeepSeek extraction + reply drafting (en/hi/mr); rules fallback",
        "Dedupe & merge, 33 integrity rules, review queue, quality score",
        "Explainable matching; guarded Text-to-SQL with write previews",
        "Imports (CSV + WhatsApp export), exports, follow-ups, backups",
        "Security hardening, personal-chat controls, 412 tests",
    ]),
    ("Next · 30–60 days", ACCENT, ACCENT_SOFT, [
        "Live production WhatsApp: publish app, real business number, templates",
        "Calls page + call analytics; Twilio production setup",
        "WhatsApp template campaigns for the 24-hour window",
        "Local STT (faster-whisper) and Indic TTS (AI4Bharat) for on-device voice",
        "Document OCR: 7/12 extract, RERA certificate, sale deed photos",
        "Named tunnel + stable domain; automated backup schedule",
    ]),
    ("Later", "5B6F8A", "E9EEF5", [
        "Local LLM via Ollama/vLLM — fully offline extraction, replies and SQL",
        "Multi-user roles and a small office server",
        "Match feedback learning from interested/rejected outcomes",
        "Richer reports / PDF packs; mobile-friendly PWA",
        "Exotel / regional telephony adapter if preferred over Twilio",
        "Bhashini / IndicTrans for deeper language coverage",
    ]),
]
x = 0.6
for title, accent, soft, items in cols:
    rect(slide, x, 1.7, 3.95, 4.95, fill=CARD, line=BORDER)
    rect(slide, x, 1.7, 3.95, 0.1, fill=accent, line=None, shape=MSO_SHAPE.RECTANGLE)
    text(slide, x + 0.22, 1.95, 3.5, 0.36, title, size=15, color=accent, bold=True)
    yy = 2.45
    for item in items:
        rect(slide, x + 0.22, yy + 0.08, 0.09, 0.09, fill=accent, line=None, shape=MSO_SHAPE.OVAL)
        text(slide, x + 0.42, yy, 3.3, 0.62, item, size=8.9, color=INK, spacing=1.12)
        yy += 0.68
    x += 4.08
text(slide, 0.6, 6.78, 12.1, 0.28,
     "Today's AI (DeepSeek + ElevenLabs) and tomorrow's local models sit behind the same interfaces — switch providers in Settings, keep the workflow.",
     size=8.8, color=MUTED, italic=True)
notes(slide, "Roadmap (45 seconds): Be clear about what's shipped vs what needs accounts/approvals. The big next step is production WhatsApp (publish + real number + templates) and Twilio for calls; then local AI for privacy and cost. If the client asks about offline/on-prem AI, point to the roadmap: faster-whisper + AI4Bharat + Ollama behind the same interfaces.")

# =============================================================================
# 15 · DEMO FLOW
# =============================================================================
slide = new_slide("Live demo", "The 15-minute run-of-show", "Nine quick stops · app running at http://127.0.0.1:8787 · demo data loaded")
moments = [
    ("0:00", "Overview", "KPIs, Needs your attention, quality 96/100, trends."),
    ("1:30", "Inbox", "Sunita Patil (Marathi): extraction card, pending draft, Mark as personal."),
    ("4:00", "Test Console", "Send a new Baner 3 BHK message → DeepSeek extraction → property + draft."),
    ("6:30", "Properties", "Filters, full record, duplicate candidates, merge, verify."),
    ("8:00", "Data quality", "4 duplicate groups, 11 integrity issues, review queue, Run scan."),
    ("10:00", "Matches", "Buyer requirement → 98.6 score with reasons → share/interested."),
    ("11:30", "Ask your data", "Kothrud count, avg ₹/sq ft by locality; SQL + chart; guardrail demo."),
    ("13:00", "Ops & website", "Follow-ups, imports, website form endpoint, backups."),
    ("14:00", "Security & close", "Masked keys, tunnel scope, local-AI roadmap, next steps."),
]
positions = [(0.6, 1.72), (4.69, 1.72), (8.78, 1.72), (0.6, 3.28), (4.69, 3.28), (8.78, 3.28), (0.6, 4.84), (4.69, 4.84), (8.78, 4.84)]
for (cx, cy), (time_label, title, body) in zip(positions, moments):
    rect(slide, cx, cy, 3.95, 1.4, fill=CARD, line=BORDER)
    chip(slide, cx + 0.18, cy + 0.16, 0.7, 0.3, time_label, fill=BRAND, color=WHITE, size=8.6)
    text(slide, cx + 0.98, cy + 0.15, 2.8, 0.32, title, size=11.6, color=INK, bold=True)
    text(slide, cx + 0.18, cy + 0.6, 3.6, 0.68, body, size=8.9, color=MUTED, spacing=1.13)
rect(slide, 0.6, 6.42, 12.1, 0.55, fill=ACCENT_SOFT, line="EBCFA9")
text(slide, 0.86, 6.49, 11.6, 0.42,
     "If AI or internet fails: rules mode + Test Console keep the demo moving. Never attempt a live WhatsApp send for the first time in front of the client.",
     size=9.6, color="7A4A16", bold=True, anchor=MSO_ANCHOR.MIDDLE)
notes(slide, "Presenter cue: this is your run-of-show. Keep to ~15 minutes; leave 5+ minutes for questions. Before clicking anything: confirm the app is on Overview and the demo data is pristine. For the Test Console moment, have the message pre-typed in your notes. If DeepSeek is slow, tell the story of the pipeline while it processes; if it fails entirely, the rules mode still produces a result.")

# =============================================================================
# 16 · CLOSING
# =============================================================================
slide = prs.slides.add_slide(BLANK)
set_bg(slide, BRAND)
rect(slide, 10.2, -2.2, 5.6, 5.6, fill=BRAND2, line=None, shape=MSO_SHAPE.OVAL)
rect(slide, -1.8, 5.8, 3.8, 3.8, fill="0C4035", line=None, shape=MSO_SHAPE.OVAL)
text(slide, 0.8, 0.8, 8.5, 0.3, "THANK YOU", size=10.5, color="D99A4E", bold=True)
text(slide, 0.8, 1.3, 8.9, 1.7, "A clean property database.\nA desk that never forgets a lead.", size=34, color=WHITE, bold=True, spacing=1.05)
text(slide, 0.8, 3.25, 7.8, 0.62,
     "Capture every lead, understand it in the customer's language, trust the data, and act on it — all from one laptop.",
     size=13, color=PALE, spacing=1.25)
rect(slide, 0.8, 4.2, 11.7, 0.02, fill="3E7869", line=None, shape=MSO_SHAPE.RECTANGLE)
text(slide, 0.8, 4.42, 3.4, 0.28, "NEXT STEPS", size=9, color="D99A4E", bold=True)
next_steps = [
    ("01", "Refresh AI keys & publish WhatsApp", "Valid DeepSeek/ElevenLabs keys, Meta app live, real business number, permanent token."),
    ("02", "Connect calls & go-live data", "Twilio number + webhooks; PostgreSQL; import existing listings and chat exports."),
    ("03", "Move to local AI (optional)", "On-device STT/TTS/LLM via faster-whisper, AI4Bharat, Ollama — same app, more privacy."),
]
x = 0.8
for num, title, body in next_steps:
    rect(slide, x, 4.78, 3.72, 1.55, fill="134F43", line="2F6F5F")
    text(slide, x + 0.2, 4.92, 0.5, 0.3, num, size=13, color="D99A4E", bold=True)
    text(slide, x + 0.2, 5.24, 3.35, 0.34, title, size=10.6, color=WHITE, bold=True)
    text(slide, x + 0.2, 5.62, 3.35, 0.64, body, size=8.4, color=PALE, spacing=1.12)
    x += 3.9
text(slide, 0.8, 6.72, 7.0, 0.3, "MPK Property Desk  ·  Demo environment: http://127.0.0.1:8787", size=9.5, color=PALE)
text(slide, 8.2, 6.72, 4.3, 0.3, "Private & Confidential", size=9.5, color="8FB5AA", align=PP_ALIGN.RIGHT)
notes(slide, "Close (30 seconds): Restate the value in one sentence: clean property database + a desk that never forgets a lead. Then the three next steps: keys & WhatsApp publishing; Twilio + PostgreSQL + data import; optional local AI. Invite questions; offer a follow-up session for production cutover and staff training.")

prs.save(OUT)
print(f"Saved {OUT} with {len(prs.slides)} slides")
