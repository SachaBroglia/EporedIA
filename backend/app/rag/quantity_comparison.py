"""Deterministic, read-only comparison of document-level delivery quantities."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from backend.app.rag.source_guard import (
    GuardAnswer,
    GuardSource,
    has_instruction_markers,
)


@dataclass(frozen=True)
class QuantityQuery:
    reference: str | None
    supported: bool = True
    excess: bool = False


# Recognize supported complete questions, rather than evaluating free-form
# arithmetic supplied by users or by documents.
_REF = r"[a-z0-9](?:[a-z0-9._/-]{0,62}[a-z0-9])?"
_QUERIES = tuple(
    re.compile(pattern)
    for pattern in (
        (
            rf"(?:sul|per il) (?:carico|ddt) (?P<ref>{_REF}),? di quant[ie] (?:pezzi|unità) "
            r"(?:il dichiarato|la quantità dichiarata) supera (?:il numero di pezzi accettati|la quantità accettata)\??"
        ),
        (
            rf"by how many (?:pieces|units) does the (?:stated delivery|declared quantity) for (?P<ref>{_REF}) "
            r"exceed the accepted (?:count|quantity)\??"
        ),
        r"quante unità mancano rispetto alla quantità dichiarata nel ddt(?: "
        + rf"(?P<ref>{_REF}))? e alla quantità accettata\??",
        r"quanti pezzi mancano rispetto alla quantità dichiarata nel ddt(?: "
        + rf"(?P<ref>{_REF}))? e alla quantità accettata\??",
        r"quante (?:unità|pezzi) mancano (?:per|sul) (?:il )?ddt "
        + rf"(?P<ref>{_REF}) rispetto alla quantità accettata\??",
        r"how many units are missing when comparing the declared delivery quantity with accepted units\??",
        r"how many (?:units|pieces) are missing for delivery note "
        + rf"(?P<ref>{_REF}) compared with accepted (?:units|pieces)\??",
        r"how many (?:units|pieces) are missing from delivery note "
        + rf"(?P<ref>{_REF}) compared to the accepted quantity\??",
    )
)
_EXCESS = (
    re.compile(
        r"quant[ie] (?:pezzi|unità) (?:sono stat[ie] )?accettat[ie] in eccedenza "
        rf"rispetto al ddt (?P<ref>{_REF})\??"
    ),
    re.compile(
        r"how many (?:extra|excess) (?:pieces|units) were accepted "
        rf"(?:above|over) the (?:quantity|amount) on delivery note (?P<ref>{_REF})\??"
    ),
)
_REFERENCE_LABELS = {
    "declared": re.compile(
        r"(?:delivery note(?: number| no\.?)?|ddt(?: numero| n\.?)?|documento di trasporto)\s*:\s*(.*)"
    ),
    "accepted": re.compile(
        r"(?:reference delivery note|referenced delivery note|riferimento ddt|ddt di riferimento|riferimento documento di trasporto)\s*:\s*(.*)"
    ),
}
_QUANTITY_LABELS = {
    "declared": re.compile(r"(?:declared quantity|quantità dichiarata)\s*:\s*(.*)"),
    "accepted": re.compile(r"(?:accepted quantity|quantità accettata)\s*:\s*(.*)"),
}
_PRODUCT_LABEL = re.compile(
    r"(?:product code|item code|codice prodotto|codice articolo|sku)\s*:\s*(.*)"
)
_REFERENCE = re.compile(_REF)
_QUANTITY = re.compile(r"([0-9]{1,12})\s+(?:units?|pieces?|pcs|unità|pezzi|pezzo)")


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def match_quantity_query(question: str) -> QuantityQuery | None:
    normalized = _normalize(question)
    for pattern in _EXCESS:
        match = pattern.fullmatch(normalized)
        if match:
            return QuantityQuery(match["ref"], excess=True)
    for pattern in _QUERIES:
        match = pattern.fullmatch(normalized)
        if match is not None:
            return QuantityQuery(match.groupdict().get("ref"))
    if (
        re.search(r"\b(?:eccedenza|extra|excess|surplus|supera|exceed)\b", normalized)
        and re.search(
            r"\b(?:ddt|carico|delivery|declared|dichiarat[aeio])\b", normalized
        )
        and re.search(r"\b(?:accettat[aeio]|accepted)\b", normalized)
    ):
        return QuantityQuery(None, supported=False)
    # Recognizable comparison requests outside the supported templates must
    # not fall through to unconstrained model arithmetic.
    if (
        re.search(
            r"\b(?:mancano|mancanti|ammanco|differenza|missing|shortage|difference)\b",
            normalized,
        )
        and re.search(r"\b(?:dichiarat[aeio]|declared)\b", normalized)
        and re.search(r"\b(?:accettat[aeio]|accepted)\b", normalized)
    ):
        return QuantityQuery(None, supported=False)
    return None


@dataclass(frozen=True)
class _Field:
    role: str
    value: str
    source_id: str


@dataclass(frozen=True)
class _Document:
    sources: tuple[GuardSource, ...]
    references: tuple[_Field, ...]
    quantities: tuple[_Field, ...]
    products: tuple[str, ...]


def _inspect(sources: tuple[GuardSource, ...]) -> _Document:
    references: list[_Field] = []
    quantities: list[_Field] = []
    products: list[str] = []
    for source in sources:
        for raw in source.text.splitlines():
            line = _normalize(raw)
            for role, pattern in _REFERENCE_LABELS.items():
                match = pattern.fullmatch(line)
                if match is not None:
                    references.append(_Field(role, match[1], source.source_id))
            for role, pattern in _QUANTITY_LABELS.items():
                match = pattern.fullmatch(line)
                if match is not None:
                    quantities.append(_Field(role, match[1], source.source_id))
            product = _PRODUCT_LABEL.fullmatch(line)
            if product is not None:
                products.append(product[1])
    return _Document(sources, tuple(references), tuple(quantities), tuple(products))


@dataclass(frozen=True)
class _Operand:
    role: str
    quantity: int
    source_id: str
    product: str | None


def _operand(document: _Document, reference: str) -> _Operand | None:
    # Reject conflicting references, repeated/line-item quantities and roles.
    # Even equal repeated quantities may represent different item lines.
    roles = {field.role for field in document.references}
    if len(roles) != 1 or any(
        field.value != reference for field in document.references
    ):
        return None
    if len(document.quantities) != 1:
        return None
    role = next(iter(roles))
    field = document.quantities[0]
    # One original citation must evidence both quantity and reference. We do
    # not reconstruct a new excerpt or silently attach an unrelated chunk.
    if field.role != role or not any(
        ref.source_id == field.source_id for ref in document.references
    ):
        return None
    number = _QUANTITY.fullmatch(field.value)
    if number is None:
        return None
    if len(document.products) > 1 or any(
        not _REFERENCE.fullmatch(code) for code in document.products
    ):
        return None
    if has_instruction_markers(document.sources):
        return None
    return _Operand(
        role, int(number[1]), field.source_id, next(iter(document.products), None)
    )


def compare_delivery_quantities(
    query: QuantityQuery, sources: tuple[GuardSource, ...], language: str
) -> GuardAnswer | None:
    """Use exactly one declared and one accepted quantity from distinct documents.

    This is a report of explicit document data, not a physical inventory change.
    No language model or similarity-based selection is used.
    """
    if not query.supported:
        return None
    grouped: dict[str, list[GuardSource]] = defaultdict(list)
    for source in sources:
        grouped[source.document_id].append(source)
    documents = [_inspect(tuple(group)) for group in grouped.values()]
    if any(
        not _REFERENCE.fullmatch(field.value)
        for document in documents
        for field in document.references
    ):
        return None
    reference = query.reference
    if reference is None:
        if any(
            document.quantities and not document.references for document in documents
        ):
            return None
        references = {
            field.value for document in documents for field in document.references
        }
        if len(references) != 1:
            return None
        reference = next(iter(references))
    if not _REFERENCE.fullmatch(reference):
        return None
    selected = [
        document
        for document in documents
        if any(field.value == reference for field in document.references)
    ]
    if len(selected) != 2:
        return None
    operands: dict[str, _Operand] = {}
    for document in selected:
        operand = _operand(document, reference)
        if operand is None or operand.role in operands:
            return None
        operands[operand.role] = operand
    declared, accepted = operands["declared"], operands["accepted"]
    if declared.product and accepted.product and declared.product != accepted.product:
        return None
    delta = declared.quantity - accepted.quantity
    missing, surplus = max(delta, 0), max(-delta, 0)
    if query.excess:
        answer = (
            f"Unità accettate in eccedenza: {surplus}."
            if language == "it"
            else f"Excess units accepted: {surplus}."
        )
    elif language == "it":
        answer = (
            f"Mancano {missing} unità rispetto alle quantità indicate nei documenti."
        )
        if surplus:
            answer += f" Risultano {surplus} unità in eccedenza."
    else:
        answer = f"{missing} units are missing according to the quantities stated in the documents."
        if surplus:
            answer += f" There are {surplus} excess units."
    return GuardAnswer(answer, (declared.source_id, accepted.source_id))
