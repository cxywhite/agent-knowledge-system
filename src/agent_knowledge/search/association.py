"""Opt-in experiment over one pre-authorized snapshot. No I/O or model calls.

Profiles are reviewed projections, keyed by (id, revision). Never derive scope
or accepted observations from a query. Recheck the selection before reading.
"""
from math import fsum, hypot, isfinite
import re

from agent_knowledge.search.index import required_keys
from agent_knowledge.search.lookup import parse, rank
from agent_knowledge.storage.safeio import canonical
from agent_knowledge.usage.contract import require


def _labels(items):
    require(type(items) in (tuple, list) and len(items) <= 32 and
            all(type(x) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,62}", x) for x in items),
            "invalid_facet")
    return set(items)


def _unit(values, size=None):
    require(type(values) in (tuple, list) and 1 <= len(values) <= 4096 and
            (size is None or size == len(values)) and
            all(type(x) in (int, float) and -1e20 <= x <= 1e20 for x in values), "invalid_vector")
    length = hypot(*values)
    require(isfinite(length) and length > 0, "invalid_vector")
    return tuple(x / length for x in values)


def _vectors(projection, candidates):
    """Use only the current projection. A vector never widens the eligible set."""
    if projection is None:
        return []
    query = _unit(projection["query"])
    threshold = projection["min_cosine"]
    require(type(threshold) in (float, int) and 0 < threshold <= 1, "invalid_threshold")
    vectors = projection["vectors"]
    scores = {}
    for key in candidates:
        if key in vectors:
            row = _unit(vectors[key], len(query))
            score = fsum(x*y for x, y in zip(query, row))
            if score >= threshold:
                scores[key] = score
    return sorted(scores, key=lambda key: (-scores[key], key))


def suggest(segments, profiles, *, allowed, seed, probe, observed, semantic=None):
    """Offer one cross-domain lead or abstain. Never replace the primary answer.

    allowed contains only current, authorized, active, undisputed revisions.
    A probe is a separate, optional question about a possible mechanism.
    """
    require(seed in allowed and seed in profiles, "unavailable")
    facts = _labels(observed)
    origin = profiles[seed]
    if not _labels(origin["requires"]) <= facts or facts & _labels(origin["excludes"]):
        return {"state": "no_lead", "actionable": False}
    mechanisms = _labels(origin["mechanisms"])
    eligible = {}
    for key in allowed:
        if key not in profiles or key[0] == seed[0]:
            continue
        row = profiles[key]
        if row["domain"] == origin["domain"]:
            continue
        common = mechanisms & _labels(row["mechanisms"])
        needs = _labels(row["requires"])
        if common and needs and needs <= facts and not facts & _labels(row["excludes"]):
            eligible[key] = (sorted(common), sorted(needs))
    # Keep hard constraints even for a vector-only hit.
    probe = parse(canonical(probe))
    indexed = {(d["id"], d["revision"]) for segment in segments for d in segment["documents"]}
    pool = required_keys(segments, indexed.intersection(eligible), probe["must"])
    lexical = [(r["id"], r["revision"]) for r in rank(segments, pool, probe, limit=5)
               if r["evidence"] != "hints_only"]
    semantic_hits = _vectors(semantic, pool)[:5]
    scores = {}
    for ordered in (lexical, semantic_hits):
        for pos, key in enumerate(ordered, 1):
            scores[key] = scores.get(key, 0) + 1 / (60 + pos)
    if not scores:
        return {"state": "no_lead", "actionable": False}
    best = min(scores, key=lambda key: (-scores[key], key not in lexical, key))
    common, conditions = eligible[best]
    return dict(state="hypothesis", actionable=False, id=best[0], revision=best[1],
                mechanisms=common, conditions=conditions, lexical=best in lexical,
                semantic=best in semantic_hits, needs_verification=True)
