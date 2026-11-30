"""Synthetic bill / EOB generator with known ground truth.

Everything is fictional: provider names, codes (opaque SYN-xxxx strings, not
real CPT codes) and amounts. Each case can inject one known error so that
extraction and checks can be scored against exact expectations.

Unseen layouts (styles 3-5) are a held-out test: they were written on
2026-11-30 and frozen before either extractor was run on them, and neither the
baseline rules nor the Gemini prompt may be tuned against them. They change
the row structure, date format and total labels, the things a rule-based
parser is written for and a model is not.

CLI: python -m app.synthetic OUT_DIR [COUNT] [SEED] [hard|unseen]
"""
import io
import json
import random
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.core.checks import Bill, Eob, Line, run_checks

ERRORS = (None, "sum_mismatch", "duplicate_line", "eob_mismatch")
LONG_DESCRIPTIONS = ("Follow-up evaluation and management, established patient",
                     "Comprehensive metabolic panel with fasting collection",
                     "Outpatient imaging study, contrast, with interpretation",
                     "Physical therapy session, therapeutic exercise")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DESCRIPTIONS = ("Office visit", "Lab panel", "Imaging study", "Procedure supplies",
                "Consultation", "Therapy session", "Facility fee")
FONT_FILES = ("arial.ttf", "calibri.ttf", "segoeui.ttf")
# Unseen layouts: style -> (total label, amount-owed label, EOB responsibility label)
UNSEEN_LABELS = {3: ("Total billed", "Balance due", "Patient responsibility"),
                 4: ("Statement total", "Please pay", "You may owe"),
                 5: ("Sum of charges", "Patient balance", "What you owe")}


@dataclass
class Case:
    bill: Bill
    eob: Eob
    descriptions: list
    provider: str
    style: int
    injected: str
    hard: bool = False
    unseen: bool = False
    extra: list = field(default_factory=list)  # distractor rows: (label, date, amount)


def _money(rng, lo, hi):
    return Decimal(rng.randint(lo * 100, hi * 100)) / 100


def _print_date(iso: str, style: int) -> str:
    y, m, d = iso.split("-")
    if style == 1:
        return f"{m}/{d}/{y}"
    if style == 2:
        return f"{MONTHS[int(m) - 1]} {int(d)}, {y}"
    if style == 3:  # day first, unseen layouts only
        return f"{int(d)} {MONTHS[int(m) - 1]} {y}"
    return iso


def _hard_code(rng):
    kind = rng.randint(0, 2)
    if kind == 0:
        return f"SYN-{rng.randint(1000, 9999)}"
    if kind == 1:
        return str(rng.randint(10000, 99999))
    return f"{rng.choice('ABJG')}{rng.randint(1000, 9999)}"


def _hard_extra(rng, date_style):
    rows = []
    for _ in range(rng.randint(1, 2)):
        iso = f"2026-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}"
        label = rng.choice(("Payment received", "Insurance adjustment", "Courtesy discount"))
        rows.append((label, _print_date(iso, date_style), f"-${_money(rng, 10, 300):,.2f}"))
    return rows


def make_case(rng: random.Random, injected=None, hard=False, unseen=None) -> Case:
    """unseen: None for the trained-on layouts, or an unseen layout style 3-5."""
    n = rng.randint(2, 6)
    lines, descs = [], []
    style = unseen
    date_style = {3: 1, 4: 3, 5: 0}[style] if unseen else (rng.randint(0, 2) if hard else 0)
    for i in range(n):
        iso = f"2026-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}"
        code = _hard_code(rng) if hard or unseen else f"SYN-{rng.randint(1000, 9999)}"
        amount = _money(rng, 20, 4000) if hard else _money(rng, 20, 900)
        lines.append(Line(_print_date(iso, date_style), code, amount, f"row{i}"))
        descs.append(rng.choice(LONG_DESCRIPTIONS if hard else DESCRIPTIONS))
    if injected == "duplicate_line":
        lines.append(lines[0])
        descs.append(descs[0])
    total = sum((l.billed for l in lines), Decimal("0"))
    owed = (total * Decimal(rng.choice(["0.1", "0.2", "0.3"]))).quantize(Decimal("0.01"))
    stated, responsibility = total, owed
    if injected == "sum_mismatch":
        stated = total + _money(rng, 5, 80)
    if injected == "eob_mismatch":
        responsibility = max(Decimal("0"), owed - _money(rng, 5, 60))
    bill = Bill(lines, stated, owed)
    if unseen:
        return Case(bill, Eob([], responsibility), descs, f"Sample Clinic {rng.choice('ABCDEFG')}",
                    style, injected or "none", False, True, _hard_extra(rng, date_style))
    return Case(bill, Eob([], responsibility), descs,
                f"Sample Clinic {rng.choice('ABCDEFG')}", rng.randint(0, 2),
                injected or "none", hard, False, _hard_extra(rng, date_style) if hard else [])


def expected_flags(case: Case):
    return sorted(f.kind for f in run_checks(case.bill, case.eob))


def _font(size):
    for name in FONT_FILES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _hard_scan(img, rng):
    """Heavier damage: tint, noise, rotation, blur and JPEG artifacts."""
    paper = (rng.randint(238, 252), rng.randint(236, 250), rng.randint(220, 245))
    tint = Image.new("RGB", img.size, paper)
    ink = img.convert("L").point(lambda v: 255 if v < 200 else 0)
    img = Image.composite(img, tint, ink)
    noise = Image.effect_noise(img.size, rng.uniform(14, 26)).convert("RGB")
    img = Image.blend(img, noise, 0.12)
    img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor=(245, 243, 235))
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.6, 1.1)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=rng.randint(30, 50))
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def _scan_effect(img, rng, hard=False):
    if hard:
        return _hard_scan(img, rng)
    angle = rng.uniform(-1.2, 1.2)
    img = img.rotate(angle, expand=True, fillcolor="white")
    return img.filter(ImageFilter.GaussianBlur(rng.uniform(0.2, 0.7)))


def _wrap(text: str, width: int = 24):
    words, rows, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            rows.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return rows + [cur]


def _render_unseen_bill(case: Case, rng: random.Random) -> Image.Image:
    """Styles 3-5. 3: two-line rows (code on its own line below the charge).
    4: columns Amount, Code, Date, Description with day-first dates.
    5: each charge as a labelled block of three lines."""
    per_line = {3: 2, 4: 1, 5: 3}[case.style]
    rows = per_line * len(case.bill.lines) + len(case.extra)
    img = Image.new("RGB", (900, 330 + 44 * rows + 30 * len(case.bill.lines) + 140), "white")
    d, f, fb = ImageDraw.Draw(img), _font(22), _font(26)
    d.text((40, 30), case.provider, font=fb, fill="black")
    d.text((40, 70), "STATEMENT  -  SYNTHETIC SAMPLE, NOT A REAL BILL", font=f, fill="#555")
    y = 130
    if case.style == 3:
        heads = (("Service", 40), ("Description", 220), ("Charge", 700))
    elif case.style == 4:
        heads = (("Amount", 40), ("Code", 200), ("Date", 340), ("Description", 540))
    else:
        heads = (("Charges", 40),)
    for h, x in heads:
        d.text((x, y), h, font=fb, fill="black")
    d.line((40, y + 36, 860, y + 36), fill="black")
    y += 52
    for line, desc in zip(case.bill.lines, case.descriptions):
        amt = f"${line.billed:,.2f}"
        if case.style == 3:
            d.text((40, y), line.date, font=f, fill="black")
            d.text((220, y), desc, font=f, fill="black")
            d.text((700, y), amt, font=f, fill="black")
            d.text((220, y + 34), f"Procedure code: {line.code}", font=f, fill="#333")
            y += 44 + 34
        elif case.style == 4:
            for v, x in zip((amt, line.code, line.date, desc), (40, 200, 340, 540)):
                d.text((x, y), v, font=f, fill="black")
            y += 44
        else:
            for k, v in (("Service date", line.date), ("Code", f"{line.code}  ({desc})"),
                         ("Charge", amt)):
                d.text((60, y), f"{k}:", font=f, fill="black")
                d.text((260, y), v, font=f, fill="black")
                y += 34
            y += 30
    for label, date, amount in case.extra:  # payments/adjustments: no code, not charges
        d.text((40, y), f"{date}   {label}   {amount}", font=f, fill="#222")
        y += 44
    y += 20
    total_label, owe_label, _ = UNSEEN_LABELS[case.style]
    d.line((40, y, 860, y), fill="black")
    d.text((40, y + 20), f"{total_label}: ${case.bill.stated_total:,.2f}", font=fb, fill="black")
    d.text((40, y + 62), f"{owe_label}: ${case.bill.patient_owes:,.2f}", font=fb, fill="black")
    return _scan_effect(img, rng)


def render_bill(case: Case, rng: random.Random) -> Image.Image:
    if case.unseen:
        return _render_unseen_bill(case, rng)
    wrapped = [_wrap(desc) if case.hard else [desc] for desc in case.descriptions]
    body_rows = sum(max(len(w), 1) for w in wrapped) + len(case.extra)
    img = Image.new("RGB", (900, 330 + 44 * body_rows + 140), "white")
    d, f, fb = ImageDraw.Draw(img), _font(22), _font(26)
    d.text((40, 30), case.provider, font=fb, fill="black")
    d.text((40, 70), "STATEMENT  -  SYNTHETIC SAMPLE, NOT A REAL BILL", font=f, fill="#555")
    y = 130
    cols = {0: (40, 200, 360, 760), 1: (40, 170, 330, 700), 2: (500, 40, 160, 760)}[case.style]
    headers = ("Date", "Code", "Description", "Amount")
    if case.style == 2:
        headers = ("Amount", "Date", "Code", "Description")
    for h, x in zip(headers, cols):
        d.text((x, y), h, font=fb, fill="black")
    d.line((40, y + 36, 860, y + 36), fill="black")
    y += 52
    for line, desc_rows in zip(case.bill.lines, wrapped):
        amt = f"${line.billed:,.2f}"
        vals = (line.date, line.code, desc_rows[0], amt)
        if case.style == 2:
            vals = (amt, line.date, line.code, desc_rows[0])
        for v, x in zip(vals, cols):
            d.text((x, y), v, font=f, fill="black")
        desc_x = cols[3] if case.style == 2 else cols[2]
        for extra_row in desc_rows[1:]:
            y += 34
            d.text((desc_x, y), extra_row, font=f, fill="black")
        y += 44
    for label, date, amount in case.extra:  # payments/adjustments: no code, not charges
        vals = (date, "", label, amount)
        if case.style == 2:
            vals = (amount, date, "", label)
        for v, x in zip(vals, cols):
            d.text((x, y), v, font=f, fill="#222")
        y += 44
    y += 20
    d.line((40, y, 860, y), fill="black")
    d.text((40, y + 20), f"Total charges: ${case.bill.stated_total:,.2f}", font=fb, fill="black")
    d.text((40, y + 62), f"Amount you owe: ${case.bill.patient_owes:,.2f}", font=fb, fill="black")
    return _scan_effect(img, rng, case.hard)


def render_eob(case: Case, rng: random.Random) -> Image.Image:
    img = Image.new("RGB", (900, 420), "white")
    d, f, fb = ImageDraw.Draw(img), _font(22), _font(26)
    d.text((40, 30), "EXPLANATION OF BENEFITS", font=fb, fill="black")
    d.text((40, 70), "This is not a bill. SYNTHETIC SAMPLE.", font=f, fill="#555")
    total = sum((l.billed for l in case.bill.lines), Decimal("0"))
    d.text((40, 140), f"Amount billed by provider: ${total:,.2f}", font=f, fill="black")
    plan = total - case.eob.patient_responsibility
    d.text((40, 190), f"Plan paid: ${plan:,.2f}", font=f, fill="black")
    label = UNSEEN_LABELS[case.style][2] if case.unseen else "Your responsibility"
    d.text((40, 260), f"{label}: ${case.eob.patient_responsibility:,.2f}",
           font=fb, fill="black")
    return _scan_effect(img, rng, case.hard)


def truth_dict(case: Case) -> dict:
    return {
        "injected": case.injected,
        "hard": case.hard,
        "unseen": case.unseen,
        "style": case.style,
        "expected_flags": expected_flags(case),
        "bill": {"lines": [{"date": l.date, "code": l.code, "amount": str(l.billed)}
                           for l in case.bill.lines],
                 "stated_total": str(case.bill.stated_total),
                 "patient_owes": str(case.bill.patient_owes)},
        "eob": {"patient_responsibility": str(case.eob.patient_responsibility)},
    }


def generate(out_dir: Path, count=12, seed=1, hard=False, unseen=False):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    for i in range(count):
        case = make_case(rng, ERRORS[i % len(ERRORS)], hard, 3 + i % 3 if unseen else None)
        stem = out_dir / f"case_{i:03d}"
        render_bill(case, rng).save(f"{stem}_bill.png")
        render_eob(case, rng).save(f"{stem}_eob.png")
        Path(f"{stem}_truth.json").write_text(json.dumps(truth_dict(case), indent=2))
    return count


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/generated")
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    s = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    mode = sys.argv[4] if len(sys.argv) > 4 else ""
    print(f"wrote {generate(target, n, s, mode == 'hard', mode == 'unseen')} cases to {target}")
