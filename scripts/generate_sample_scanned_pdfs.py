from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "examples" / "documents"


def draw_scanned_page(
    pdf: canvas.Canvas,
    filename: str,
) -> None:
    """Add an image-only page to a PDF."""

    width, height = A4

    pdf.drawImage(
        str(OUTPUT_DIR / filename),
        35,
        35,
        width=width - 70,
        height=height - 70,
        preserveAspectRatio=True,
        anchor="c",
    )

    pdf.showPage()


def generate_scanned_pdf() -> None:
    """Generate a PDF containing scanned business documents."""

    pdf = canvas.Canvas(
        str(OUTPUT_DIR / "scanned_invoices.pdf"),
        pagesize=A4,
        invariant=1,
    )

    pdf.setTitle("Synthetic Scanned Invoices")
    pdf.setAuthor("EporedIA")

    draw_scanned_page(pdf, "fattura_ocr_001.jpg")
    draw_scanned_page(pdf, "invoice_ocr_001.png")

    pdf.save()


def generate_mixed_pdf() -> None:
    """Generate a PDF containing digital, scanned and blank pages."""

    pdf = canvas.Canvas(
        str(OUTPUT_DIR / "mixed_document.pdf"),
        pagesize=A4,
        invariant=1,
    )

    pdf.setTitle("Synthetic Mixed Business Document")
    pdf.setAuthor("EporedIA")

    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(40, 780, "Business Document Summary")

    pdf.setFont("Helvetica", 12)
    pdf.drawString(40, 740, "Reference: MIX-2026-001")
    pdf.drawString(40, 710, "The following page contains a scanned invoice.")

    pdf.showPage()

    draw_scanned_page(pdf, "fattura_ocr_001.jpg")

    pdf.showPage()

    pdf.save()


if __name__ == "__main__":
    generate_scanned_pdf()
    generate_mixed_pdf()
