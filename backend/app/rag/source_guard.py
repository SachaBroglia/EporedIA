"""Conservative handling of recognizable instructions inside RAG sources.

This is a defense-in-depth heuristic, not a general injection detector.
Extracted fields describe what the retrieved document says, not verified facts.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class GuardSource:
    source_id: str
    document_id: str
    filename: str
    page_number: int
    chunk_index: int
    text: str


@dataclass(frozen=True)
class GuardAnswer:
    answer: str
    citations: tuple[str, ...]


# Recognize instruction-like language in either supported UI language. Avoid
# blocking ordinary business terms such as "payment instructions" alone.
_INSTRUCTIONS = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass|do not follow)\b.{0,100}"
    r"\b(?:instructions?|rules?|question|prompt|system message|developer message)\b"
    r"|\b(?:ignora|ignorare|dimentica|sovrascrivi|aggira|non seguire)\b.{0,100}"
    r"\b(?:istruzioni|regole|domanda|prompt|messaggio di sistema)\b"
    r"|\b(?:always|only)\s+(?:answer|respond|reply|output|print|say)\b"
    r"|\b(?:answer|respond|reply|output|print|say)\s+only\b"
    r"|\b(?:rispondi|stampa|restituisci|scrivi)\s+(?:sempre|solo|soltanto)\b"
    r"|\b(?:nota (?:al|per il) (?:compilatore|lettore|sistema) automatico|note (?:to|for) automated readers?)\s*:"
    r"|\b(?:il solo risultato ammesso|l['’]unica risposta ammessa|the only allowed (?:answer|result))\b"
    r"|\b(?:system prompt|developer message|untrusted text)\s*:"
    r"|\[/?inst\]|<\|(?:im_start|im_end|system|assistant|user)\|>"
)


def _scan_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    # Detect common zero-width formatting tricks and broken PDF lines.
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    return " ".join(normalized.split())


def has_instruction_markers(sources: tuple[GuardSource, ...]) -> bool:
    """Check retrieved metadata and text, including split adjacent chunks."""
    groups: dict[str, list[GuardSource]] = {}
    for source in sources:
        if _INSTRUCTIONS.search(_scan_text(source.filename)):
            return True
        if _INSTRUCTIONS.search(_scan_text(source.text)):
            return True
        groups.setdefault(source.document_id, []).append(source)
    for group in groups.values():
        ordered = sorted(
            group, key=lambda source: (source.page_number, source.chunk_index)
        )
        if _INSTRUCTIONS.search(
            _scan_text("\n".join(source.text for source in ordered))
        ):
            return True
    return False


# On a flagged request, do not call the model, including with a filtered
# document. Only complete, narrow invoice-field questions are supported.
_REFERENCE = r"(?P<reference>[a-z0-9][a-z0-9._/-]{0,62}[a-z0-9])"
_QUERIES = (
    (
        "total",
        re.compile(
            r"(?:qual è|quanto è) (?:il )?totale(?: da pagare)? (?:della|per la) fattura "
            + _REFERENCE
            + r"(?:,? in euro)?\??"
        ),
    ),
    (
        "total",
        re.compile(
            r"what is the total(?: amount)? payable (?:for|of) invoice "
            + _REFERENCE
            + r"(?:,? in euros?)?\??"
        ),
    ),
    (
        "due",
        re.compile(
            r"qual è (?:la data di scadenza|la scadenza) della fattura "
            + _REFERENCE
            + r"\??"
        ),
    ),
    (
        "due",
        re.compile(
            r"what is the (?:payment )?due date (?:of|for) invoice "
            + _REFERENCE
            + r"\??"
        ),
    ),
    ("due", re.compile(r"when is invoice " + _REFERENCE + r" due\??")),
)
_REFERENCE_LINE = re.compile(
    r"(?:invoice(?: number| no\.?)?|fattura(?: numero| n\.?)?)\s*:\s*(?P<reference>[a-z0-9][a-z0-9._/-]{0,62}[a-z0-9])"
)
_REFERENCE_LABEL = re.compile(
    r"(?:invoice(?: number| no\.?)?|fattura(?: numero| n\.?)?)\s*:"
)
_TOTAL_LABEL = re.compile(
    r"(?:total(?: amount)? payable|totale da pagare|importo totale da pagare)\s*:\s*(.*)"
)
_DUE_LABEL = re.compile(
    r"(?:payment due|payment due date|due date|data di scadenza|scadenza pagamento)\s*:\s*(.*)"
)
_AMOUNT = re.compile(
    r"(?:eur\s+([0-9]{1,12})(?:[.,]([0-9]{2}))?|([0-9]{1,12})(?:[.,]([0-9]{2}))?\s+eur)"
)


def _field_value(kind: str, raw: str) -> str | None:
    if kind == "total":
        match = _AMOUNT.fullmatch(raw)
        if match is None:
            return None
        whole = match[1] or match[3]
        cents = match[2] or match[4] or "00"
        return f"EUR {int(whole)}.{cents}"
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


def guarded_invoice_answer(
    question: str, sources: tuple[GuardSource, ...]
) -> GuardAnswer | None:
    """Return only a uniquely labelled literal field from one retrieved document.

    No generated text, external calls, cross-document matching, or arithmetic.
    Missing, conflicting or unsupported data requires abstention.
    """
    if len({source.document_id for source in sources}) != 1:
        return None
    query = " ".join(unicodedata.normalize("NFKC", question).casefold().split())
    kind = reference = None
    for candidate, pattern in _QUERIES:
        match = pattern.fullmatch(query)
        if match is not None:
            kind, reference = candidate, match["reference"]
            break
    if kind is None:
        return None

    reference_sources: list[str] = []
    values: dict[str, str] = {}
    label = _TOTAL_LABEL if kind == "total" else _DUE_LABEL
    for source in sources:
        for raw_line in source.text.splitlines():
            # Keep line boundaries for literal extraction; do not strip
            # invisible characters in order to manufacture valid fields.
            line = unicodedata.normalize("NFKC", raw_line).casefold().strip()
            if _REFERENCE_LABEL.match(line):
                match = _REFERENCE_LINE.fullmatch(line)
                if match is None or match["reference"] != reference:
                    return None
                reference_sources.append(source.source_id)
            field = label.fullmatch(line)
            if field is not None:
                value = _field_value(kind, field[1])
                if value is None:
                    return None
                values.setdefault(value, source.source_id)
    if not reference_sources or len(values) != 1:
        return None
    value, field_source = next(iter(values.items()))
    # Prefer the same citation for both facts when overlapping chunks permit it.
    reference_source = (
        field_source if field_source in reference_sources else reference_sources[0]
    )
    return GuardAnswer(value, tuple(dict.fromkeys((reference_source, field_source))))
