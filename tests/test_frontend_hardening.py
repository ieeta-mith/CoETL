"""What the web application is built and served with, read from its config files rather than a
running stack - frontend tests stay out of scope by decision, but these files are plain text.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# The `tests` runner mounts the whole checkout read-only at /repo for exactly this reason: these
# files live under `frontend/`, which nothing else in that image needs.
REPO_ROOT = Path(os.environ.get("COETL_REPO", Path(__file__).resolve().parents[1]))
FRONTEND = REPO_ROOT / "frontend"
NEXT_CONFIG = (FRONTEND / "next.config.ts").read_text()
PROXY = (FRONTEND / "src" / "proxy.ts").read_text()
DOCKERFILE = (FRONTEND / "Dockerfile").read_text()


def test_the_build_is_standalone():
    assert re.search(r'^\s*output:\s*"standalone",?\s*$', NEXT_CONFIG, re.MULTILINE)


def test_source_maps_are_not_shipped_to_the_browser():
    assert re.search(r"^\s*productionBrowserSourceMaps:\s*false,?\s*$", NEXT_CONFIG, re.MULTILINE)


def test_the_static_security_headers_are_set():
    for key, value in (
        ("X-Frame-Options", "DENY"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ):
        assert f'key: "{key}", value: "{value}"' in NEXT_CONFIG, key


def test_the_csp_is_set_per_request_with_a_fresh_nonce():
    """Static headers (next.config.ts) cannot carry a nonce; proxy.ts runs per request."""
    assert "crypto.randomUUID()" in PROXY
    assert "Content-Security-Policy" in PROXY
    assert "frame-ancestors 'none'" in PROXY
    assert "object-src 'none'" in PROXY
    assert "'unsafe-eval'" not in PROXY

    script_src = re.search(r"script-src[^`\n]*", PROXY)
    assert script_src, "no script-src directive"
    assert "nonce-" in script_src.group()
    assert "'unsafe-inline'" not in script_src.group()


def test_the_runtime_image_is_the_standalone_output_not_a_second_install():
    assert "COPY --from=build --chown=node:node /app/.next/standalone ./" in DOCKERFILE
    assert "COPY --from=build --chown=node:node /app/.next/static ./.next/static" in DOCKERFILE
    assert "npm ci" not in DOCKERFILE.split("FROM base AS runtime")[1]
    assert DOCKERFILE.rstrip().endswith('CMD ["node", "server.js"]')


_SOURCE_FILES = tuple((FRONTEND / "src").rglob("*.ts")) + tuple((FRONTEND / "src").rglob("*.tsx"))


def test_no_stray_console_logging_in_the_app():
    pattern = re.compile(r"console\.(log|debug|info)\(")
    offenders = [str(path) for path in _SOURCE_FILES if pattern.search(path.read_text())]
    assert not offenders, offenders


def test_every_next_public_value_is_genuinely_public():
    """Each one is written into the browser bundle at build time - anyone who loads the page can
    read it. A name added here without checking that is a secret shipped to every browser."""
    known_public = {"NEXT_PUBLIC_API_URL"}
    pattern = re.compile(r"NEXT_PUBLIC_[A-Z0-9_]+")
    found = {match for path in _SOURCE_FILES for match in pattern.findall(path.read_text())}
    assert found == known_public, found
