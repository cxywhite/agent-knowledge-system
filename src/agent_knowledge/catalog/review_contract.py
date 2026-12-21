"""Trusted installation contracts for local reviewed publication, not RPC grants."""
from dataclasses import asdict, dataclass
from typing import Callable
import copy

from agent_knowledge.records.model import logical_name
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import identifier, require, sha

SCHEMA = "reviewed-publication/1"
CRITERIA = {
    "version": "local-publication-review/1",
    "checks": ["read_exact_sources", "preserve_conditions_and_evidence",
               "category_and_project_meaning", "aliases_and_reachability",
               "complete_required_dependencies", "all_query_targets",
               "no_instructions_or_permission_from_content"],
}
CRITERIA_DIGEST = digest(canonical(CRITERIA))


@dataclass(frozen=True)
class ReviewPolicy:
    store_id: str
    owner: str
    reviewer: str
    authorization_revision: str
    model_binding: str
    projects: tuple[str, ...]
    max_calls: int = 8
    max_entries: int = 256
    max_objects: int = 256
    max_packet_bytes: int = 262144
    active: bool = True
    publisher: str | None = None
    publish_grant_revision: str | None = None
    recipient_id: str = "local-reviewer"
    purpose: str = "catalog-review"
    max_queries: int = 64
    max_pending: int = 1
    max_total_input_bytes: int = 2097152
    allow_synthetic_reviews: bool = False
    proposer_task_id: str | None = None


@dataclass(frozen=True)
class ReviewDecision:
    call_id: str
    packet_digest: str
    reviewer: str
    model_binding: str
    decision: str
    explanation: str
    evidence_digest: str
    review_task_id: str | None = None
    authorization_digest: str | None = None
    delivered_packet_digest: str | None = None
    source: str = "unverified"


@dataclass(frozen=True)
class TrustedReviewBackend:
    reviewer: str
    model_binding: str
    submit: Callable
    query: Callable
    recipient_id: str = "local-reviewer"
    purpose: str = "catalog-review"


def policy_digest(policy):
    return digest(canonical(asdict(policy)))


def current_policy(service, provider, state):
    try:
        policy = provider()
    except Exception:
        raise KBError("review_authority_unavailable") from None
    require(type(policy) is ReviewPolicy, "untrusted_review_policy")
    identifier(policy.store_id)
    require(policy.store_id == service.store.identity["storage_id"], "store_binding")
    require(type(policy.active) is bool and policy.active, "review_authority_unavailable")
    for name in (policy.owner, policy.reviewer, policy.model_binding, policy.recipient_id):
        logical_name(name)
    require(policy.purpose == "catalog-review" and type(policy.allow_synthetic_reviews) is bool,
            "invalid_review_policy")
    if policy.publisher is not None:
        logical_name(policy.publisher)
    if policy.publish_grant_revision is not None:
        sha(policy.publish_grant_revision)
    if policy.proposer_task_id is not None:
        identifier(policy.proposer_task_id)
    sha(policy.authorization_revision)
    require(policy.owner != policy.reviewer, "independent_reviewer_required")
    require(type(policy.projects) is tuple and 1 <= len(policy.projects) <= 64 and
            len(set(policy.projects)) == len(policy.projects), "invalid_review_policy")
    for project in policy.projects:
        logical_name(project)
    for field, low, high in (("max_calls", 1, 512), ("max_entries", 1, 1024),
                             ("max_objects", 1, 2048), ("max_packet_bytes", 1024, 1048576),
                             ("max_queries", 1, 4096), ("max_pending", 1, 8),
                             ("max_total_input_bytes", 1024, 16777216)):
        value = getattr(policy, field)
        require(type(value) is int and low <= value <= high, "invalid_review_policy")
    service._profile(state, "write")
    require(service.context.caller == policy.owner == state["policy"]["owner"] ==
            service.store.initial_policy["owner"], "unavailable")
    reviewer = state["policy"]["profiles"].get(policy.reviewer, {})
    require(reviewer.get("active") is True and reviewer.get("review") is True and
            set(policy.projects) <= set(reviewer.get("projects", [])), "review_authority_unavailable")
    return copy.deepcopy(policy)


def checked_backend(backend, policy):
    if backend is None:
        return None
    require(type(backend) is TrustedReviewBackend and callable(backend.submit) and callable(backend.query),
            "untrusted_review_backend")
    require((backend.reviewer, backend.model_binding, backend.recipient_id, backend.purpose) ==
            (policy.reviewer, policy.model_binding, policy.recipient_id, policy.purpose),
            "review_backend_binding")
    return backend


def checked_decision(value, call_id, packet_digest, policy):
    require(type(value) is ReviewDecision, "untrusted_review_decision")
    require((value.call_id, value.packet_digest, value.reviewer, value.model_binding) ==
            (call_id, packet_digest, policy.reviewer, policy.model_binding), "review_decision_binding")
    require(value.decision in {"approved", "rejected", "needs_revision"}, "invalid_review_decision")
    require(type(value.explanation) is str and 0 < len(value.explanation.strip()) <= 4000,
            "invalid_review_decision")
    sha(value.evidence_digest)
    identifier(value.review_task_id)
    require(value.authorization_digest == policy_digest(policy) and
            value.delivered_packet_digest == packet_digest, "review_provenance_binding")
    require(value.source in {"synthetic", "codex-task"}, "review_provenance_required")
    require(value.source != "synthetic" or policy.allow_synthetic_reviews, "synthetic_review_forbidden")
    if value.source == "codex-task":
        require(policy.proposer_task_id is not None and
                value.review_task_id != policy.proposer_task_id, "independent_review_task_required")
    return asdict(value)
