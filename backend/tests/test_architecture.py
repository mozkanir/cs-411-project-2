"""Architecture rules checked automatically.

- AD-6 / NFR-SEC-02: every API endpoint requires a signed-in user, except a short
  list of public endpoints.
- AD-3: a module never imports another module's repository or models.
"""

import ast
import re
from pathlib import Path

PUBLIC_ENDPOINTS = {
    ("GET", "/api/health"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/logout"),
    # The careers page: published external postings only (NFR-SEC-05).
    ("GET", "/api/careers/postings"),
    ("GET", "/api/careers/postings/{posting_id}"),
}

APP_DIR = Path(__file__).resolve().parent.parent / "app"
BUSINESS_MODULES = {"platform", "core_hr", "talent", "analytics", "ai"}


def test_nfr_sec_02_every_endpoint_rejects_anonymous_requests(app, client):
    checked = 0
    # The OpenAPI document lists every API endpoint of the application.
    for route_path, operations in app.openapi()["paths"].items():
        for method in operations:
            method = method.upper()
            if (method, route_path) in PUBLIC_ENDPOINTS:
                continue
            # Fill path parameters with a dummy id, e.g. /api/users/{user_id} -> /api/users/1
            path = re.sub(r"\{[^}]+\}", "1", route_path)
            response = client.request(method, path, json={})
            assert response.status_code == 401, f"{method} {route_path} is not protected"
            checked += 1
    assert checked >= 10


def _module_of(path: Path) -> str | None:
    parts = path.relative_to(APP_DIR).parts
    return parts[0] if parts and parts[0] in BUSINESS_MODULES else None


def test_ad_3_modules_do_not_import_other_modules_repositories_or_models():
    violations = []
    for file in APP_DIR.rglob("*.py"):
        own_module = _module_of(file)
        if own_module is None:
            continue
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            parts = node.module.split(".")
            imported_names = {alias.name for alias in node.names}
            if len(parts) >= 2 and parts[0] == "app" and parts[1] in BUSINESS_MODULES and parts[1] != own_module:
                if {"repository", "models"} & (set(parts) | imported_names):
                    violations.append(f"{file.relative_to(APP_DIR)} imports {node.module}")
    assert not violations, violations
