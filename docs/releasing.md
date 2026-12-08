# Releasing toolframe-sql-postgres

The distribution name is `toolframe-sql-postgres`. The version is defined in `pyproject.toml`.
Release tags must exactly match `v<project.version>`. Ordinary CI never uploads
packages. The manual `publish.yml` workflow reruns validation and publishes only
artifacts produced by that successful run.

## Validate

Run from the repository with Python 3.14.7 and uv 0.12.8:

```sh
python3.14 scripts/validate_release.py --output build/release-dist
```

The output must be new or empty. Before dependencies are published, append
`--wheelhouse /path/to/matching-wheels`. The check builds wheel and sdist, checks
metadata and licenses, runs Ruff and package tests against an installed wheel,
and installs each distribution into a separate fresh consumer environment.
Optional database/service integrations require their documented fixtures.

CI builds and tests the distributions on Ubuntu. The macOS job installs the
same validated wheel and checks its version, imports, plugin entry point and
`toolframe-postgres` console entry point. It also tests the native SQL parser.
A separate Linux job runs storage and consumer
integration tests with that wheel against PostgreSQL 16. The job runs the
transaction, isolation, backup and restore tests and exercises Auth, MCP Auth,
OIDC Auth and Entry Register. A skipped integration test fails the job.

Publish any newly required SDK version before the plugin. Compatible Core or SDK
updates alone do not require a plugin release. The coordinated order and native CLI channels are documented in
[Toolframe's release guide](https://github.com/toolframe/toolframe-core/blob/main/docs/releasing.md).

## Trusted Publishers

Create a GitHub environment named `pypi`. On PyPI, configure a normal or
pending Trusted Publisher with these values:

| Field | Value |
| --- | --- |
| Project | `toolframe-sql-postgres` |
| GitHub owner | `toolframe` |
| GitHub repository | `toolframe-sql-postgres` |
| Workflow filename | `publish.yml` |
| Environment | `pypi` |

If publishing from another owner, use that actual owner in the publisher binding.
Follow [PyPI's Trusted Publishing guide](https://docs.pypi.org/trusted-publishers/using-a-publisher/).
Only the publishing job receives `id-token: write`; no PyPI API-token secret is
needed. Configure environment reviewers and release-tag protections as appropriate.

Jobs that fetch sibling repositories support the optional read-only
`TOOLFRAME_READ_TOKEN` GitHub secret. It must be able to read those repositories
while they are private. Public siblings require no extra token; secrets are not
available to untrusted fork PRs. `TOOLFRAME_REPOSITORY_OWNER` overrides the trusted
sibling owner where the workflow exposes that variable.

## Publish and verify

After the release commit and matching tag are available remotely, manually run
`publish.yml` at the matching `v<project.version>` tag to publish to PyPI.
A branch or mismatched tag is rejected. Downloaded files are the artifacts from
that run; the publishing job does not rebuild them. Published files cannot be
replaced under the same version.

After PyPI publication, verify a clean installation:

```sh
uv venv --python 3.14.7 build/consumer
uv pip install --python build/consumer/bin/python 'toolframe-sql-postgres==0.2.2'
uv pip check --python build/consumer/bin/python
```

Test the specific artifact with dependencies from PyPI. Local artifact checks
alone do not demonstrate that the published package resolves correctly from
PyPI. Keep logs, hashes and exact revisions in CI artifacts or ignored local
evidence directories.
