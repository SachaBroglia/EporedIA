"""Conservative evidence rules for single-field questions over indexed text."""

import re
import unicodedata
from dataclasses import dataclass

from backend.app.rag.retriever import extract_identifiers
from backend.app.rag.source_guard import (
    GuardAnswer,
    GuardSource,
    has_instruction_markers,
)


@dataclass(frozen=True)
class FieldRule:
    topic: str
    question_unit: str
    label: str
    value: str
    units: tuple[str, str]


_RULES = (
    FieldRule(
        r"warranty|garanzia",
        r"months?|mes[ei]",
        r"warranty(?: period| duration)?|(?:durata (?:della )?)?garanzia",
        r"([0-9]{1,4}) (?:months?|mes[ei])",
        ("mesi", "months"),
    ),
    FieldRule(
        r"replacement interval|intervallo di sostituzione",
        r"hours?|ore|ora",
        r"(?:mandatory )?replacement interval|intervallo di sostituzione(?: obbligatorio)?",
        r"([0-9]{1,8}) (?:hours?|ore|ora|h)",
        ("ore", "hours"),
    ),
    FieldRule(
        r"seal (?:number|code|id)|(?:numero|codice) (?:di |del )?sigillo",
        r"number|code|id|numero|codice",
        r"seal (?:number|code|id)|(?:numero|codice) (?:di |del )?sigillo",
        r"([A-Za-z0-9][A-Za-z0-9./-]{0,39})",
        ("", ""),
    ),
)


def _line(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def requested_fields(question: str) -> tuple[FieldRule, ...]:
    query = _line(question).casefold()
    return tuple(
        rule
        for rule in _RULES
        if re.search(rf"\b(?:{rule.topic})\b", query)
        and re.search(rf"\b(?:{rule.question_unit})\b", query)
    )


def verified_field(
    rules: tuple[FieldRule, ...],
    question: str,
    sources: tuple[GuardSource, ...],
    language: str,
) -> GuardAnswer | None:
    """Accept one explicit, consistently labelled value with local evidence."""
    if len(rules) != 1 or len({s.document_id for s in sources}) != 1:
        return None
    if has_instruction_markers(sources):
        return None
    # A labelled duration is not a remaining term, extension or comparison.
    query = _line(question).casefold()
    if re.search(
        r"\b(?:left|remaining|remain|elapsed|extend|extension|expires?|longer|shorter|"
        r"rimangono|restano|mancano|residu[ioe]|rimanenti|estensione|proroga|scadenza)\b",
        query,
    ):
        return None
    rule = rules[0]
    references = extract_identifiers(question)
    if len(references) > 1:
        return None
    labels = re.compile(rf"(?:{rule.label})\s*:\s*(.*)", re.IGNORECASE)
    values: set[str] = set()
    citation = None
    for source in sources:
        for raw in source.text.splitlines():
            line = _line(raw)
            field = labels.fullmatch(line)
            if field is None:
                # A second, differently formatted claim might contradict the label.
                if re.search(
                    rf"\b(?:{rule.topic})\b", line, re.IGNORECASE
                ) and re.search(r"[0-9]", line):
                    return None
                continue
            value = re.fullmatch(rule.value, field[1], re.IGNORECASE | re.ASCII)
            if value is None:
                return None
            token = value[1]
            if rule.units[0]:
                if int(token) == 0:
                    return None
                token = str(int(token))
            elif not any(c.isdigit() for c in token):
                return None
            values.add(token)
            if references <= extract_identifiers(source.text):
                citation = source.source_id
    if len(values) != 1 or citation is None:
        return None
    unit = rule.units[0 if language == "it" else 1]
    token = next(iter(values))
    if token == "1":
        unit = {"ore": "ora", "hours": "hour", "months": "month", "mesi": "mese"}.get(
            unit, unit
        )
    return GuardAnswer(f"{token} {unit}".strip(), (citation,))
