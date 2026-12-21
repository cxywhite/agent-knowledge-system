"""Deterministic, JSON-safe in-memory search; callers supply authorized revisions.

Chinese runs produce character unigrams and bigrams. ASCII identifiers retain
internal punctuation, so E_ACCESS and E_ACCESS_DENIED are different terms.
No tokenizer, model, filesystem, or topic-subtree selection is consulted.
"""

from collections import Counter, defaultdict
from copy import deepcopy
import re
import unicodedata

from agent_knowledge.storage.safeio import KBError


INDEX_VERSION = "zh-en-inverted-v1"
_WORDS = re.compile(
    r"[a-z0-9]+(?:[_.:/+@-][a-z0-9]+)*|"
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]+"
)
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_WEIGHTS = {"title": 6, "aliases": 5, "summary": 3, "tags": 3, "body": 1}


def _normalize(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def _terms(text):
    terms = Counter()
    for match in _WORDS.finditer(_normalize(text)):
        word = match.group()
        if word.isascii():
            terms["a:" + word] += 1
        else:
            terms.update("c:" + char for char in word)
            terms.update("c:" + word[i:i + 2] for i in range(len(word) - 1))
    return terms


def _body_sections(body):
    """Preserve heading context, including headings inside fenced code as text."""
    heading, lines, fence = "body", [], None
    for line in body.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            lines.append(line)
            continue
        match = _HEADING.match(line) if fence is None else None
        if match:
            if lines:
                yield {"field": "body", "section": heading, "text": "\n".join(lines)}
            heading, lines = match.group(2), [line]
        else:
            lines.append(line)
    if lines:
        yield {"field": "body", "section": heading, "text": "\n".join(lines)}


def _document(entry):
    meta = entry["meta"]
    sections = []
    aliases = list(meta.get("aliases", [])) + list(meta.get("question_aliases", []))
    for field, values in (
        ("title", [meta.get("title", "")]),
        ("aliases", aliases),
        ("summary", [meta.get("summary", "")]),
        ("tags", meta.get("tags", [])),
    ):
        for value in values:
            if value:
                sections.append({"field": field, "section": field, "text": value})
    sections.extend(_body_sections(entry.get("body", "")))
    projects = set(meta.get("project_ids", []))
    scoped_project = entry.get("scope", {}).get("project")
    if scoped_project:
        projects.add(scoped_project)
    return {
        "id": entry["id"], "revision": entry["revision"],
        "title": meta.get("title", ""), "aliases": aliases,
        "project_ids": sorted(projects), "sections": sections,
    }


def _index(documents):
    unique = {}
    for document in documents:
        key = (document["id"], document["revision"])
        if key in unique and unique[key] != document:
            raise KBError("conflicting_index_revision")
        unique[key] = document
    documents = [deepcopy(unique[key]) for key in sorted(unique)]
    postings, exact = defaultdict(list), defaultdict(list)
    for doc_number, document in enumerate(documents):
        names = [document["id"], document["title"], *document["aliases"]]
        for name in sorted({_normalize(name) for name in names if name.strip()}):
            exact[name].append(doc_number)
        for section_number, section in enumerate(document["sections"]):
            for term, frequency in sorted(_terms(section["text"]).items()):
                postings[term].append([doc_number, section_number, frequency])
    return {
        "index_version": INDEX_VERSION, "documents": documents,
        "revision_keys": [[doc["id"], doc["revision"]] for doc in documents],
        "postings": dict(sorted(postings.items())), "exact": dict(sorted(exact.items())),
    }


def build_segment(entries: list[dict]) -> dict:
    """Build a new segment without mutating entries or selecting active revisions."""
    return _index(_document(entry) for entry in entries)


def _check_version(segment):
    if segment.get("index_version") != INDEX_VERSION:
        raise KBError("unsupported_index_version")


def merge_segments(segments) -> dict:
    """Retain every distinct id/revision, coalescing only identical documents."""
    documents = []
    for segment in segments:
        _check_version(segment)
        documents.extend(segment["documents"])
    return _index(documents)


def _snippet(text, query_terms, width=240):
    text = " ".join(text.split())
    folded = text.casefold()
    needles = sorted((term[2:] for term in query_terms), key=lambda term: (-len(term), term))
    position = next((folded.find(term) for term in needles if term in folded), 0)
    start = max(0, position - width // 3)
    end = min(len(text), start + width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def required_keys(segments, allowed, required):
    """Constrain visible revisions before ranking. Phrase boundaries never cross sections."""
    if type(required) not in (tuple, list) or len(required) > 8:
        raise KBError("invalid_query")
    anchors = set()
    for value in required:
        if type(value) is not str or not 1 <= len(value) <= 80:
            raise KBError("invalid_query")
        word = _normalize(value)
        if not _WORDS.fullmatch(word):
            raise KBError("invalid_query")
        anchors.add(word)
    if not anchors:
        return allowed
    terms = set().union(*(_terms(word) for word in anchors))
    phrases = [word for word in anchors if not word.isascii() and len(word) > 2]
    keep = set()
    for segment in segments:
        _check_version(segment)
        docs = segment["documents"]
        postings = segment["postings"]
        candidates = {i for i, d in enumerate(docs) if (d["id"], d["revision"]) in allowed}
        for term in sorted(terms, key=lambda k: len(postings.get(k, ()))):
            candidates.intersection_update(p[0] for p in postings.get(term, ()))
            if not candidates:
                break
        for i in candidates:
            doc = docs[i]
            if all(any(word in _normalize(s["text"]) for s in doc["sections"]) for word in phrases):
                keep.add((doc["id"], doc["revision"]))
    return keep


def query_segments(segments, query, allowed: set[tuple], limit=5,
                   project=None, only_project=False) -> list[dict]:
    """Rank only allowed id/revision pairs; project preference never scopes topics.

    Scores are bounded term coverage with field weights, an exact-name bonus,
    and a small project preference. Repeated segments cannot inflate a score.
    An empty result makes no claim about service-level coverage or freshness.
    """
    if not isinstance(query, str):
        raise KBError("invalid_query")
    if type(limit) is not int or limit < 0:
        raise KBError("invalid_limit")
    if only_project and (not isinstance(project, str) or not project.strip()):
        raise KBError("project_required")
    normalized = _normalize(query)
    if not normalized or limit == 0:
        return []
    query_terms = set(_terms(query))
    candidates = {}
    for segment in segments:
        _check_version(segment)
        documents = segment["documents"]
        eligible = {
            number for number, doc in enumerate(documents)
            if (doc["id"], doc["revision"]) in allowed
            and (not only_project or project in doc["project_ids"])
        }
        hits, covered = defaultdict(dict), defaultdict(set)
        for term in sorted(query_terms):
            for doc_number, section_number, frequency in segment["postings"].get(term, []):
                if doc_number not in eligible:
                    continue
                section_hits = hits[doc_number].setdefault(section_number, {})
                section_hits[term] = min(frequency, 3)
                covered[doc_number].add(term)
        exact = set(segment["exact"].get(normalized, [])).intersection(eligible)
        for doc_number in sorted(set(hits).union(exact)):
            document = documents[doc_number]
            sections = document["sections"]
            section_scores = {}
            for number, terms in hits[doc_number].items():
                weight = _WEIGHTS[sections[number]["field"]]
                section_scores[number] = weight * sum(1 + .1 * (n - 1) for n in terms.values())
            best = min(section_scores, key=lambda n: (-section_scores[n], n)) if section_scores else 0
            coverage = len(covered[doc_number]) / max(1, len(query_terms))
            score = 10 * coverage + section_scores.get(best, 0) / max(1, len(query_terms))
            if doc_number in exact:
                score += 1000
            if project is not None and project in document["project_ids"]:
                score += .5
            section = sections[best] if sections else {"text": "", "section": "body"}
            result = {
                "id": document["id"], "revision": document["revision"],
                "score": round(score, 6),
                "match_status": "found" if doc_number in exact or coverage == 1 else "weak_match",
                "snippet": _snippet(section["text"], query_terms), "section": section["section"],
            }
            key = (document["id"], document["revision"])
            previous = candidates.get(key)
            if previous is None or result["score"] > previous["score"]:
                candidates[key] = result
    return sorted(candidates.values(), key=lambda item: (-item["score"], item["id"], item["revision"]))[:limit]
