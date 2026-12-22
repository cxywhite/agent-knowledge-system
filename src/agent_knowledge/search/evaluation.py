"""Paired, in-memory evaluation of retrieval candidates, never adoption.

Only case_id and derived measurements leave the per-case scorer. The caller
provides de-identified cases, a fixed corpus and an authorized lookup callback.
"""

from collections import Counter, defaultdict
from time import perf_counter_ns
from unicodedata import normalize

from agent_knowledge.records.model import request_id
from agent_knowledge.search.lookup import parse
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.usage.contract import require


_FIELDS = {"case_id", "project", "source", "split", "kind", "q", "hints", "must", "expected"}
_SPLITS = {"dev", "holdout"}
_KINDS = {"alias", "paraphrase", "technical", "negation", "no_answer", "stale", "denied"}
_ABSTAIN = {"no_candidate", "clarify", "review_required"}
_FAILURE = {"incomplete", "unavailable", "invalid_query", "budget_blocked",
            "lock_access_denied", "lock_unavailable", "writer_busy", "lookup_error"}


def _text(value):
    return type(value) is str and bool(value) and value == value.strip() and value.isprintable()


def _reference(item):
    """Treat synthetic identifiers as opaque. Both components must match in full."""
    require(type(item) is dict and _text(item.get("id")) and _text(item.get("revision")),
            "invalid_reference")
    return item["id"], item["revision"]


def _prepare(cases, split):
    require(type(split) is str and split in _SPLITS, "invalid_split")
    require(type(cases) is list, "invalid_cases")
    seen = set()
    assignments = {}
    selected = []
    for case in cases:
        require(type(case) is dict and case.keys() == _FIELDS, "invalid_case")
        case_id = case["case_id"]
        require(type(case_id) is str, "invalid_case_id")
        request_id(case_id)
        require(case_id not in seen, "duplicate_case_id")
        seen.add(case_id)
        part, kind = case["split"], case["kind"]
        require(type(part) is str and part in _SPLITS, "invalid_split")
        require(type(kind) is str and kind in _KINDS, "invalid_kind")
        for field in ("project", "source"):
            require(_text(case[field]), "invalid_group")
            key = field, normalize("NFKC", case[field]).casefold()
            require(assignments.setdefault(key, part) == part, "split_overlap")

        expected = case["expected"]
        if expected is not None:
            require(type(expected) is dict and expected.keys() == {"id", "revision"},
                    "invalid_expected")
            expected = _reference(expected)

        # Check types before serialization. Reuse lookup's wire, term and must rules.
        require(type(case["q"]) is str and case["q"].isprintable() and len(case["q"]) <= 240,
                "invalid_query")
        for field in ("hints", "must"):
            terms = case[field]
            require(type(terms) is list and len(terms) <= 4 and
                    all(type(t) is str and t.isprintable() and len(t) <= 40 for t in terms),
                    "invalid_query")
        request = parse(canonical({k: case[k] for k in ("q", "hints", "must")}))
        if part == split:
            selected.append((case_id, kind, expected, request))
    return selected


def _candidate(hit):
    key = _reference(hit)
    evidence = hit.get("evidence")
    require(type(evidence) is str and evidence in {"exact", "query", "both", "hints_only"}
            and _text(hit.get("lifecycle")) and type(hit.get("disputed")) is bool,
            "invalid_match")
    if "query_terms" in hit:
        require(type(hit["query_terms"]) is int and hit["query_terms"] >= 0, "invalid_match")
    supported = evidence == "exact" or (evidence != "hints_only" and hit.get("query_terms", 1) > 0)
    return key, supported and hit["lifecycle"] == "active" and not hit["disputed"]


def _score(result, expected):
    require(type(result) is dict and type(result.get("state")) is str, "invalid_result")
    state = result["state"]
    if state in _FAILURE:
        return _unscored(state)
    require(result.get("reference_only", True) is True, "invalid_result")
    matches = result.get("matches", [])
    require(type(matches) is list and
            ((state == "review" and bool(matches)) or (state in _ABSTAIN and not matches)),
            "invalid_result")
    # Keep original positions. A blocked first result cannot promote rank two.
    ranked = {}
    seen = set()
    for rank, match in enumerate(matches[:3], 1):
        key, eligible = _candidate(match)
        require(key not in seen, "duplicate_match")
        seen.add(key)
        if eligible:
            ranked[key] = rank
    return dict(state=state, rank=ranked.get(expected), unevaluable=False,
                abstained=not ranked, negative_hit=expected is None and bool(ranked),
                negative_with_matches=expected is None and bool(matches),
                blocked_candidates=len(seen) - len(ranked))


def _unscored(state):
    return dict(state=state, rank=None, unevaluable=True, abstained=False,
                negative_hit=False, negative_with_matches=False, blocked_candidates=0)


def _measure(lookup, request, expected):
    start = perf_counter_ns()
    try:
        result = lookup(request)
    except KBError as exc:
        state = exc.code if type(exc.code) is str and exc.code in _FAILURE else "lookup_error"
        result = {"state": state}
    except Exception:
        # Never echo callback text, exception types or arbitrary state strings.
        result = {"state": "lookup_error"}
    elapsed_ns = perf_counter_ns() - start
    try:
        score = _score(result, expected)
    except KBError:
        score = _unscored("invalid_result")
    score["latency_ms"] = elapsed_ns / 1_000_000
    return score


def _summary(rows, arm):
    scores = [row[arm] for row in rows]
    times = sorted(score["latency_ms"] for score in scores)

    def percentile(p):
        # Nearest rank over all attempted lookups, including failures.
        return times[(p * len(times) - 1) // 100] if times else None

    return dict(
        evaluable_positives=sum(r["positive"] and not r[arm]["unevaluable"] for r in rows),
        evaluable_negatives=sum(not r["positive"] and not r[arm]["unevaluable"] for r in rows),
        top1=sum(s["rank"] == 1 for s in scores),
        top3=sum(s["rank"] is not None for s in scores),
        negative_hits=sum(s["negative_hit"] for s in scores),
        negative_with_matches=sum(s["negative_with_matches"] for s in scores),
        blocked_candidates=sum(s["blocked_candidates"] for s in scores),
        abstentions=sum(s["abstained"] for s in scores),
        unevaluable=sum(s["unevaluable"] for s in scores),
        states=dict(Counter(s["state"] for s in scores)),
        latency_ms=dict(p50=percentile(50), p95=percentile(95)),
    )


def _group(rows):
    pairs = [(r["initial"], r["supplemented"]) for r in rows if r["with_terms"]
             and not r["initial"]["unevaluable"] and not r["supplemented"]["unevaluable"]]
    return dict(
        case_count=len(rows), positives=sum(r["positive"] for r in rows),
        negatives=sum(not r["positive"] for r in rows),
        with_terms=sum(r["with_terms"] for r in rows),
        initial=_summary(rows, "initial"), supplemented=_summary(rows, "supplemented"),
        paired=dict(comparable=len(pairs),
                    top1_gained=sum(a["rank"] != 1 and b["rank"] == 1 for a, b in pairs),
                    top1_lost=sum(a["rank"] == 1 and b["rank"] != 1 for a, b in pairs),
                    top3_gained=sum(a["rank"] is None and b["rank"] is not None for a, b in pairs),
                    top3_lost=sum(a["rank"] is not None and b["rank"] is None for a, b in pairs)),
    )


def evaluate(cases, lookup, *, split):
    """Validate both splits before any call. Run both arms for every selected case.

    Case IDs follow the project's request_id format and must be globally unique.
    Project and source are compared independently after NFKC and case folding.
    Invalid cases raise KBError. Each callback gets only q, hints and must,
    normalized by lookup.parse. The initial arm gets empty hints and must.

    top1 and top3 count exact (id, revision) hits at the original positions.
    A null expected label defines a negative case. negative_hits counts those
    with eligible candidates. negative_with_matches includes blocked reviews
    too. No eligible candidates means abstention. Errors and incomplete results
    are unevaluable and never count as abstentions. Paired gains and losses
    exclude identical and unscorable pairs. Latencies are in milliseconds.
    """
    require(callable(lookup), "invalid_lookup")
    selected = _prepare(cases, split)
    rows = []
    groups = defaultdict(list)
    for case_id, kind, expected, request in selected:
        initial = dict(q=request["q"], hints=[], must=[])
        row = dict(case_id=case_id, positive=expected is not None,
                   with_terms=bool(request["hints"] or request["must"]),
                   initial=_measure(lookup, initial, expected),
                   supplemented=_measure(lookup, request, expected))
        rows.append(row)
        groups[kind].append(row)

    return dict(split=split, scope="retrieval_candidates", adoption_evaluated=False,
                **_group(rows), by_kind={kind: _group(group) for kind, group in groups.items()},
                cases=[{k: row[k] for k in ("case_id", "initial", "supplemented")} for row in rows])
