from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "examples" / "documents"

DOCUMENTS = [
    (
        "fattura_ocr_001.jpg",
        "FATTURA COMMERCIALE",
        [
            "Numero fattura: F-2026-001",
            "Data emissione: 01/12/2026",
            "",
            "Fornitore: Alfa Demo S.r.l.",
            "Cliente: Beta Demo S.r.l.",
            "",
            "Servizi di consulenza informatica",
            "Imponibile: EUR 2.500,00",
            "IVA 22%: EUR 550,00",
            "Totale: EUR 3.050,00",
            "",
            "Scadenza pagamento: 31/12/2026",
            "Pagamento tramite bonifico bancario",
        ],
    ),
    (
        "invoice_ocr_001.png",
        "BUSINESS INVOICE",
        [
            "Invoice number: INV-2026-002",
            "Issue date: 05/12/2026",
            "",
            "Supplier: Alpha Demo Ltd.",
            "Customer: Beta Demo Ltd.",
            "",
            "Software development services",
            "Net amount: EUR 1,500.00",
            "VAT 20%: EUR 300.00",
            "Total amount: EUR 1,800.00",
            "",
            "Payment terms: 30 days",
            "Payment method: Bank transfer",
        ],
    ),
]


def generate_images() -> None:
    """Generate synthetic business images for OCR testing."""

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    title_font = ImageFont.load_default(size=48)
    body_font = ImageFont.load_default(size=34)
    footer_font = ImageFont.load_default(size=24)

    for filename, title, lines in DOCUMENTS:
        with Image.new("RGB", (1200, 1500), "white") as image:
            draw = ImageDraw.Draw(image)

            draw.rectangle(
                (0, 0, 1200, 150),
                fill="#183153",
            )

            draw.text(
                (60, 45),
                title,
                font=title_font,
                fill="white",
            )

            y = 200

            for line in lines:
                draw.text(
                    (60, y),
                    line,
                    font=body_font,
                    fill="black",
                )
                y += 65

            draw.line(
                (60, 1350, 1140, 1350),
                fill="#183153",
                width=3,
            )

            draw.text(
                (60, 1390),
                "EPOREDIA - FICTIONAL DATA FOR TESTING ONLY",
                font=footer_font,
                fill="#555555",
            )

            path = OUTPUT_DIR / filename

            if filename.endswith(".jpg"):
                image.save(path, quality=95)
            else:
                image.save(path)


if __name__ == "__main__":
    generate_images()
