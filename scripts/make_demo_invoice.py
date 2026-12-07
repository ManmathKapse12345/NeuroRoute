"""Draw the demo invoice for the image-question moment (added 2026-12-07; strategy row 20).

Acme Cloud and the customer are made up (the demo company of this repo). Every line follows the
handbook (backend/data/corpus): Pro at ₹4,999 a month, extra users at ₹399, a service credit taken
off before GST, and 18% GST. The arithmetic is done here, once, so the picture is internally right;
the demo then asks why it is more than the Pro price, which needs the picture and the handbook.

Run from the repo root: python scripts/make_demo_invoice.py
Writes frontend/public/demo/acme-invoice.png (Pillow; a dev-only dependency).
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "frontend" / "public" / "demo" / "acme-invoice.png"
FONT_DIR = Path("C:/Windows/Fonts")  # Segoe UI has the rupee sign; elsewhere Pillow's default font

PLAN, EXTRA_USERS, USER_PRICE, CREDIT, GST_RATE = 4999, 2, 399, 500, 0.18


def font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    path = FONT_DIR / ("segoeuib.ttf" if bold else "segoeui.ttf")
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size)


def rupees(value: float) -> str:
    """Indian digit grouping: 6,250.46 and 1,29,990."""
    whole, paise = f"{value:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join([*groups, tail]) + ("" if paise == "00" else f".{paise}")


def main() -> None:
    users = EXTRA_USERS * USER_PRICE
    taxable = PLAN + users - CREDIT
    gst = round(taxable * GST_RATE, 2)
    total = taxable + gst
    lines = [
        ("Pro plan, monthly (1 Nov to 30 Nov 2026)", rupees(PLAN)),
        (f"Extra users: {EXTRA_USERS} × {rupees(USER_PRICE)}", rupees(users)),
        ("Service credit (October uptime)", f"−{rupees(CREDIT)}"),
        ("Taxable amount", rupees(taxable)),
        ("GST 18% (CGST 9% + SGST 9%)", rupees(gst)),
    ]

    image = Image.new("RGB", (900, 640), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 900, 90), fill="#0f2a44")
    draw.text((40, 24), "Acme Cloud", font=font(34, bold=True), fill="white")
    draw.text((640, 34), "TAX INVOICE", font=font(22, bold=True), fill="#9cc7ee")
    issued = "Invoice ACME-2026-11-0412 · issued 1 Dec 2026"
    draw.text((40, 115), issued, font=font(18), fill="#334")
    draw.text((40, 145), "Billed to: Example Labs Pvt Ltd, Bengaluru", font=font(18), fill="#334")

    y = 210
    draw.line((40, y - 12, 860, y - 12), fill="#ccd", width=2)
    for n, (label, amount) in enumerate(lines):
        bold = label == "Taxable amount"
        draw.text((40, y), label, font=font(20, bold=bold), fill="#111")
        width = draw.textlength(amount, font=font(20, bold=bold))
        draw.text((860 - width, y), amount, font=font(20, bold=bold), fill="#111")
        y += 52 if n == 2 else 46
        if n == 2:
            draw.line((40, y - 16, 860, y - 16), fill="#ccd", width=1)
    draw.line((40, y, 860, y), fill="#0f2a44", width=3)
    big = font(28, bold=True)
    draw.text((40, y + 18), "Total due", font=big, fill="#0f2a44")
    width = draw.textlength(rupees(total), font=big)
    draw.text((860 - width, y + 18), rupees(total), font=big, fill="#0f2a44")
    note = "Illustrative invoice for the NeuroRoute demo. Not a real company."
    draw.text((40, 590), note, font=font(14), fill="#889")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    image.save(OUT, optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size:,} bytes); total Rs {total:.2f}")


if __name__ == "__main__":
    main()
