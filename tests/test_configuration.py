import json
import subprocess
import sys
import time

import pytest
from conftest import caller
from jsonschema import Draft202012Validator
from toolframe_sdk import PluginError, RuntimeContext

from toolframe_sql_postgres.cli import main, read_environment, save_environment
from toolframe_sql_postgres.plugin import ADMIN_SERVICE, PostgresProvider, plugin

LIMIT_ENV = "TOOLFRAME_PLUGIN__SQL_POSTGRES__CONNECTION_LIMIT"
OLD_LIMIT_ENV = "TOOLFRAME_POSTGRES_CONNECTION_LIMIT"


def test_public_connection_limit_schema():
    schema = plugin.config_schema
    assert set(schema["properties"]) == {"connection_limit"}
    assert schema["additionalProperties"] is False
    limit = schema["properties"]["connection_limit"]
    assert limit["x-toolframe-env"] is True
    assert limit["default"] == 16
    validator = Draft202012Validator(schema)
    assert validator.is_valid({})
    for value in (1, 16, 128):
        assert validator.is_valid({"connection_limit": value})
    for value in (0, 129, True, 1.5, "8"):
        assert not validator.is_valid({"connection_limit": value})


@pytest.mark.parametrize(("config", "limit"), [({}, 16), ({"connection_limit": 1}, 1)])
async def test_provider_limits_connections_using_effective_config(
    database, tmp_path, monkeypatch, config, limit
):
    monkeypatch.setenv(LIMIT_ENV, "32")
    provider = PostgresProvider(
        RuntimeContext(
            None,
            plugin_id="sql-postgres",
            generation="one",
            config=config,
            state_directory=tmp_path,
        )
    )
    await provider.activate()
    try:
        for _ in range(limit):
            assert not provider.capacity.locked()
            connection = await provider.connect("alpha", time.time() + 5)
        assert provider.capacity.locked()
        await provider.release(connection)
        assert not provider.capacity.locked()
    finally:
        await provider.dispose()


async def test_failed_activation_cleanup_preserves_legacy_key_error(monkeypatch):
    monkeypatch.setenv(OLD_LIMIT_ENV, "")
    monkeypatch.setenv(LIMIT_ENV, "32")
    monkeypatch.delenv("TOOLFRAME_POSTGRES_DSN", raising=False)
    provider = PostgresProvider(
        RuntimeContext(None, plugin_id="sql-postgres", generation="one")
    )
    cleanup = {"root_id": "activation"}
    with pytest.raises(PluginError) as error:
        try:
            await provider.activate()
        finally:
            with caller(admin=True):
                await provider.invoke(ADMIN_SERVICE, "cleanup_root", cleanup)
    assert error.value.code == "postgres_config_invalid"
    assert str(error.value) == f"Replace {OLD_LIMIT_ENV} with {LIMIT_ENV}"
    with caller(), pytest.raises(PluginError, match="host-only"):
        await provider.invoke(ADMIN_SERVICE, "cleanup_root", cleanup)


async def test_cleanup_after_settings_load_and_before_database_activation(database):
    provider = PostgresProvider(
        RuntimeContext(None, plugin_id="sql-postgres", generation="one")
    )
    with pytest.raises(PluginError) as error:
        try:
            await provider.activate()
        finally:
            with caller(admin=True, application="other-application"):
                await provider.invoke(
                    ADMIN_SERVICE, "cleanup_root", {"root_id": "activation"}
                )
    assert error.value.code == "storage_directory_missing"


def run_with_file(path, *child_args):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "toolframe_sql_postgres.cli",
            "run",
            "--env-file",
            str(path),
            "--",
            sys.executable,
            *child_args,
        ],
        capture_output=True,
        check=False,
        text=True,
    )


def test_run_accepts_connection_limit_alongside_private_settings(tmp_path, monkeypatch):
    path = tmp_path / "runtime.json"
    values = {
        "TOOLFRAME_POSTGRES_APPLICATION_ID": "test-app",
        "TOOLFRAME_POSTGRES_DSN": "test-manager-dsn",
        "TOOLFRAME_POSTGRES_STORES": "{}",
        "TOOLFRAME_POSTGRES_PG_DUMP": "/operator/pg_dump",
        LIMIT_ENV: "7",
    }
    save_environment(path, values)
    monkeypatch.setenv(LIMIT_ENV, "4")
    monkeypatch.delenv(OLD_LIMIT_ENV, raising=False)
    admin_keys = ("TOOLFRAME_POSTGRES_SETUP_DSN", "TOOLFRAME_POSTGRES_TEST_ADMIN_DSN")
    for key in admin_keys:
        monkeypatch.setenv(key, "admin-only")
    result = run_with_file(
        path,
        "-c",
        "import json, os, sys\nprint(json.dumps([os.getenv(k) for k in sys.argv[1:]]))",
        *values,
        *admin_keys,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [*values.values(), None, None]


def test_setup_retains_connection_limit_in_existing_runtime_file(
    database, tmp_path, monkeypatch
):
    path = tmp_path / "runtime.json"
    save_environment(path, {**database["env"], LIMIT_ENV: "7"})
    monkeypatch.setenv("TOOLFRAME_POSTGRES_SETUP_DSN", database["admin"])
    main(
        [
            "setup",
            "--application-id",
            "application-1",
            "--database",
            database["database"],
            "--owner",
            "alpha",
            "--output",
            str(path),
        ]
    )
    assert read_environment(path)[LIMIT_ENV] == "7"


@pytest.mark.parametrize("source", ["file", "process"])
def test_run_rejects_legacy_key_by_name_only(tmp_path, monkeypatch, source):
    path = tmp_path / "runtime.json"
    values = {"TOOLFRAME_POSTGRES_DSN": "private-file-value"}
    monkeypatch.delenv(OLD_LIMIT_ENV, raising=False)
    if source == "file":
        values[OLD_LIMIT_ENV] = "retired-file-value"
    else:
        values[LIMIT_ENV] = "4"
        monkeypatch.setenv(OLD_LIMIT_ENV, "retired-process-value")
    save_environment(path, values)
    result = run_with_file(path, "-c", "print('started')")
    assert result.returncode == 1
    assert result.stdout == ""
    assert (
        result.stderr.strip()
        == f"postgres_config_invalid: Replace {OLD_LIMIT_ENV} with {LIMIT_ENV}"
    )


@pytest.mark.parametrize(
    "key",
    [
        "TOOLFRAME_PLUGIN__OTHER__CONNECTION_LIMIT",
        "TOOLFRAME_PLUGIN__SQL_POSTGRES__PG_RESTORE",
        "TOOLFRAME_POSTGRES_SETUP_DSN",
        "TOOLFRAME_POSTGRES_TEST_ADMIN_DSN",
    ],
)
def test_private_file_rejects_unapproved_keys(tmp_path, key):
    path = tmp_path / "runtime.json"
    save_environment(path, {LIMIT_ENV: "7", key: "private-file-value"})
    with pytest.raises(PluginError) as error:
        read_environment(path)
    assert error.value.code == "credentials_invalid"
    assert "private-file-value" not in str(error.value)
