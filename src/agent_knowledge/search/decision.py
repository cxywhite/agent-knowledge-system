"""Local decision aid for an already authorized, versioned evidence packet.

The caller owns authorization, the list of required facts and the mapping from
citations to structured observations. Only approved material reaches a predictor.
The predictor cannot supply evidence, paths, authority, tool calls or actions.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from agent_knowledge.search.support import assess_support
from agent_knowledge.storage.safeio import canonical, digest


@dataclass(frozen=True)
class Question:
    claim: str
    method: str = ""
    idea: str = ""


@dataclass(frozen=True)
class Evidence:
    source: str
    revision: str
    fragment: str
    text: str


@dataclass(frozen=True)
class Prediction:
    # Relation labels are mutually exclusive, the remaining questions are independent.
    support: float
    insufficient: float
    refute: float
    applicable: float
    method: float | None = None
    idea: float | None = None
    relevance: float | None = None


@dataclass(frozen=True)
class Policy:
    # Experimental defaults. Tune on separate development documents.
    support: float = 0.80
    applicable: float = 0.70
    transfer: float = 0.70


def _prob(p):
    return type(p) in (float, int) and 0 <= p <= 1 and math.isfinite(p)


def _valid(answer, question):
    if type(answer) is not Prediction:
        return False
    if answer.relevance is not None and not _prob(answer.relevance):
        return False
    values = (answer.support, answer.insufficient, answer.refute)
    if not all(_prob(x) for x in (*values, answer.applicable)):
        return False
    if not math.isclose(sum(values), 1, rel_tol=0, abs_tol=1e-6):
        return False
    return all(_prob(p) if text else p is None for p, text in
               ((answer.method, question.method), (answer.idea, question.idea)))


def _text(x):
    return type(x) is str and bool(x.strip()) and len(x) <= 4096 and "\x00" not in x


def _packet(items):
    if type(items) not in (tuple, list) or len(items) > 24:
        raise ValueError("invalid_evidence")
    revisions, unique = {}, {}
    for x in items:
        if type(x) is not Evidence or not all(_text(s) for s in vars(x).values()):
            raise ValueError("invalid_evidence")
        if revisions.setdefault(x.source, x.revision) != x.revision:
            raise ValueError("mixed_revisions")
        if unique.setdefault((x.source, x.fragment), x) != x:
            raise ValueError("conflicting_fragment")
    if sum(len(x.text.encode()) for x in unique.values()) > 16384:
        raise ValueError("read_smaller_sections")
    return tuple(unique.values())


def decide(question, items, *, requirements, observations, subject, conditions,
           index_complete, current, predict=None, policy=Policy()):
    """Assess ONE proposed conclusion. A caller can combine separately checked answers.

    current() supplies a trusted authorization/snapshot stamp or None. The stamp
    must change on a change of scope, knowledge or revocation and be rechecked at
    delivery. The predictor receives only a question and distinct texts, never
    labels or source identities. No automatic retries or secondary services.
    """
    if type(question) is not Question or not _text(question.claim) or not all(
            type(x) is str and (not x or _text(x)) for x in (question.method, question.idea)):
        raise ValueError("invalid_question")
    if type(policy) is not Policy or not all(_prob(x) and x > 0.5 for x in vars(policy).values()):
        raise ValueError("invalid_policy")
    if not callable(current) or not _text(stamp := current()):
        raise PermissionError("unavailable")
    if index_complete is not True:
        raise ValueError("index_not_complete")
    packet = _packet(items)
    refs = {(x.source, x.fragment): x for x in packet}
    if type(observations) is not list or any(type(row) is not dict or
            (row.get("source_id"), row.get("evidence_id")) not in refs for row in observations):
        raise ValueError("unbound_observation")
    verified = []
    for observation in observations:
        row = observation.copy()
        if "excerpt_stamp" in row:
            item = refs[row["source_id"], row["evidence_id"]]
            if row.pop("excerpt_stamp") != digest(canonical(vars(item))):
                raise ValueError("stale_observation")
        verified.append(row)
    facts = assess_support({"claim": requirements}, verified, subject=subject,
                           conditions=conditions, index_complete=True)
    gaps = facts["missing"].get("claim", {})
    reasons = {g["reason"] for g in gaps.values()}
    if reasons & {"conflict", "unresolved_counterexample"}:
        action = "conflict"
    elif "counterexample" in reasons:
        action = "refuted"
    elif not packet:
        action = "none"
    elif gaps:
        action = "need_evidence"
    else:
        action = "supported"

    result = dict(action=action, gaps=gaps, evidence=facts["evidence"],
                  sources=len({x.source for x in packet}),
                  model="skipped", transfer=[], reference_only=True,
                  stamp=digest(canonical([stamp, vars(question), [vars(x) for x in packet]])))
    if current() != stamp:
        raise PermissionError("unavailable")
    if packet and predict is not None:
        try:
            output = predict(question, tuple(dict.fromkeys(x.text for x in packet)))
            if not _valid(output, question):
                raise ValueError("invalid_prediction")
        except Exception:
            # An adapter may include private context in its exception.
            # The structured result survives failure. No missing fact is inferred.
            result.update(model="unavailable")
            if action == "supported":
                result["action"] = "review"
        else:
            result.update(model="scored", probabilities=vars(output).copy())
            result["transfer"] = [k for k in ("method", "idea")
                                  if getattr(output, k) is not None
                                  and getattr(output, k) >= policy.transfer]
            if (action == "need_evidence" and facts["state"] == "none"
                    and output.relevance is not None and output.relevance <= 1-policy.applicable
                    and output.applicable <= 1-policy.applicable
                    and output.insufficient >= policy.support and not result["transfer"]):
                result["action"] = "none"
            if action == "supported":
                if output.applicable < policy.applicable or output.support < policy.support or (
                        output.relevance is not None and output.relevance <= 1-policy.applicable):
                    result["action"] = "review"
            elif action == "need_evidence" and output.refute >= policy.support:
                result["action"] = "check_counterexample"
    if current() != stamp:
        raise PermissionError("unavailable")
    result["state"] = {"supported": "sufficient", "none": "none"}.get(
        result["action"], "related")
    return result
