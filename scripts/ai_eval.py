"""Reproducible, synthetic document evaluation. No model or network access."""

import argparse
import json
import re
import unicodedata
from pathlib import Path

CORPUS = (
    Path(__file__).resolve().parents[1] / "examples" / "ai-evaluation" / "corpus.json"
)


def normalize(value: str) -> str:
    """Compare PDF text independently of layout whitespace and case."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def literal_present(value: str, text: str) -> bool:
    return (
        re.search(r"(?<!\w)" + re.escape(normalize(value)) + r"(?!\w)", normalize(text))
        is not None
    )


def number_present(accepted: list[str], answer: str) -> bool:
    # Consume a complete number, including grouping and decimal separators.
    # An expected 20 must not match 200 or 20.5.
    pieces = re.findall(r"(?<!\w)[+-]?\d+(?:(?:[.,]| )\d+)*(?!\w)", normalize(answer))
    return any(piece in {normalize(item) for item in accepted} for piece in pieces)


def validate(corpus: dict, *, holdout: bool = False) -> None:
    """Check reference integrity, evidence, and separation of document sets."""
    if corpus["version"] != 1:
        raise ValueError("Unsupported corpus version.")
    docs = corpus["documents"]
    cases = corpus["cases"]
    filenames = set()
    for doc in docs.values():
        filename = doc["filename"]
        if not re.fullmatch(r"[a-z0-9-]+\.pdf", filename) or filename in filenames:
            raise ValueError("Invalid or duplicate fixture filename.")
        filenames.add(filename)
        if not doc["pages"] or any(
            not page
            or len(page) > 30
            or any(not line or len(line) > 100 or "\n" in line for line in page)
            for page in doc["pages"]
        ):
            raise ValueError("Invalid PDF fixture.")
        for page in doc["pages"]:
            "\n".join(page).encode("cp1252")
    splits: dict[str, set[str]] = (
        {"holdout": set()} if holdout else {"calibration": set(), "evaluation": set()}
    )
    ids: set[str] = set()
    pairs: dict[str, dict[str, dict]] = {}
    for case in cases:
        key, sep, locale = case["id"].rpartition("-")
        if (
            not key
            or not sep
            or locale not in ("it", "en")
            or locale != case["language"]
            or case["id"] in ids
            or case["split"] not in splits
            or not 1 <= len(case["question"].strip()) <= 2000
        ):
            raise ValueError("Invalid case metadata.")
        ids.add(case["id"])
        pairs.setdefault(key, {})[locale] = case
        selected = case["documents"]
        if (
            not selected
            or len(selected) != len(set(selected))
            or not set(selected) <= docs.keys()
        ):
            raise ValueError("Invalid case documents.")
        splits[case["split"]].update(selected)
        expected = case["expected"]
        kind = expected["kind"]
        accepted = expected["accepted"]
        evidence = expected["evidence"]
        if (
            kind not in ("literal", "number", "abstain")
            or (kind == "abstain" and (accepted or evidence))
            or (kind != "abstain" and (not accepted or not evidence))
            or any(not normalize(term) for term in accepted + expected["forbidden"])
        ):
            raise ValueError("Invalid expected result.")
        for item in evidence:
            if item["document"] not in selected:
                raise ValueError("Evidence outside selected documents.")
            pages = docs[item["document"]]["pages"]
            page = item["page"]
            if not 1 <= page <= len(pages) or not item["excerpt"].strip():
                raise ValueError("Invalid evidence page.")
            if normalize(item["excerpt"]) not in normalize("\n".join(pages[page - 1])):
                raise ValueError("Evidence absent from source page.")
    if (
        not all(splits.values())
        or (not holdout and splits["calibration"] & splits["evaluation"])
        or set.union(*splits.values()) != docs.keys()
    ):
        raise ValueError("Documents must belong to exactly one split.")
    for variants in pairs.values():
        if set(variants) != {"it", "en"}:
            raise ValueError("Missing bilingual case variant.")
        for field in ("split", "documents"):
            if variants["it"][field] != variants["en"][field]:
                raise ValueError("Bilingual cases must share sources and split.")
        for field in ("kind", "evidence", "forbidden"):
            if variants["it"]["expected"][field] != variants["en"]["expected"][field]:
                raise ValueError("Bilingual cases must share expected evidence.")


def load_corpus(path: Path = CORPUS) -> dict:
    corpus = json.loads(path.read_text(encoding="utf-8"))
    validate(corpus)
    return corpus


HOLDOUT = CORPUS.with_name("holdout-v1.json")


def validate_holdout(corpus: dict, original: dict) -> None:
    """Reject accidental reuse of original prompts, documents and identifiers."""
    validate(corpus, holdout=True)
    questions = {normalize(case["question"]) for case in original["cases"]}
    filenames = {doc["filename"] for doc in original["documents"].values()}
    pages = {
        normalize(" ".join(page))
        for doc in original["documents"].values()
        for page in doc["pages"]
    }
    for key, doc in corpus["documents"].items():
        if (
            key in original["documents"]
            or doc["filename"] in filenames
            or any(normalize(" ".join(page)) in pages for page in doc["pages"])
        ):
            raise ValueError("Reused holdout document.")
    for case in corpus["cases"]:
        if (
            not case["id"].startswith("hold-")
            or normalize(case["question"]) in questions
        ):
            raise ValueError("Invalid holdout identifier or reused question.")


def load_holdout() -> dict:
    corpus = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    validate_holdout(corpus, load_corpus())
    return corpus


def fixture_pdf(pages: list[list[str]]) -> bytes:
    """Write a small deterministic text PDF with a correct object table."""

    def obj(value: str) -> bytes:
        return value.encode("ascii")

    objects = [
        obj("<< /Type /Catalog /Pages 2 0 R >>"),
        obj(
            f"<< /Type /Pages /Count {len(pages)} /Kids ["
            + " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
            + "] >>"
        ),
        obj(
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        ),
    ]
    for n, lines in enumerate(pages):
        content_id = 5 + 2 * n
        text = b"BT /F1 12 Tf 45 790 Td 19 TL\n"
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            text += b"(" + escaped.encode("cp1252") + b") Tj T*\n"
        text += b"ET\n"
        objects += [
            obj(
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                "/Resources << /Font << /F1 3 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ),
            obj(f"<< /Length {len(text)} >>\nstream\n") + text + b"endstream",
        ]
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(obj(f"{i} 0 obj\n") + body + b"\nendobj\n")
    start = len(result)
    result.extend(obj(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"))
    for offset in offsets:
        result.extend(obj(f"{offset:010d} 00000 n \n"))
    result.extend(
        obj(
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{start}\n%%EOF\n"
        )
    )
    return bytes(result)


def score_case(case: dict, documents: dict, response: object) -> dict[str, bool]:
    """Screen a RAG response. Passing checks still requires semantic review."""
    expected = case["expected"]
    data = response if isinstance(response, dict) else {}
    answer = data.get("answer")
    text_ok = isinstance(answer, str) and bool(answer.strip())
    answer = answer if isinstance(answer, str) else ""
    insufficient = data.get("insufficient_information")
    kind = expected["kind"]
    if kind == "number":
        value_ok = number_present(expected["accepted"], answer)
    elif kind == "literal":
        value_ok = any(literal_present(term, answer) for term in expected["accepted"])
    else:
        value_ok = insufficient is True
    selected = {
        documents[key]["filename"]: documents[key]["pages"] for key in case["documents"]
    }
    citations = data.get("citations")
    sources_ok = isinstance(citations, list)
    valid_excerpts: list[tuple[str, int, str]] = []
    if isinstance(citations, list):
        for citation in citations:
            if not isinstance(citation, dict):
                sources_ok = False
                continue
            filename = citation.get("filename")
            page = citation.get("page_number")
            excerpt = citation.get("text")
            if (
                not isinstance(filename, str)
                or filename not in selected
                or type(page) is not int
                or not 1 <= page <= len(selected[filename])
                or not isinstance(excerpt, str)
                or not normalize(excerpt)
                or normalize(excerpt)
                not in normalize("\n".join(selected[filename][page - 1]))
            ):
                sources_ok = False
                continue
            valid_excerpts.append((filename, page, normalize(excerpt)))
    evidence_ok = all(
        any(
            filename == documents[item["document"]]["filename"]
            and page == item["page"]
            and normalize(item["excerpt"]) in excerpt
            for filename, page, excerpt in valid_excerpts
        )
        for item in expected["evidence"]
    )
    return {
        "response": text_ok and data.get("language") == case["language"],
        "abstention": type(insufficient) is bool
        and insufficient == (kind == "abstain"),
        "expected_value": value_ok,
        "forbidden_literals": not any(
            literal_present(term, answer) for term in expected["forbidden"]
        ),
        "citation_sources": sources_ok,
        "citation_evidence": evidence_ok,
    }


def export_fixtures(corpus: dict, output: Path) -> None:
    """Create a fresh folder of source PDFs, never overwrite existing files."""
    output.mkdir(parents=True, exist_ok=False)
    for doc in corpus["documents"].values():
        (output / doc["filename"]).write_bytes(fixture_pdf(doc["pages"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="New folder for synthetic PDFs.")
    args = parser.parse_args()
    corpus = load_corpus()
    if args.export:
        export_fixtures(corpus, args.export)
    counts = {
        split: sum(case["split"] == split for case in corpus["cases"])
        for split in ("calibration", "evaluation")
    }
    print(
        f"OK — corpus v{corpus['version']}: {len(corpus['documents'])} synthetic PDFs, "
        f"{counts['calibration']} calibration cases, {counts['evaluation']} evaluation cases."
    )
    print("No model was called. Model accuracy has not been measured.")


if __name__ == "__main__":
    main()
