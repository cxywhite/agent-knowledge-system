"""Create-only local ledger; one POST attempt per reviewed feedback operation."""
from datetime import datetime, timezone
import json
from pathlib import Path

from agent_knowledge.integration.issue_contract import (
    FeedbackError, PREFIX, canonical, validate, operation, payload_digest, payload,
    marker, receipt, require, remote_match)
from agent_knowledge.storage.safeio import check_local, read_bytes, write_new, safe_path, KBError

def utc():
    return datetime.now(timezone.utc).isoformat()

class Ledger:
    def __init__(self, root):
        self.root = check_local(Path(root))
        require(self.root.is_dir(), "ledger_unavailable")

    def exists(self, name):
        return safe_path(self.root, name).exists()

    def read(self, name):
        return json.loads(read_bytes(self.root, name, max_bytes=40000))

    def create(self, name, value):
        return write_new(self.root, name, canonical(value) + b"\n")

    def draft(self, op):
        op = operation(op)
        raw = self.read(op + "/draft.json")
        value = validate(raw["draft"])
        require(value["operation_id"] == op and payload_digest(value) == raw["payload_sha256"], "draft_changed")
        return value

    def prepare(self, value):
        draft = validate(value)
        op = draft["operation_id"]
        require(not self.exists(op + "/close-draft.json"), "operation_conflict")
        name = op + "/draft.json"
        expected = payload_digest(draft)
        if not self.exists(name):
            try:
                self.create(name, dict(draft=draft, payload_sha256=expected, created_at=utc()))
            except KBError as error:
                if error.code != "target_exists":
                    raise
        require(self.draft(op) == draft, "operation_conflict")
        if self.exists(op + "/attempt.json") or self.exists(op + "/receipt.json"):
            return self.status(op)
        return dict(state="prepared", operation_id=op, payload_sha256=expected,
                    repository="cxywhite/agent-knowledge-system",
                    next_action="review_then_submit", lint="passed_not_a_privacy_guarantee",
                    title_chars=len(draft["title"]), body_chars=len(draft["body"]))

    def status(self, op):
        draft = self.draft(op)
        if self.exists(op + "/receipt.json"):
            value = self.read(op + "/receipt.json")
            require(value["operation_id"] == op and value["payload_sha256"] == payload_digest(draft), "receipt_changed")
            return value
        attempted = self.exists(op + "/attempt.json")
        return dict(state="execution_unknown" if attempted else "prepared", operation_id=op,
                    payload_sha256=payload_digest(draft), next_action="query_original_operation" if attempted else "review_then_submit")

    def preview(self, op, offset):
        draft = self.draft(op)
        body = payload(draft)["body"]
        require(type(offset) is int and 0 <= offset < len(body), "invalid_offset")
        end = min(len(body), offset + 600)
        return dict(state="preview", operation_id=op, payload_sha256=payload_digest(draft),
                    title=draft["title"], body=body[offset:end], offset=offset,
                    next_offset=end if end < len(body) else None, total_chars=len(body))

    def save_receipt(self, op, value):
        name = op + "/receipt.json"
        if not self.exists(name):
            try:
                self.create(name, value)
            except KBError as error:
                if error.code != "target_exists":
                    raise
        require(self.read(name) == value, "receipt_conflict")
        return value

    def query(self, op, api):
        try:
            draft = self.draft(op)
            if not self.exists(op + "/attempt.json"):
                return self.status(op)
            return self._query(op, draft, api)
        except Exception as error:
            reason = getattr(error, "code", "readback_unavailable")
            return dict(state="execution_unknown", operation_id=op, reason=reason,
                        next_action="query_original_operation", automatic_retry=False)

    def _query(self, op, draft, api):
        attempt = self.read(op + "/attempt.json")
        actor = attempt["actor_id"]
        require(type(actor) is int and actor > 0
                and attempt["payload_sha256"] == payload_digest(draft), "invalid_attempt")
        if self.exists(op + "/receipt.json"):
            saved = self.status(op)
            row = api(PREFIX + "/issues/" + str(saved["number"]))
            require(row.get("id") == saved["issue_id"], "remote_content_changed")
            return receipt(row, draft, actor)
        if self.exists(op + "/created.json"):
            created = self.read(op + "/created.json")
            require(type(created["number"]) is int and created["number"] > 0, "invalid_created_result")
            row = api(PREFIX + "/issues/" + str(created["number"]))
            require(type(row) is dict and row.get("id") == created["issue_id"], "remote_content_changed")
            return self.save_receipt(op, receipt(row, draft, actor))
        matches, truncated = [], True
        # No local-clock filter or lagging full-text search. Exhaustion never authorizes a retry.
        for page in range(1, 11):
            rows = api(PREFIX + "/issues?state=all&sort=created&direction=desc&per_page=100&page=" + str(page))
            require(type(rows) is list, "unexpected_remote_result")
            for row in rows:
                require(type(row) is dict and type(row.get("user")) is dict, "unexpected_remote_result")
                if "pull_request" in row or row["user"].get("id") != actor:
                    continue
                if marker(draft) in (row.get("body") or ""):
                    require(remote_match(row, draft, actor), "remote_content_changed")
                    matches.append(row)
            if len(rows) < 100:
                truncated = False
                break
        require(len(matches) <= 1, "duplicate_remote_results")
        if not matches or truncated:
            return dict(state="execution_unknown", operation_id=op, next_action="query_original_operation",
                        automatic_retry=False, scan_truncated=truncated)
        row = api(PREFIX + "/issues/" + str(matches[0]["number"]))
        return self.save_receipt(op, receipt(row, draft, actor))

    def submit(self, op, reviewed, api):
        operation(op)
        if self.exists(op + "/attempt.json") or self.exists(op + "/receipt.json"):
            return self.query(op, api)
        draft = self.draft(op)
        require(reviewed == payload_digest(draft), "review_digest_mismatch")
        # Check login/repository before reserving the single POST attempt.
        repository = api(PREFIX)
        require(repository.get("full_name") == "cxywhite/agent-knowledge-system"
                and repository.get("has_issues") is True and not repository.get("archived"), "repository_unavailable")
        identity = api("/user")
        actor = identity.get("id")
        require(type(actor) is int and actor > 0, "authenticated_identity_unavailable")
        claim = "claims/" + payload_digest(draft) + ".json"
        if not self.exists(claim):
            try:
                self.create(claim, dict(operation_id=op, payload_sha256=payload_digest(draft)))
            except KBError as error:
                if error.code != "target_exists":
                    raise
        owner = self.read(claim)
        if owner["operation_id"] != op:
            operation(owner["operation_id"])
            return dict(state="duplicate_local_request", original_operation_id=owner["operation_id"],
                        next_action="status_original_operation")
        try:
            self.create(op + "/attempt.json", dict(started_at=utc(), payload_sha256=reviewed, actor_id=actor))
        except KBError as error:
            if error.code == "target_exists":
                return self.query(op, api)
            raise
        # Every failure after this durable point remains unknown, including a process interruption.
        try:
            created = api(PREFIX + "/issues", "POST", payload(draft))
            require(remote_match(created, draft, actor), "unexpected_remote_result")
            self.create(op + "/created.json", dict(number=created["number"],issue_id=created["id"]))
            row = api(PREFIX + "/issues/" + str(created["number"]))
            return self.save_receipt(op, receipt(row, draft, actor))
        except Exception:
            return dict(state="execution_unknown", operation_id=op,
                        next_action="query_original_operation", automatic_retry=False)
