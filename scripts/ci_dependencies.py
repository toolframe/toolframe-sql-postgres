"""Select and consume the published Toolframe dependencies of a candidate wheel."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts/pypi_selection.py"


def resolve(directory, wheel, mode, *, selected=None):
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    groups = config.get("dependency-groups", {})
    settings = config.get("tool", {}).get("toolframe-compatibility", {})
    args = [sys.executable, HELPER, "resolve", "--output", directory]
    separate = mode == "application" and settings.get("separate-application")
    requirements = [] if separate else list(groups.get("dev", ()))
    if not separate:
        args.extend(("--candidate-wheel", wheel))
    if mode == "application":
        requirements.extend(groups.get("compatibility", ()))
        requirements.extend(settings.get("application-dependencies", ()))
    else:
        requirements = [r for r in requirements if not r.startswith("toolframe-core")]
        requirements.extend(settings.get("test-dependencies", ()))
    if selected is not None:
        args.extend(("--requirements", selected / "constraints.txt"))
    if mode == "minimum":
        (sdk,) = [
            r
            for r in config["project"]["dependencies"]
            if r.startswith("toolframe-sdk")
        ]
        (floor,) = re.findall(r">=\s*([\w.]+)", sdk)
        requirements.append(f"toolframe-sdk=={floor}")
    for requirement in requirements:
        args.extend(("--requirement", requirement))
    subprocess.run(args, check=True)
    if selected is not None:
        shared = json.loads((selected / "selection.json").read_text())["packages"]
        resolved = json.loads((directory / "selection.json").read_text())["packages"]
        for name, release in shared.items():
            if resolved.get(name) != release:
                raise ValueError(
                    f"The PostgreSQL selection changed the verified wheels for {name}"
                )


def constraints(directory, wheel, destination, *, application=False):
    command = [
        sys.executable,
        HELPER,
        "verify",
        "--directory",
        directory,
        "--wheel-constraints",
        destination,
    ]
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    settings = config.get("tool", {}).get("toolframe-compatibility", {})
    if not application or not settings.get("separate-application"):
        command.extend(("--candidate-wheel", wheel))
    subprocess.run(command, check=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument(
        "--mode", choices=("minimum", "latest", "application"), required=True
    )
    parser.add_argument(
        "--resolve", action="store_true", help="Create a fresh PyPI selection"
    )
    parser.add_argument("--sdk-driver", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--constraints", type=Path)
    args = parser.parse_args()
    if args.resolve:
        resolve(args.directory, args.wheel, args.mode)
    if args.constraints:
        constraints(
            args.directory,
            args.wheel,
            args.constraints,
            application=args.mode == "application",
        )
    if args.sdk_driver:
        if args.mode == "application" or not args.report:
            parser.error("--sdk-driver requires an SDK endpoint and --report")
        with tempfile.TemporaryDirectory() as temp:
            selected = constraints(
                args.directory, args.wheel, Path(temp) / "constraints.txt"
            )
            wheels = [
                Path.from_uri(line.split(" @ ", 1)[1].split("#", 1)[0])
                for line in selected.read_text().splitlines()
                if line and not line.startswith("#")
            ]
        (sdk,) = [p for p in wheels if p.name.startswith("toolframe_sdk-")]
        command = [
            "uv",
            "run",
            "--no-project",
            "--python",
            sys.executable,
            "--with",
            "packaging>=25",
            "python",
            args.sdk_driver,
            "--project",
            ROOT,
            "--mode",
            args.mode,
            "--wheel",
            args.wheel,
            "--sdk-wheel",
            sdk,
            "--output",
            args.report,
        ]
        for path in wheels:
            if path != sdk:
                command.extend(("--dependency-wheel", path))
        subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
