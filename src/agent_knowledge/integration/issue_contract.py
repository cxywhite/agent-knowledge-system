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

def describe(command):
    if command == "version":
        return dict(state="ready", protocol="github-feedback/1", repository=REPOSITORY)
    if command == "capabilities":
        return dict(state="capabilities", repository=REPOSITORY,
                    commands={"version":"offline", "capabilities":"offline", "schema":"offline",
                              "prepare":"local_create", "status OP":"local_read", "preview OP OFFSET":"local_read",
                              "doctor":"authenticated_read", "list":"authenticated_read",
                              "query OP":"authenticated_read_and_local_receipt",
                              "submit OP --reviewed SHA256":"explicit_remote_create"},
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
                    stdin="prepare only; UTF-8 JSON", next_action="prepare_then_review_digest",
                    review="Caller must verify authorization and remove private facts; lint is only a precheck.")
    return None
