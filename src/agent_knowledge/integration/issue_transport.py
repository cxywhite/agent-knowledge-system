"""Fixed GitHub transport. Credentials never enter argv, files or returned data."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import stat

from agent_knowledge.integration.issue_contract import FeedbackError, PREFIX, require

def checked_binary(spec):
    # Read-only executable verification. System executables may have legitimate hardlinks.
    path = Path(spec["path"])
    require(path.is_absolute() and not str(path).startswith(("//", "\\\\")), "dependency_unavailable")
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
                "dependency_unavailable")
    require(stat.S_ISREG(info.st_mode), "dependency_unavailable")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == spec["sha256"], "dependency_changed")
    return path

class GitHub:
    def __init__(self, bindings, cwd):
        self.bindings, self.cwd, self._secret = bindings, Path(cwd), None

    def binary(self, key):
        return str(checked_binary(self.bindings[key]))

    def environment(self):
        keep = {"systemroot","windir","userprofile","appdata","localappdata","programdata","temp","tmp",
                "http_proxy","https_proxy","all_proxy","no_proxy"}
        env = {k:v for k,v in os.environ.items() if k.lower() in keep}
        env.update(GCM_INTERACTIVE="Never", GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_COUNT="0",
                   PATH=os.pathsep.join((str(Path(self.bindings["git"]["path"]).parent),
                                         str(Path(self.bindings["gcm"]["path"]).parent),
                                         str(Path(self.bindings["curl"]["path"]).parent))))
        return env

    def secret(self):
        if self._secret is None:
            # Validate Git even though GCM is invoked directly: GCM may resolve it internally.
            self.binary("git")
            exe = self.binary("gcm")
            try:
                result = subprocess.run([exe, "get"], input=b"protocol=https\nhost=github.com\n\n",
                    capture_output=True, timeout=30, shell=False, cwd=self.cwd, env=self.environment())
            except subprocess.TimeoutExpired:
                raise FeedbackError("credential_timeout") from None
            except OSError:
                raise FeedbackError("credential_access_denied") from None
            require(result.returncode == 0, "credential_unavailable")
            require(len(result.stdout) <= 65536, "credential_response_invalid")
            try:
                fields = dict(line.split("=",1) for line in result.stdout.decode("utf-8").splitlines() if "=" in line)
                value = fields.get("password", "")
                require(1 <= len(value) <= 4096 and value.isascii() and value.isprintable(), "auth_required")
            except (ValueError, UnicodeError):
                raise FeedbackError("auth_required") from None
            self._secret = value
        return self._secret

    def __call__(self, path, method="GET", data=None):
        allowed = (path == "/user" or path == PREFIX or path == PREFIX + "/issues"
                   or re.fullmatch(re.escape(PREFIX) + r"/issues/[1-9][0-9]{0,9}", path)
                   or re.fullmatch(re.escape(PREFIX) + r"/issues\?[A-Za-z0-9=&%_.:+-]+", path))
        close = (method == "PATCH" and re.fullmatch(re.escape(PREFIX) + r"/issues/[1-9][0-9]{0,9}", path)
                 and type(data) is dict and data == {"state": "closed", "state_reason": "completed"})
        require(allowed and (method == "GET" and data is None or method == "POST" and path == PREFIX + "/issues" or close),
                "unsupported_remote_action")
        exe = self.binary("curl")
        secret = self.secret()
        lines = ["url = " + json.dumps("https://api.github.com" + path),
                 "request = " + json.dumps(method),
                 "header = " + json.dumps("Authorization: Bearer " + secret),
                 "header = " + json.dumps("Accept: application/vnd.github+json"),
                 "header = " + json.dumps("X-GitHub-Api-Version: 2022-11-28"),
                 "header = " + json.dumps("User-Agent: agent-knowledge-feedback"),
                 "header = " + json.dumps("Content-Type: application/json")]
        if data is not None:
            lines.append("data = " + json.dumps(json.dumps(data, ensure_ascii=True, allow_nan=False)))
        try:
            result = subprocess.run([exe, "--disable", "--config", "-", "--silent", "--show-error",
                "--proto", "=https", "--connect-timeout", "10", "--max-time", "45",
                "--max-filesize", "4194304", "--write-out", "\n%{http_code}"],
                input=("\n".join(lines)+"\n").encode("utf-8"), capture_output=True, timeout=50,
                shell=False, cwd=self.cwd, env=self.environment())
        except subprocess.TimeoutExpired:
            raise FeedbackError("network_timeout") from None
        except OSError:
            raise FeedbackError("transport_access_denied") from None
        require(result.returncode == 0 and len(result.stdout) <= 4194304, "network_unavailable")
        try:
            body, code = result.stdout.rsplit(b"\n",1)
            code = int(code)
        except (ValueError, TypeError):
            raise FeedbackError("unexpected_remote_result") from None
        if code in (401,403):
            raise FeedbackError("auth_required" if code == 401 else "remote_permission_or_rate_limit")
        require(200 <= code < 300, "remote_request_failed")
        try:
            return json.loads(body)
        except (ValueError, UnicodeError):
            raise FeedbackError("unexpected_remote_result") from None
