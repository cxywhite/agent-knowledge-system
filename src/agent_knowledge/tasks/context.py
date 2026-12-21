"""Trusted local task bindings. Adapter inputs, never RPC grants."""
from __future__ import annotations
from dataclasses import asdict, dataclass
import copy
from agent_knowledge.catalog.contract import plain, reference
from agent_knowledge.records.model import logical_name
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import identifier, require, sha


@dataclass(frozen=True)
class TrustedTaskContext:
    task_id: str
    caller: str
    recipient_id: str
    purpose: str
    project_id: str | None
    task_type: str
    authorization_revision: str
    allowed_scope_projects: tuple[str, ...]
    environment: dict
    active: bool = True
    data_kind: str = "real_observation"


@dataclass(frozen=True)
class TrustedMaterial:
    material_id: str
    kind: str
    text: str
    sources: tuple[dict, ...]
    context_digest: str


class TrustedTasks:
    def __init__(self, catalog, provider):
        require(callable(provider), "trusted_context_required")
        self.catalog, self.provider = catalog, provider

    @staticmethod
    def fingerprint(context):
        return digest(canonical(asdict(context)))

    def current(self, task_id, state, cat):
        identifier(task_id)
        try:
            value = self.provider(task_id)
        except Exception:
            raise KBError("context_unavailable") from None
        require(type(value) is TrustedTaskContext, "untrusted_context")
        require(value.task_id == task_id and value.caller == self.catalog.service.context.caller,
                "context_binding")
        require(type(value.active) is bool and value.active, "context_unavailable")
        require(value.data_kind in {"synthetic", "real_observation"}, "invalid_context")
        logical_name(value.caller)
        logical_name(value.recipient_id)
        logical_name(value.task_type)
        sha(value.authorization_revision)
        require(value.purpose in {"reference", "reuse", "recommend"}, "invalid_context")
        require(type(value.allowed_scope_projects) is tuple and
                0 < len(value.allowed_scope_projects) <= 64 and
                len(set(value.allowed_scope_projects)) == len(value.allowed_scope_projects), "invalid_context")
        for project in value.allowed_scope_projects:
            logical_name(project)
        require(type(value.environment) is dict, "invalid_context")
        plain(value.environment)
        require(cat["space"] is not None, "catalog_not_initialized")
        require(not state["snapshot"]["incomplete"], "current_state_unavailable")
        self.catalog.service._profile(state)
        if value.project_id is not None:
            identifier(value.project_id)
            project = self.catalog._lookup(state, cat, "project", value.project_id)
            require(self.object_allowed(state, cat, value, project), "unavailable")
        return copy.deepcopy(value)

    def object_allowed(self, state, cat, context, row, seen=None):
        seen = set() if seen is None else seen
        key = (row["kind"], row["id"])
        if key in seen:
            return True
        if len(seen) >= 2048:
            return False
        seen.add(key)
        if not self.catalog._visible(state, cat, row):
            return False
        if row["scope"]["project"] not in context.allowed_scope_projects:
            return False
        from agent_knowledge.catalog.contract import object_links
        return all(target in cat["objects"] and self.object_allowed(
            state, cat, context, cat["objects"][target], seen)
            for target in object_links(row["kind"], row["definition"]))

    def entry(self, state, cat, context, ref):
        ref = reference(ref)
        entry = self.catalog._entry(state, cat, ref)
        require(entry["scope"]["project"] in context.allowed_scope_projects, "unavailable")
        require(all(state["entries"][(ref["id"], rev)]["scope"]["project"] in
                    context.allowed_scope_projects for rev in state["heads"].get(ref["id"], [])), "unavailable")
        binding = self.catalog._binding(cat, ref)
        require(binding is None or self.object_allowed(state, cat, context, binding), "unavailable")
        return entry

    def stamp(self, state, cat, context):
        return {"catalog_revision": cat["generation"],
                "content_generation": state["content_generation"],
                "index_generation": state["index_generation"],
                "scope_revision": state["policy"]["revision"],
                "control_checkpoint": state["control_checkpoint"],
                "context_digest": self.fingerprint(context)}
