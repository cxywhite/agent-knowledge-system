"""Opt-in, read-only review of one task on a trusted, authorized projection.

The host binds a reader, branch and immutable snapshot, verifies excerpt
provenance, supplies reviewed facts and maps aliases to one experiment.
A hint, an analogy and a probability can never supply an observation.
No cache, store, model, tools or network access in this module.
"""
from dataclasses import dataclass

from agent_knowledge.search.decision import Evidence, Question, decide
from agent_knowledge.search.reading_order import reading_order
from agent_knowledge.search.support import assess_support
from agent_knowledge.storage.safeio import canonical, digest


@dataclass(frozen=True)
class Scope:
    reader: str
    project: str
    branch: str
    purpose: str
    authorization: str
    snapshot: str


@dataclass(frozen=True)
class Entry:
    """Trusted metadata. ref is a unique logical fragment key plus its revision."""
    ref: tuple[str, str]
    source: str
    study: str
    stamp: str
    covers: tuple[str, ...]


def _key(x):
    return type(x) is str and 0 < len(x) <= 256 and x.strip() == x and x.isprintable()


def _check(scope, current):
    if (type(scope) is not Scope or not all(map(_key, vars(scope).values()))
            or not callable(current)):
        raise PermissionError("unavailable")
    now = current()
    if type(now) is not Scope or now != scope:
        raise PermissionError("unavailable")
    return digest(canonical(vars(scope)))


def _catalog(entries):
    if type(entries) not in (list, tuple) or len(entries) > 512:
        raise ValueError("invalid_catalog")
    catalog, bindings = {}, {}
    for entry in entries:
        if (type(entry) is not Entry or type(entry.ref) is not tuple or len(entry.ref) != 2
                or not all(map(_key, (*entry.ref, entry.source, entry.study, entry.stamp)))
                or type(entry.covers) is not tuple or len(entry.covers) > 64
                or not all(map(_key, entry.covers)) or entry.ref in catalog):
            raise ValueError("invalid_entry")
        binding = (entry.ref[1], entry.study)
        if bindings.setdefault(entry.source, binding) != binding:
            raise ValueError("mixed_provenance")
        catalog[entry.ref] = entry
    return catalog


def _read(entry, load, scope, current):
    _check(scope, current)
    excerpt, rows = load(entry.ref)
    _check(scope, current)
    if (type(excerpt) is not Evidence or (excerpt.fragment, excerpt.revision) != entry.ref
            or excerpt.source != entry.source or digest(canonical(vars(excerpt))) != entry.stamp
            or type(rows) is not list or len(rows) > 128):
        raise ValueError("stale_excerpt")
    clean = []
    for row in rows:
        if (type(row) is not dict or row.get("source_id") != excerpt.source
                or row.get("evidence_id") != excerpt.fragment
                or row.get("excerpt_stamp") != entry.stamp):
            raise ValueError("unbound_observation")
        clean.append({k: v for k, v in row.items() if k != "excerpt_stamp"})
    return excerpt, clean


def _assess(requirements, subject, conditions, packets, minimum, check):
    docs = [x for _, x, _ in packets]
    rows = [r for _, _, group in packets for r in group]
    scope = dict(subject=subject, conditions=conditions, index_complete=True)
    evidence = assess_support(requirements, rows, **scope)
    studies = {entry.source: entry.study for entry, _, _ in packets}
    versions = {entry.source: entry.ref[1] for entry, _, _ in packets}
    results = {}
    for name, needs in requirements.items():
        # Keep the existing single-claim policy. No model is asked to attest facts.
        decision = decide(Question(name), docs, requirements=needs, observations=rows,
                          current=check, **scope)
        gaps, facts, leads = {}, {}, {}
        independent = None
        for key, value in needs.items():
            refs = evidence["evidence"].get(key, {})
            if refs:
                facts[key] = {v: [(s, versions[s], f) for s, f in pairs]
                              for v, pairs in refs.items()}
            if key in evidence["leads"]:
                leads[key] = [dict(x, revision=versions[x["source_id"]])
                              for x in evidence["leads"][key]]
            if key in decision["gaps"]:
                gaps[key] = decision["gaps"][key]["reason"]
            matched = {studies[s] for s, _ in refs.get(value, ())}
            independent = matched if independent is None else independent & matched
        action = decision["action"]
        if action == "supported" and minimum > 1 and len(independent) < minimum:
            action = "need_independent_evidence"
        results[name] = dict(action=action, facts=facts, missing=gaps, leads=leads,
                             complete_studies=sorted(independent))
    return results


def _compact(results, requirements, minimum):
    risks, fact, gap = [], None, None
    for name, row in results.items():
        for key, expected in requirements[name].items():
            reason = row["missing"].get(key)
            if reason in ("counterexample", "conflict", "unresolved_counterexample"):
                risks.append((name, key, reason))
            elif reason:
                gap = gap or (name, key, reason)
            elif fact is None and (minimum == 1 or row["action"] == "supported"):
                fact = (name, key, expected, row["facts"][key][expected][0])
        if row["action"] == "need_independent_evidence":
            gap = gap or (name, None, "need_independent_evidence")
    return dict(actions={k: v["action"] for k, v in results.items()},
                fact=fact, gap=gap, risks=risks)


def next_excerpt(ordered, covers, seen, missing, *, exclude=()):
    """Maximize coverage of explicitly missing keys, retaining order on ties."""
    unavailable = set(seen).union(exclude)
    choices = (ref for ref in ordered if ref not in unavailable)
    best = None
    gain = 0
    for ref in choices:
        n = len(set(covers[ref]).intersection(missing))
        if n > gain:
            best, gain = ref, n
    return best


def review_task(*, scope, current, entries, load, requirements, subject, conditions,
                index_complete, minimum_studies=1, budget=2, scores=None, mode="original"):
    """Read one candidate and at most one targeted supplement in the same scope.

    entries must already be filtered for access, active revisions, mandatory
    terms, time and applicability. current() checks the full binding including
    revocation. load(ref) rechecks permission and returns Evidence and a list
    of reviewed, stamped observations. Return only brief to the task by default.
    """
    _check(scope, current)
    if index_complete is not True:
        raise ValueError("index_not_complete")
    if (type(minimum_studies) is not int or minimum_studies < 1
            or type(budget) is not int or budget not in (1, 2)
            or type(requirements) is not dict or len(requirements) > 16):
        raise ValueError("invalid_task")
    assess_support(requirements, [], subject=subject, conditions=conditions, index_complete=True)
    if any(not _key(k) for k in requirements) or sum(map(len, requirements.values())) > 64:
        raise ValueError("too_many_facts")
    catalog = _catalog(entries)
    ordered = reading_order(list(catalog), allowed=set(catalog), scores=scores, mode=mode)
    packets, seen, first = [], [], None

    def assess():
        return _assess(requirements, subject, conditions, packets, minimum_studies,
                       lambda: _check(scope, current))

    results = assess()
    stop = "no_candidate"
    if ordered:
        ref = ordered[0]
        while True:
            entry = catalog[ref]
            item, observations = _read(entry, load, scope, current)
            packets.append((entry, item, observations))
            seen.append(ref)
            previous = results
            results = assess()
            if first is None:
                first = _compact(results, requirements, minimum_studies)
            brief = _compact(results, requirements, minimum_studies)
            if brief["risks"]:
                stop = "review_required"
                break
            if all(x["action"] == "supported" for x in results.values()):
                stop = "complete"
                break
            if len(seen) == 2 and previous == results:
                stop = "no_gain"
                break
            if len(seen) >= budget:
                stop = "budget"
                break
            missing = set()
            for name, row in results.items():
                missing.update(row["missing"])
                if row["action"] == "need_independent_evidence":
                    missing.update(requirements[name])
            excluded = {k for k, e in catalog.items() if e.stamp == entry.stamp}
            if minimum_studies > 1 and any(x["action"] == "need_independent_evidence"
                                           for x in results.values()):
                excluded.update(k for k, e in catalog.items() if e.study == entry.study)
            ref = next_excerpt(ordered, {k: v.covers for k, v in catalog.items()},
                               seen, missing, exclude=excluded)
            if ref is None:
                stop = "no_target"
                break
    _check(scope, current)
    return dict(brief=_compact(results, requirements, minimum_studies), details=results, first=first,
                read=seen, stop=stop, reference_only=True)
