"""No credential is committed, and none has a fallback.

Every file that is, or would be, in the repository is scanned for the ways a credential gets in: a token
or a private key written out, a password in a URL or a SQL statement, a secret assigned a literal, a
variable named like a credential given a default, a reference file that assigns a value to one. The
scan is a function of one file's text, so what it finds and what it lets through are both tested; the
last test runs it over the tree.

Tests are not scanned: they hold made-up values on purpose. Everything else is, the vendored stack
included - a copy of someone else's configuration is exactly where a default password turns up.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(os.environ.get("COETL_REPO", Path(__file__).resolve().parents[1]))

SECRETISH = r"(?:PASSWORD|PASSWD|PASS|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|_KEY|KEYS|JWKS)"

# (name, pattern). A match is a finding unless the text it matched is allowed below.
RULES: list[tuple[str, re.Pattern]] = [
    ("a signed token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "a password in a URL",
        re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"$]+:(?![$\{<%])[^\s/@'\"$]{3,}@"),
    ),
    ("a password in a SQL statement", re.compile(r"(?i)\bPASSWORD\s+'(?![$:%])[^']+'")),
    (
        "a secret assigned a literal",
        re.compile(
            r"(?i)\b[\w.-]*(?:password|passwd|secret|token|api_?key|private_?key)[\w.-]*[\"']?\s*[:=]\s*[\"'](?![$\{<%:])(?![^\"'\s]*://)[^\"'\s]{8,}[\"']"
        ),
    ),
    (
        "a credential with a default value",
        re.compile(rf"\$\{{[A-Z0-9_]*{SECRETISH}[A-Z0-9_]*:-(?!\}}|\[\]|\$\{{|\{{\"keys\":\[\]\}})[^}}]+\}}"),
    ),
    (
        "a credential with a default in code",
        re.compile(rf"(?:getenv|environ\.get)\(\s*[\"'][A-Z0-9_]*{SECRETISH}[A-Z0-9_]*[\"']\s*,\s*[\"'][^\"']+[\"']"),
    ),
    (
        "a credential set in an image",
        re.compile(rf"(?m)^\s*(?:ENV|ARG)\s+[A-Z0-9_]*{SECRETISH}[A-Z0-9_]*[= ]\s*[^\s$]+"),
    ),
]

# A file that is a reference of names to fill in has to assign nothing to one that is a credential.
REFERENCE_FILE = re.compile(rf"(?m)^[A-Z0-9_]*{SECRETISH}[A-Z0-9_]*=.+$")
REFERENCE_NAMES = (".env.example",)

SKIP_SUFFIXES = {".png", ".ico", ".svg", ".woff", ".woff2", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".lock"}
SKIP_NAMES = {"package-lock.json"}
MAX_BYTES = 1_000_000

# What the rules match and that is not a credential, with the reason. A line is allowed by the text it
# matches, in the file it is in, so a copy of the same line anywhere else is still a finding.
ALLOWED: list[tuple[str, str, str]] = [
    ("backend/api/routes/auth.py", 'RESET_PASSWORD_PATH = "/auth/reset-password"', "the path of a page, named for what it is for"),
    ("frontend/src/contexts/AuthContext.tsx", 'TOKEN_KEY = "coetl_access_token"', "the name a session is kept under in the browser, not a token"),
    ("deploy/set-db-passwords.sh", "PASSWORD '\"'", "a printf format: the value goes in at run time and is held to letters and digits"),
    (
        "supabase/utils/add-new-auth-keys.sh",
        r'${JWT_JWKS:-{\"keys\":[]}',
        "upstream's instructions to the operator, printed: an empty key set as the default, not a key",
    ),
    (
        "supabase/docker-compose.yml",
        "v1,whsec_VGhpcyBpcyBhbiBleGFtcGxlIG9mIGEgc2hvcnRlciBCYXNlNjQgc3RyaW5n",
        "upstream's own commented-out example, which is the Base64 of the sentence 'This is an example of a shorter Base64 string'",
    ),
    (
        "supabase/volumes/functions/main/index.ts",
        "'UNAUTHORIZED_",
        "the names of the errors the function answers with, not a token",
    ),
]


def scan(path: str, text: str) -> list[str]:
    """What is wrong with one file, as 'path: what' lines. Nothing in the result is the credential itself."""
    findings = []
    for name, pattern in RULES:
        for match in pattern.finditer(text):
            if any(path == p and fragment in match.group(0) for p, fragment, _ in ALLOWED):
                continue
            line = text.count("\n", 0, match.start()) + 1
            findings.append(f"{path}:{line}: {name}")
    if Path(path).name in REFERENCE_NAMES:
        for match in REFERENCE_FILE.finditer(text):
            findings.append(f"{path}:{text.count(chr(10), 0, match.start()) + 1}: a reference file assigns a value to a credential")
    return findings


# --- what the scan finds --------------------------------------------------------------------------------

FINDINGS = [
    ("a signed token", "KEY = 'eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoiYW5vbiJ9.c2lnbmF0dXJl'"),
    ("a private key", "-----BEGIN RSA PRIVATE KEY-----\nMIIE"),
    ("a password in a URL", "DATABASE_URL=postgresql://app:hunter2hunter2@db:5432/app"),
    ("a password in a SQL statement", "CREATE ROLE airflow WITH LOGIN PASSWORD 'airflow';"),
    ("a secret assigned a literal", 'api_secret = "abcdefgh12345678"'),
    ("a secret assigned a literal", "  AIRFLOW_PASSWORD: 'correct-horse-battery'"),
    ("a credential with a default value", "      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-postgres}"),
    ("a credential with a default value", "SECRET_KEY_BASE=${SECRET_KEY_BASE:-changeme}"),
    ("a credential with a default in code", 'password = os.getenv("DB_PASSWORD", "airflow")'),
    ("a credential with a default in code", "token = os.environ.get('API_TOKEN', 'dev-token')"),
    ("a credential set in an image", "ENV AIRFLOW_ADMIN_PASSWORD=admin"),
    ("a credential set in an image", "ARG JWT_SECRET super-secret-value"),
]


@pytest.mark.parametrize(("what", "text"), FINDINGS, ids=[f"{what}-{i}" for i, (what, _) in enumerate(FINDINGS)])
def test_each_way_a_credential_gets_in_is_found(what, text):
    found = scan("some/file", text)
    assert found and all(what in f or "some/file" in f for f in found)
    assert any(what in f for f in found), found


def test_a_reference_file_may_name_a_credential_and_may_not_give_it_a_value():
    assert scan(".env.example", "POSTGRES_PASSWORD=\nJWT_SECRET=\n") == []
    assert scan(".env.example", "POSTGRES_PASSWORD=hunter2\n") == [".env.example:1: a reference file assigns a value to a credential"]
    assert scan(".env.example", "SITE_URL=https://example.org\nLOG_LEVEL=INFO\n") == []


def test_what_is_found_is_never_the_credential_itself():
    secret = "super-secret-value-12345"
    assert not any(secret in f for f in scan("f", f'password = "{secret}"'))


# --- what it lets through ---------------------------------------------------------------------------------

FINE = [
    "      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?required}",
    "      JWT_JWKS: ${JWT_JWKS:-${JWT_SECRET}}",
    "      SUPABASE_PUBLISHABLE_KEY: ${SUPABASE_PUBLISHABLE_KEY:-}",
    "      #GOTRUE_JWT_KEYS: ${JWT_KEYS:-[]}",
    "      API_JWT_JWKS: ${JWT_JWKS:-{\"keys\":[]}}",
    "      PGRST_DB_URI: postgres://authenticator:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:5432/postgres",
    "ALTER USER authenticator WITH PASSWORD :'pgpass';",
    "alter user postgres with password '${new_passwd}';",
    "EXECUTE format('ALTER ROLE %I PASSWORD %L', r.rolname, 'x');",
    'password = os.getenv("DB_PASSWORD")',
    'token = os.environ.get("API_TOKEN", "")',
    'level = os.getenv("LOG_LEVEL", "INFO")',
    "ARG NEXT_PUBLIC_API_URL",
    "ENV NODE_ENV=production",
    "password = request.json['password']",
    "airflow_password: str = field(repr=False)",
    "export TOKEN=$(openssl rand -hex 16)",
]


@pytest.mark.parametrize("text", FINE)
def test_what_only_looks_like_a_credential_is_let_through(text):
    assert scan("some/file", text) == []


# --- the tree -----------------------------------------------------------------------------------------------


def files() -> list[str]:
    """What is, or would be, in the repository: tracked files and new ones that are not ignored."""
    git = ["git", "-c", f"safe.directory={REPO_ROOT}", "-C", str(REPO_ROOT)]
    try:
        result = subprocess.run(
            [*git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout, or git is not available")
    return sorted({p for p in result.stdout.decode().split("\0") if p})


def scanned(path: str) -> bool:
    p = Path(path)
    return not (path.startswith("tests/") or p.suffix in SKIP_SUFFIXES or p.name in SKIP_NAMES)


def test_nothing_in_the_tree_is_a_credential_or_has_a_default_for_one():
    paths = [p for p in files() if scanned(p)]
    assert len(paths) > 100, "the scan found suspiciously little to read"
    found = []
    for path in paths:
        full = REPO_ROOT / path
        if not full.is_file() or full.stat().st_size > MAX_BYTES:
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found += scan(path, text)
    assert not found, "\n" + "\n".join(found)


def test_every_exception_is_still_needed():
    """An exception for a line that is gone is a hole someone else's line could fall through."""
    texts = {}
    for path, fragment, reason in ALLOWED:
        assert reason
        full = REPO_ROOT / path
        texts.setdefault(path, full.read_text(encoding="utf-8") if full.is_file() else "")
        assert fragment in texts[path], f"{path} no longer has {fragment!r}"


# --- the reference file ----------------------------------------------------------------------------------------


# Read by deploy/check-env.sh and nothing else, on purpose: it is a deploy-time policy toggle
# about what that script accepts, not a value the running application behaves differently for.
# Excluded here by name, not by weakening the exclusion of deploy/ itself - every other name
# deploy/ reads is also read by the stack it configures, and this is checked once each so a
# future name added for the same reason has to earn its own line, not fall through a wider one.
NOT_READ_BY_THE_APPLICATION_ITSELF = {"ALLOW_PLAINTEXT_HTTP", "ALLOW_EMAIL_AUTOCONFIRM"}


def test_every_name_in_the_reference_is_read_by_something():
    """A name nothing reads is a value an operator is asked for, and a secret held, for no reason."""
    readers = [
        p for p in files()
        if not (p.startswith(("tests/", "deploy/", "frontend/node_modules/")) or p in (".env.example", "dev/make-env.sh") or p.endswith((".md", ".lock", "package-lock.json")))
    ]
    text = ""
    for path in readers:
        full = REPO_ROOT / path
        if full.is_file() and full.stat().st_size < 1_000_000:
            try:
                text += full.read_text(encoding="utf-8") + "\n"
            except UnicodeDecodeError:
                pass
    assert len(readers) > 100
    names = re.findall(r"^([A-Z_0-9]+)=", (REPO_ROOT / ".env.example").read_text(), flags=re.MULTILINE)
    unread = [
        name for name in names
        if name not in NOT_READ_BY_THE_APPLICATION_ITSELF and not re.search(rf"\b{re.escape(name)}\b", text)
    ]
    assert not unread, f"in .env.example and read by nothing: {unread}"


def test_the_exception_above_is_still_true_and_still_needed():
    """Mirrors test_every_exception_is_still_needed: the exception is read by check-env.sh, and would
    fail the test above without it (so it is not stale)."""
    check_env = (REPO_ROOT / "deploy" / "check-env.sh").read_text()
    for name in NOT_READ_BY_THE_APPLICATION_ITSELF:
        assert re.search(rf"\b{re.escape(name)}\b", check_env), f"{name} is no longer read by check-env.sh"
