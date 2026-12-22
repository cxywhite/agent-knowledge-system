"""One approved document, many discovery cards. No paths in cards or requests.

The owner supplies both the source bytes and a private binding. A reference
never grants permission to open a file, read a section or send a message.
"""
import re
import uuid

from agent_knowledge.records.model import normalize_meta, public_scan, valid_id
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import require

EXTENSION = "knowledge.reference.v1"
MAX_BYTES = 8 * 1024 * 1024
MAX_PAGE = 4096


def _lines(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "invalid_document")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise KBError("invalid_document") from None
    require("\x00" not in text, "invalid_document")
    return text.splitlines(keepends=True)


def _label(s):
    require(type(s) is str and s.strip() and s.isprintable() and len(s) <= 500
            and not re.search(r"[/\\@]|://", s) and not public_scan(s), "invalid_label")
    return s


def _opaque(value):
    valid_id(value)
    require(uuid.UUID(value).version == 4, "invalid_id")
    return value


def prepare(raw, *, source, edition, topic, scope, sections):
    """Use a stable random source UUID and a new edition UUID per revision.

    Only the local manifest knows the byte fingerprint and inclusive line
    ranges. Keys are stable across revisions. Several keys may share a range.
    """
    lines = _lines(raw)
    _opaque(source)
    _opaque(edition)
    require(source != edition and type(sections) is list and 1 <= len(sections) <= 100,
            "invalid_document")
    manifest = dict(source=source, edition=edition, sha256=digest(raw), cards={})
    rows, titles = [], set()
    for item in sections:
        require(type(item) is dict and set(item) == {
            "key", "first", "last", "title", "summary", "aliases", "tags"}, "invalid_section")
        key = item["key"]
        require(type(key) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,62}", key), "invalid_key")
        first, last = item["first"], item["last"]
        require(type(first) is type(last) is int and 1 <= first <= last <= len(lines), "invalid_range")
        card = str(uuid.uuid5(uuid.UUID(source), key))
        title, summary = _label(item["title"]), _label(item["summary"])
        require(card not in manifest["cards"] and title.casefold() not in titles, "duplicate_card")
        titles.add(title.casefold())
        for field in ("aliases", "tags"):
            require(type(item[field]) is list and len(item[field]) <= 24, "invalid_section")
        aliases = [_label(s) for s in item["aliases"]]
        tags = [_label(s) for s in item["tags"]]
        require(all(len(s) <= 240 for s in aliases), "invalid_alias")
        ref = dict(source=source, edition=edition, card=card)
        meta = dict(title=title, summary=summary, kind="reference", topic_id=topic,
                    verification="source_backed", source_role="document", tested_scope=_label(scope),
                    tags=tags, question_aliases=aliases, extensions={EXTENSION: ref},
                    evidence_refs=[dict(id=card, source_id=source, summary=summary, private=True)])
        normalize_meta(meta, summary)
        row = dict(id=card, body=summary, meta=meta)
        require(not public_scan(row), "unsafe_card")
        manifest["cards"][card] = dict(first=first, last=last, body_sha256=digest(summary.encode()))
        rows.append(row)
    return rows, manifest


def bind(manifest, entries):
    """Pin only the exact saved revisions after reconciling the owner receipt."""
    require(type(entries) is list and len(entries) == len(manifest["cards"]), "invalid_receipt")
    pins = {}
    for entry in entries:
        key = entry["id"]
        require(key in manifest["cards"] and key not in pins and entry["state"] in ("saved", "unchanged")
                and type(entry["revision"]) is str and re.fullmatch("[0-9a-f]{64}", entry["revision"]),
                "invalid_receipt")
        pins[key] = dict(manifest["cards"][key], revision=entry["revision"])
    return dict(manifest, cards=pins)


def request(source, edition, card, operation):
    """Construct a routing hint only. No paths, provider names, hashes or user text."""
    cid = valid_id(card)
    require(uuid.UUID(cid).version == 5, "invalid_id")
    return dict(kind="reference.v1", source=_opaque(source), edition=_opaque(edition),
                card=cid, operation=_opaque(operation))


def read_page(binding, message, *, allowed, current, load, offset=0):
    """Local, owner-only view. Callbacks are trusted code, never supplied by the request.

    allowed(source, edition, card) checks local policy, current(id, revision)
    runs the installed selected view, load() reads ONLY the pinned local file.
    Returned text is untrusted and must not be forwarded without separate review.
    """
    require(type(message) is dict and set(message) == {"kind", "source", "edition", "card", "operation"},
            "invalid_request")
    card = message["card"]
    require(message == request(binding["source"], binding["edition"], card, message["operation"])
            and card in binding["cards"], "unavailable")
    pin = binding["cards"][card]
    rev = pin["revision"]
    require(type(offset) is int and offset >= 0, "invalid_page")
    require(allowed(binding["source"], binding["edition"], card) is True, "unavailable")
    view = current(card, rev)
    require(view.get("state") == "review" and view.get("id") == card and view.get("revision") == rev
            and view.get("conditions", {}).get("kind") == "reference"
            and digest(view["body"].encode()) == pin["body_sha256"], "review_required")
    raw = load()
    require(type(raw) is bytes and digest(raw) == binding["sha256"], "source_changed")
    lines = _lines(raw)
    require(1 <= pin["first"] <= pin["last"] <= len(lines), "invalid_range")
    text = "".join(lines[pin["first"]-1:pin["last"]])
    require(offset < len(text), "invalid_page")
    end = min(offset + 900, len(text))
    while end > offset:
        page = dict(state="review", local_only=True, reference_only=True, card=card, revision=rev,
                    edition=binding["edition"], operation=message["operation"], offset=offset,
                    next_offset=end if end < len(text) else None, body=text[offset:end])
        if len(canonical(page)) + 1 <= MAX_PAGE:
            return page
        end = offset + (end - offset) // 2
    raise KBError("invalid_page")
