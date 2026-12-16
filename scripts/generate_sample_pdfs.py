from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "examples" / "documents"
AUTHOR = "EporedIA - Synthetic Business Documents"


DOCUMENTS = [
    (
        "fattura_001.pdf",
        "Fattura commerciale",
        [
            [
                "Fattura numero: F-2026-001",
                "Data emissione: 01/12/2026",
                "Fornitore: Alfa Demo S.r.l.",
                "Cliente: Beta Demo S.r.l.",
                "",
                "Servizi di consulenza informatica",
                "Imponibile: EUR 2.500,00",
                "IVA 22%: EUR 550,00",
                "Totale fattura: EUR 3.050,00",
                "",
                "Scadenza pagamento: 31/12/2026",
                "Modalita di pagamento: bonifico bancario",
            ]
        ],
    ),
    (
        "contratto_fornitura_001.pdf",
        "Contratto di fornitura",
        [
            [
                "Contratto numero: CF-2026-001",
                "Fornitore: Alfa Demo S.r.l.",
                "Cliente: Beta Demo S.r.l.",
                "",
                "Articolo 1 - Oggetto del contratto",
                "Fornitura di servizi di assistenza informatica.",
                "",
                "Articolo 2 - Durata",
                "Il contratto ha una durata di 12 mesi.",
                "Decorrenza: 01/01/2027.",
                "Scadenza: 31/12/2027.",
            ],
            [
                "Articolo 3 - Condizioni economiche",
                "Canone mensile: EUR 1.200,00 oltre IVA.",
                "",
                "Articolo 4 - Condizioni di pagamento",
                "Il pagamento deve avvenire entro 60 giorni",
                "dalla data di emissione della fattura.",
                "",
                "Articolo 5 - Recesso",
                "Il preavviso richiesto e di 90 giorni.",
            ],
        ],
    ),
    (
        "purchase_order_001.pdf",
        "Purchase Order",
        [
            [
                "Purchase order: PO-2026-001",
                "Supplier: Alpha Demo Ltd.",
                "Customer: Beta Demo Ltd.",
                "",
                "Product: Business laptop",
                "Quantity: 10",
                "Unit price: EUR 750.00",
                "Total net amount: EUR 7,500.00",
                "",
                "Expected delivery: 20/12/2026",
                "Payment terms: 30 days from invoice date.",
            ]
        ],
    ),
    (
        "business_report_001.pdf",
        "Quarterly Business Report",
        [
            [
                "Reporting period: Q3 2026",
                "Company: Alpha Demo Ltd.",
                "",
                "Revenue: EUR 250,000.00",
                "Operating costs: EUR 175,000.00",
                "Operating profit: EUR 75,000.00",
                "Operating margin: 30%",
                "",
                "Number of customers: 120",
                "New customers: 18",
                "Customer retention rate: 92%",
            ],
            [
                "Management summary",
                "",
                "Revenue increased by 10% compared with Q2 2026.",
                "Operating costs increased by 4%.",
                "",
                "Next quarter objectives:",
                "Increase customer retention to 95%.",
                "Reduce operating costs by 5%.",
                "Acquire 20 new customers.",
            ],
        ],
    ),
    (
        "procedura_aziendale_001.pdf",
        "Procedura di gestione degli acquisti",
        [
            [
                "Codice procedura: PA-001",
                "Versione: 1.0",
                "",
                "1. Il dipendente presenta una richiesta di acquisto.",
                "2. Il responsabile verifica la disponibilita di budget.",
                "3. L'ufficio acquisti seleziona il fornitore.",
                "4. Il responsabile autorizza l'ordine.",
                "5. L'amministrazione registra la fattura.",
                "",
                "Gli acquisti superiori a EUR 5.000,00",
                "richiedono l'approvazione della direzione.",
            ]
        ],
    ),
]


def generate_documents() -> None:
    """Generate synthetic business PDF documents."""

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for filename, title, pages in DOCUMENTS:
        pdf = canvas.Canvas(
            str(OUTPUT_DIR / filename),
            pagesize=A4,
            invariant=1,
        )

        pdf.setTitle(title)
        pdf.setAuthor(AUTHOR)
        pdf.setSubject("Synthetic document for EporedIA testing")

        width, height = A4

        for page_number, lines in enumerate(pages, start=1):
            pdf.setFillColor(colors.HexColor("#183153"))
            pdf.rect(0, height - 90, width, 90, fill=1, stroke=0)

            pdf.setFillColor(colors.white)
            pdf.setFont("Helvetica-Bold", 20)
            pdf.drawString(40, height - 40, title)

            pdf.setFont("Helvetica", 10)
            pdf.drawString(
                40,
                height - 65,
                "EporedIA | Synthetic business document",
            )

            pdf.setFillColor(colors.black)
            pdf.setFont("Helvetica", 12)

            y = height - 130

            for line in lines:
                pdf.drawString(40, y, line)
                y -= 22

            pdf.setFillColor(colors.grey)
            pdf.setFont("Helvetica", 9)
            pdf.drawString(40, 35, "FICTIONAL DATA - FOR TESTING ONLY")
            pdf.drawRightString(
                width - 40,
                35,
                f"{page_number} / {len(pages)}",
            )

            pdf.showPage()

        pdf.save()


if __name__ == "__main__":
    generate_documents()
