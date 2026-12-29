"""Reviewed issue completion using the existing ledger and fixed transport.

Only the state and state_reason are sent. Evidence stays in the local ledger.
Every operation reserves one durable PATCH attempt; recovery only reads.
"""
import re

from agent_knowledge.integration.issue_contract import (
    PREFIX, REPOSITORY, canonical, digest, operation, privacy_findings, require)
from agent_knowledge.integration.issue_service import Ledger, utc
from agent_knowledge.storage.safeio import KBError


def fingerprint(row, number):
    require(type(row) is dict and "pull_request" not in row and type(row.get("number")) is int and row["number"] == number
            and type(row.get("id")) is int and row["id"] > 0
            and type(row.get("title")) is str
            and (row.get("body") is None or type(row["body"]) is str)
            and type(row.get("updated_at")) is str and row["updated_at"]
            and row.get("html_url") == f"https://github.com/{REPOSITORY}/issues/{number}",
            "unexpected_remote_result")
    return dict(number=number, issue_id=row["id"], title_sha256=digest(row["title"].encode()),
                body_sha256=digest((row.get("body") or "").encode()), updated_at=row["updated_at"])


def validate_request(value):
    require(type(value) is dict and set(value) == {
        "operation_id", "number", "expected_body_sha256", "resolution"})
    operation(value["operation_id"])
    require(type(value["number"]) is int and 0 < value["number"] < 10**10, "invalid_number")
    require(type(value["expected_body_sha256"]) is str and
            re.fullmatch(r"[0-9a-f]{64}", value["expected_body_sha256"]), "invalid_digest")
    text = value["resolution"]
    require(type(text) is str and 1 <= len(text) <= 2400 and text.strip()
            and all(c.isprintable() or c in "\n\r\t" for c in text), "invalid_resolution")
    require(not privacy_findings(text), "privacy_review_required")
    return dict(value)


class CloseLedger(Ledger):
    def draft(self, op):
        op = operation(op)
        raw = self.read(op + "/close-draft.json")
        plan = raw["plan"]
        require(set(plan) == {"request", "target", "repository", "patch"}
                and validate_request(plan["request"])["operation_id"] == op
                and plan["repository"] == REPOSITORY
                and plan["patch"] == {"state": "closed", "state_reason": "completed"}
                and plan["target"]["number"] == plan["request"]["number"]
                and plan["target"]["body_sha256"] == plan["request"]["expected_body_sha256"]
                and digest(canonical(plan)) == raw["payload_sha256"], "draft_changed")
        return plan

    def prepare(self, value, api):
        value = validate_request(value)
        op = value["operation_id"]
        require(not self.exists(op + "/draft.json"), "operation_conflict")
        if self.exists(op + "/close-draft.json"):
            require(self.draft(op)["request"] == value, "operation_conflict")
            return self.status(op)
        row = api(PREFIX + "/issues/" + str(value["number"]))
        target = fingerprint(row, value["number"])
        require(row.get("state") == "open", "issue_not_open")
        require(target["body_sha256"] == value["expected_body_sha256"], "remote_content_changed")
        plan = dict(request=value, target=target, repository=REPOSITORY,
                    patch=dict(state="closed", state_reason="completed"))
        self.create(op + "/close-draft.json", dict(plan=plan, payload_sha256=digest(canonical(plan)), created_at=utc()))
        require(self.draft(op) == plan, "draft_changed")
        return self.status(op)

    def status(self, op):
        plan = self.draft(op)
        sha = digest(canonical(plan))
        if self.exists(op + "/close-receipt.json"):
            result = self.read(op + "/close-receipt.json")
            require(result["operation_id"] == op and result["payload_sha256"] == sha
                    and result["number"] == plan["target"]["number"], "receipt_changed")
            return result
        attempted = self.exists(op + "/close-attempt.json")
        return dict(state="execution_unknown" if attempted else "close_prepared", operation_id=op,
                    number=plan["target"]["number"], payload_sha256=sha,
                    next_action="close-query_original_operation" if attempted else "close-preview_then_close-submit")

    def preview(self, op, offset):
        plan = self.draft(op)
        text = canonical(plan).decode("utf-8")
        require(type(offset) is int and 0 <= offset < len(text), "invalid_offset")
        end = min(offset + 500, len(text))
        return dict(state="preview", operation_id=op, payload_sha256=digest(canonical(plan)),
                    body=text[offset:end], offset=offset, next_offset=end if end < len(text) else None,
                    total_chars=len(text), evidence_destination="local_ledger_only")

    def query(self, op, api):
        plan = self.draft(op)
        if not self.exists(op + "/close-attempt.json"):
            return self.status(op)
        try:
            attempt = self.read(op + "/close-attempt.json")
            sha = digest(canonical(plan))
            require(attempt["payload_sha256"] == sha and type(attempt["actor_id"]) is int,
                    "invalid_attempt")
            target = plan["target"]
            row = api(PREFIX + "/issues/" + str(target["number"]))
            current = fingerprint(row, target["number"])
            require(all(current[k] == target[k] for k in ("number", "issue_id", "title_sha256", "body_sha256")),
                    "remote_content_changed")
            require(row.get("state") == "closed" and row.get("state_reason") == "completed", "closure_not_verified")
            result = dict(state="closed", operation_id=op, payload_sha256=sha,
                          number=target["number"], issue_id=target["issue_id"],
                          url=f"https://github.com/{REPOSITORY}/issues/{target['number']}",
                          state_reason="completed", content_unchanged=True, readback_verified=True,
                          attribution="not_inferred_from_state")
            path = op + "/close-receipt.json"
            if not self.exists(path):
                try:
                    self.create(path, result)
                except KBError as error:
                    if error.code != "target_exists":
                        raise
            require(self.read(path) == result, "receipt_conflict")
            return result
        except Exception as error:
            return dict(state="execution_unknown", operation_id=op,
                        reason=getattr(error, "code", "readback_unavailable"),
                        next_action="close-query_original_operation", automatic_retry=False)

    def submit(self, op, reviewed, api):
        plan = self.draft(op)
        sha = digest(canonical(plan))
        require(reviewed == sha, "review_digest_mismatch")
        if self.exists(op + "/close-attempt.json") or self.exists(op + "/close-receipt.json"):
            return self.query(op, api)
        repo = api(PREFIX)
        require(repo.get("full_name") == REPOSITORY and repo.get("has_issues") is True
                and not repo.get("archived"), "repository_unavailable")
        permissions = repo.get("permissions", {})
        require(type(permissions) is dict and any(permissions.get(k) is True
                for k in ("admin", "maintain", "push", "triage")), "issue_close_permission_required")
        actor = api("/user").get("id")
        require(type(actor) is int and actor > 0, "authenticated_identity_unavailable")
        target = plan["target"]
        path = PREFIX + "/issues/" + str(target["number"])
        row = api(path)
        require(fingerprint(row, target["number"]) == target and row.get("state") == "open",
                "remote_content_changed")
        # A second operation cannot bypass an unresolved closure after remote edits.
        # Reopened issues also require reconciliation, never automatic re-closing.
        claim = "close-claims/" + str(target["issue_id"]) + ".json"
        if not self.exists(claim):
            try:
                self.create(claim, dict(operation_id=op, target=target))
            except KBError as error:
                if error.code != "target_exists":
                    raise
        original = self.read(claim)["operation_id"]
        if original != op:
            return dict(state="duplicate_local_request", original_operation_id=operation(original),
                        next_action="close-status_original_operation")
        try:
            self.create(op + "/close-attempt.json", dict(payload_sha256=sha, actor_id=actor, started_at=utc()))
        except KBError as error:
            if error.code == "target_exists":
                return self.query(op, api)
            raise
        try:
            api(path, "PATCH", plan["patch"])
        except Exception:
            return dict(state="execution_unknown", operation_id=op,
                        next_action="close-query_original_operation", automatic_retry=False)
        return self.query(op, api)
