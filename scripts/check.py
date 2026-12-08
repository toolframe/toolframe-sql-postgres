"""Require real database and first-party coverage in full integration checks."""

import argparse
import importlib
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--skip-lint", action="store_true", help="Ruff is covered by the calling CI"
)
args = parser.parse_args()

if not os.environ.get("TOOLFRAME_POSTGRES_TEST_ADMIN_DSN"):
    raise SystemExit(
        "Set TOOLFRAME_POSTGRES_TEST_ADMIN_DSN for an isolated disposable PostgreSQL server"
    )
for module in [
    "toolframe_auth",
    "toolframe_mcp_auth",
    "toolframe_oidc_auth",
    "toolframe_demo_entry_register",
]:
    importlib.import_module(module)
root = Path(__file__).resolve().parents[1]
if not args.skip_lint:
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "src", "tests", "scripts"],
        cwd=root,
        check=True,
    )
report = root / "build/postgres/pytest.xml"
subprocess.run(
    [sys.executable, "-I", "-m", "pytest", "--tb=short", "-q", f"--junitxml={report}"],
    cwd=root,
    check=True,
)
if ET.parse(report).find(".//testcase/skipped") is not None:
    raise SystemExit("PostgreSQL integration requires every test to run")
