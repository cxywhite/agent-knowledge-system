"""Data-only GitHub feedback contract. No credentials, filesystem or network."""
import json
import re
import unicodedata
from uuid import UUID
from hashlib import sha256

REPOSITORY = "cxywhite/agent-knowledge-system"
PREFIX = "/repos/" + REPOSITORY
MAX_INPUT = 32768

class FeedbackError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)

def require(condition, code="invalid_request"):
    if not condition:
        raise FeedbackError(code)

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")

def digest(raw):
    return sha256(raw).hexdigest()

def operation(value):
    try:
        valid = type(value) is str and str(UUID(value)) == value and UUID(value).version == 4
    except (ValueError, TypeError, AttributeError):
        valid = False
    require(valid, "invalid_operation")
    return value

def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_field")
        result[key] = value
    return result

def decode(raw):
    require(0 < len(raw) <= MAX_INPUT, "size_limit")
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        canonical(value)
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise FeedbackError("invalid_json") from None

def privacy_findings(text):
    # Publication lint cannot establish absence of private facts; explicit review remains required.
    normalized = unicodedata.normalize("NFKC", text)
    patterns = {
        "credential": r"(?i)(?:gh[pousr]_[a-z0-9]{12,}|github_pat_|-----BEGIN [^-]*PRIVATE KEY|Bearer\s+\S+|(?:password|passwd|secret|token|api[_ -]?key)\s*[:=]\s*[\"']?[^\s,}\"']{6,})",
        "absolute_path": r"(?i)(?:(?<![A-Za-z0-9])[a-z]:[/\\]|\\\\[^\s\\]+\\|/(?:root|home|mnt|etc|Users|var|tmp|share|data)/|file://)",
        "network_address": r"(?:\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[0-9a-fA-F]{1,4}:){2,}[0-9a-fA-F:]+\b)",
        "personal_contact": r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b",
        "session_identifier": r"(?i)\b(?:session|thread|conversation)[_ -]?id\s*[:=]",
        "reserved_marker": r"<!--\s*aks-feedback:",
    }
    findings = [name for name, pattern in patterns.items() if re.search(pattern, normalized)]
    # URLs can carry private hosts, queries or credentials. Only this repo's plain links are accepted.
    for url in re.findall(r"https?://[^\s<>\)\]\"']+", normalized, re.I):
        if not re.fullmatch(r"https://github\.com/cxywhite/agent-knowledge-system(?:/[A-Za-z0-9._/#-]*)?", url):
            findings.append("external_url")
            break
    return sorted(set(findings))

def validate(value):
    require(type(value) is dict and set(value) == {"operation_id", "title", "body"})
    operation(value["operation_id"])
    title, body = value["title"], value["body"]
    require(type(title) is str and title == title.strip() and 1 <= len(title) <= 160 and title.isprintable())
    require(type(body) is str and body.strip() and len(body) <= 12000)
    require(not any(ord(c) < 32 and c not in "\n\r\t" for c in body))
    require(not any(unicodedata.category(c) in ("Cs", "Cf") for c in title + body))
    require(len(canonical(value)) <= MAX_INPUT, "size_limit")
    findings = privacy_findings(title + "\n" + body)
    if findings:
        raise FeedbackError("privacy_review_required")
    return dict(value)

def payload_digest(draft):
    return digest(canonical(dict(title=draft["title"], body=draft["body"])))

def marker(draft):
    return "<!-- aks-feedback:" + operation(draft["operation_id"]) + ":" + payload_digest(draft) + " -->"

def payload(draft):
    return dict(title=draft["title"], body=draft["body"] + "\n\n" + marker(draft))

def remote_match(row, draft, actor_id):
    expected = payload(draft)
    return (type(row) is dict and "pull_request" not in row
            and type(row.get("id")) is int and row["id"] > 0
            and type(row.get("user")) is dict and row["user"].get("id") == actor_id
            and type(row.get("number")) is int and row["number"] > 0
            and row.get("title") == expected["title"] and row.get("body") == expected["body"])

def receipt(row, draft, actor_id):
    require(remote_match(row, draft, actor_id), "remote_content_changed")
    number = row["number"]
    url = "https://github.com/" + REPOSITORY + "/issues/" + str(number)
    require(row.get("html_url") == url, "unexpected_remote_result")
    return dict(state="submitted", operation_id=draft["operation_id"],
                payload_sha256=payload_digest(draft), number=number, issue_id=row["id"], url=url, readback_verified=True)

def issue_summary(row):
    require(type(row) is dict and "pull_request" not in row and
            type(row.get("number")) is int and row["number"] > 0 and
            type(row.get("title")) is str and row.get("state") in ("open", "closed"),
            "unexpected_remote_result")
    title = row["title"]
    return dict(number=row["number"], title=title[:90], title_truncated=len(title) > 90,
                state=row["state"], url=f"https://github.com/{REPOSITORY}/issues/{row['number']}")


def issue_list(rows, page, offset):
    """Cursor positions count raw GitHub rows, including skipped pull requests."""
    require(type(rows) is list and len(rows) <= 20 and all(type(r) is dict for r in rows),
            "unexpected_remote_result")
    require(offset == 0 or offset < len(rows), "stale_cursor")
    items = []
    end = offset
    while end < len(rows) and len(items) < 12:
        if "pull_request" not in rows[end]:
            items.append(issue_summary(rows[end]))
        end += 1
    while True:
        cursor = (f"{page}:{end}" if end < len(rows) else
                  f"{page + 1}:0" if len(rows) == 20 else None)
        result = dict(state="issues", scope="updated_desc_live_not_snapshot", page=page,
                      fetched_count=len(rows), scanned_from=offset, scanned_to_exclusive=end,
                      returned_count=len(items), issues=items, next_cursor=cursor,
                      truncated=cursor is not None)
        if len(canonical(result)) + 1 <= 4096:
            return result
        # Resume at the first omitted Issue, even if the window also contains PRs.
        items.pop()
        end -= 1
        while "pull_request" in rows[end]:
            end -= 1


def issue_page(row, number, offset):
    require(type(row) is dict and "pull_request" not in row, "issue_unavailable")
    item = issue_summary(row)
    require(item["number"] == number and (row.get("body") is None or type(row["body"]) is str),
            "unexpected_remote_result")
    body = row.get("body") or ""
    require(offset == 0 or offset < len(body), "invalid_offset")
    item.update(title=row["title"], title_truncated=False)
    end = min(offset + 3000, len(body))
    while True:
        result = dict(state="issue", issue=item, offset=offset, total_chars=len(body),
                      body=body[offset:end], next_offset=end if end < len(body) else None,
                      body_sha256=digest(body.encode("utf-8")))
        if len(canonical(result)) + 1 <= 4096:
            return result
        require(end - offset > 1, "budget_blocked")
        end = (offset + end) // 2


def describe(command):
    if command == "version":
        return dict(state="ready", protocol="github-feedback/1", repository=REPOSITORY)
    if command == "capabilities":
        return dict(state="capabilities", repository=REPOSITORY,
                    commands={"version":"offline", "capabilities":"offline", "schema":"offline",
                              "prepare":"local_create", "status OP":"local_read", "preview OP OFFSET":"local_read",
                              "doctor":"authenticated_read", "list":"authenticated_read",
                              "list PAGE:OFFSET":"authenticated_read", "read NUMBER [OFFSET]":"authenticated_read",
                              "query OP":"authenticated_read_and_local_receipt",
                              "submit OP --reviewed SHA256":"explicit_remote_create",
                              "prepare-close":"authenticated_read_and_local_create",
                              "close-status OP":"local_read", "close-preview OP OFFSET":"local_read",
                              "close-query OP":"authenticated_read_and_local_receipt",
                              "close-submit OP --reviewed SHA256":"explicit_remote_close_completed"},
                    limits=dict(input_bytes=MAX_INPUT, title_chars=160, body_chars=12000, response_bytes=4096),
                    retry_policy="query_original_operation_only", credentials="memory_only",
                    automatic_submission=False)
    if command == "schema":
        return dict(state="schema", input=dict(type="object", required=["operation_id","title","body"],
                    additionalProperties=False, properties={
                    "operation_id":{"type":"string","format":"uuid","version":4},
                    "title":{"type":"string","minLength":1,"maxLength":160},
                    "body":{"type":"string","minLength":1,"maxLength":12000}}),
                    template={"operation_id":"<NEW_UUID_V4>","title":"<REDACTED_TITLE>","body":"<REVIEWED_REAL_FEEDBACK>"},
                    close_template={"operation_id":"<NEW_UUID_V4>","number":1,
                                    "expected_body_sha256":"<SHA256_FROM_READ>",
                                    "resolution":"<REVIEWED_FIX_REAL_TEST_AND_ACTIVATION_EVIDENCE>"},
                    close_semantics="Evidence stays local; only state=closed,state_reason=completed is sent. One PATCH attempt; query original ID after uncertainty.",
                    stdin="prepare or prepare-close; UTF-8 JSON", next_action="prepare_then_review_digest",
                    review="Caller must verify authorization and remove private facts; lint is only a precheck.")
    return None
