"""Explicit feedback CLI, isolated from all knowledge-store bindings."""
import json
import re
import sys
from agent_knowledge.integration.issue_contract import (
    FeedbackError, PREFIX, REPOSITORY, canonical, decode, describe, issue_list, issue_page,
    operation, require)
from agent_knowledge.integration.issue_service import Ledger
from agent_knowledge.integration.issue_transport import GitHub
from agent_knowledge.storage.safeio import KBError

ACTIONS = {
    "auth_required": "complete_browser_login_then_doctor",
    "credential_access_denied": "use_authorized_context_for_same_entry",
    "credential_timeout": "check_owner_login_then_doctor",
    "credential_unavailable": "owner_check_execution_context_and_login",
    "transport_access_denied": "use_authorized_context_for_same_entry",
    "dependency_unavailable": "owner_check_installation",
    "dependency_changed": "owner_review_dependency_upgrade",
    "network_unavailable": "check_network_then_query_original_operation",
    "network_timeout": "query_original_operation",
    "privacy_review_required": "redact_and_review_source",
    "review_digest_mismatch": "review_original_draft",
    "target_exists": "status_original_operation",
    "operation_conflict": "review_original_draft",
}

def dispatch(argv, stdin, root, bindings):
    if len(argv) == 1:
        static = describe(argv[0])
        if static is not None:
            return static
    if argv == ["prepare"]:
        return Ledger(root).prepare(decode(stdin.read(32769)))
    if argv == ["prepare-close"]:
        from agent_knowledge.integration.issue_closure import CloseLedger
        return CloseLedger(root).prepare(decode(stdin.read(32769)), GitHub(bindings, root.parent))
    if len(argv) == 2 and argv[0] in ("close-status", "close-query"):
        from agent_knowledge.integration.issue_closure import CloseLedger
        ledger, op = CloseLedger(root), operation(argv[1])
        return ledger.status(op) if argv[0] == "close-status" else ledger.query(op, GitHub(bindings, root.parent))
    if len(argv) == 3 and argv[0] == "close-preview":
        from agent_knowledge.integration.issue_closure import CloseLedger
        require(re.fullmatch(r"0|[1-9][0-9]{0,4}", argv[2]) is not None, "invalid_offset")
        return CloseLedger(root).preview(operation(argv[1]), int(argv[2]))
    if len(argv) == 4 and argv[0] == "close-submit" and argv[2] == "--reviewed":
        from agent_knowledge.integration.issue_closure import CloseLedger
        require(re.fullmatch(r"[0-9a-f]{64}", argv[3]) is not None, "invalid_digest")
        return CloseLedger(root).submit(operation(argv[1]), argv[3], GitHub(bindings, root.parent))
    if len(argv) == 2 and argv[0] == "status":
        return Ledger(root).status(operation(argv[1]))
    if len(argv) == 3 and argv[0] == "preview":
        require(re.fullmatch(r"0|[1-9][0-9]{0,4}", argv[2]) is not None, "invalid_offset")
        return Ledger(root).preview(operation(argv[1]), int(argv[2]))
    if len(argv) in (2, 3) and argv[0] == "read":
        require(re.fullmatch(r"[1-9][0-9]{0,9}", argv[1]) is not None, "invalid_number")
        cursor = argv[2] if len(argv) == 3 else "0"
        require(re.fullmatch(r"0|[1-9][0-9]{0,5}", cursor) is not None, "invalid_offset")
        row = GitHub(bindings, root.parent)(PREFIX + "/issues/" + argv[1])
        return issue_page(row, int(argv[1]), int(cursor))
    if argv == ["doctor"] or (len(argv) in (1, 2) and argv[0] == "list"):
        api = GitHub(bindings, root.parent)
        if argv == ["doctor"]:
            repo = api(PREFIX)
            require(repo.get("full_name") == REPOSITORY, "repository_unavailable")
            return dict(state="ready", repository=REPOSITORY, credential_helper="available",
                        authenticated_repository_read=True, issue_creation="not_exercised",
                        issues_enabled=repo.get("has_issues") is True, archived=bool(repo.get("archived")),
                        next_action="list_before_prepare")
        cursor = argv[1] if len(argv) == 2 else "1:0"
        require(re.fullmatch(r"[1-9][0-9]{0,8}:(?:[0-9]|1[0-9])", cursor) is not None, "invalid_cursor")
        page, offset = map(int, cursor.split(":"))
        rows = api(PREFIX + f"/issues?state=all&sort=updated&direction=desc&per_page=20&page={page}")
        return issue_list(rows, page, offset)
    if len(argv) == 2 and argv[0] == "query":
        return Ledger(root).query(operation(argv[1]), GitHub(bindings, root.parent))
    if len(argv) == 4 and argv[0] == "submit" and argv[2] == "--reviewed":
        require(re.fullmatch(r"[0-9a-f]{64}", argv[3]) is not None, "invalid_digest")
        return Ledger(root).submit(operation(argv[1]), argv[3], GitHub(bindings, root.parent))
    raise FeedbackError("unsupported_command")

def main(argv, root, bindings):
    try:
        result = dispatch(argv, sys.stdin.buffer, root, bindings)
    except (FeedbackError, KBError) as error:
        result = dict(state=error.code, next_action=ACTIONS.get(error.code,"review_same_entry_and_original_operation"))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        result = dict(state="local_or_remote_unavailable", next_action="status_or_query_original_operation")
    wire = canonical(result) + b"\n"
    if len(wire) > 4096:
        wire = canonical(dict(state="budget_blocked", next_action="use_specific_operation"))+b"\n"
    sys.stdout.buffer.write(wire)
    return 0 if result.get("state") in ("ready","capabilities","schema","prepared","submitted","issues","issue","preview","close_prepared","closed") else 2
