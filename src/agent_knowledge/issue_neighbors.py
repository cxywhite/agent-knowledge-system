"""Offline review candidates for one repository's approved Issue snapshots."""
from collections import Counter
from datetime import datetime
from math import log1p
import re
import unicodedata

from .integration.issue_contract import REPOSITORY, canonical, privacy_findings, require


def _instant(value):
    require(isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", value),
        "invalid_time")
    return datetime.fromisoformat(value)


def _number(value):
    require(type(value) is int and 0 < value < 2**63)
    return value


def _text(row):
    title, body = row.get("title"), row.get("body", "")
    require(isinstance(title, str) and 0 < len(title.strip()) <= 160
            and len(title) <= 160 and title.isprintable())
    require(isinstance(body, str) and len(body) <= 12000)
    require(not privacy_findings(title + "\n" + body), "privacy_review_required")
    return title, body


def _terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"https?://[^\s，。；]+|#\d+", " ", text)
    for run in re.findall(r"[\u3400-\u9fff]+|[a-z][a-z0-9_]*", text):
        if run.isascii():
            if len(run) > 1:
                yield run
        else:
            for i in range(len(run) - 1):
                yield run[i:i+2]


def _features(title, body):
    counts = Counter(_terms(title))
    counts.update(counts.copy())
    counts.update(_terms(body))
    return counts


def _visible(issues, cutoff, exclude):
    latest = {}
    for row in issues:
        require(isinstance(row, dict) and set(row) <= {
            "number", "title", "body", "created_at", "updated_at", "html_url"})
        number = _number(row.get("number"))
        if number == exclude:
            continue
        if "html_url" in row:
            require(row["html_url"] == f"https://github.com/{REPOSITORY}/issues/{number}")
        stamp = _instant(row.get("updated_at", row.get("created_at")))
        if "created_at" in row:
            require(_instant(row["created_at"]) <= stamp, "invalid_time")
        if stamp >= cutoff:
            continue
        old = latest.get(number)
        if old is None or stamp > old[0]:
            latest[number] = stamp, row
        elif stamp == old[0]:
            require(_text(old[1]) == _text(row), "ambiguous_version")
    return latest


def issue_neighbors(query, issues, before):
    """Strictly earlier snapshots only. Use created_at alone only for original text.

    Pass the original title/body and number for a replay, with before set to
    the query's creation time. A reference signals context, never duplication.
    """
    require(isinstance(query, dict) and set(query) <= {"title", "body", "number"})
    require(isinstance(issues, list))
    exclude = _number(query["number"]) if "number" in query else None
    title, body = _text(query)
    visible = _visible(issues, _instant(before), exclude)
    wanted = _features(title, body)
    refs = set(re.findall(r"(?<![a-zA-Z0-9_])#([1-9]\d*)", title + "\n" + body))

    # Compute document frequencies and length normalization only after filtering.
    docs, df = {}, Counter()
    for number, (_, row) in visible.items():
        counts = _features(*_text(row))
        docs[number] = counts, sum(counts.values())
        df.update(counts.keys())
    n = len(docs)
    avg = sum(length for _, length in docs.values()) / max(n, 1) or 1
    ranked = []
    for number, (counts, length) in docs.items():
        norm = 1.2 * (0.25 + 0.75 * length / avg)
        score = sum(log1p((n - df[t] + 0.5) / (df[t] + 0.5))
                    * counts[t] * 2.2 / (counts[t] + norm)
                    * min(wanted[t], 2) for t in wanted if t in counts)
        cited = str(number) in refs
        if not (score or cited):
            continue
        label = visible[number][1]["title"]
        item = dict(number=number, title=label[:80], cited=cited, bm25=round(score, 4))
        ranked.append((-score, -int(cited), number, item))
    hits = [entry[-1] for entry in sorted(ranked)[:3]]
    result = dict(state="review" if hits else "no_candidate", eligible=n, candidates=hits)
    require(len(canonical(result)) + 1 <= 4096, "size_limit")
    return result
