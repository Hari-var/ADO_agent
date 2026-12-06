from unittest.mock import patch, sentinel

import pytest

from ado_tools import ado_adapter


_TEST_SECRET_VALUE = "test-only-secret-placeholder"


def test_get_ado_client_reads_pat_from_secrets_manager(monkeypatch):
    monkeypatch.setenv("ADO_ORG_URL", "https://example.invalid")
    monkeypatch.setenv("ADO_PAT_SECRET_NAME", "ado/pat")
    monkeypatch.delenv("ADO_PAT", raising=False)

    with patch.object(ado_adapter, "aws_get_secret", return_value=_TEST_SECRET_VALUE) as get_secret:
        with patch.object(ado_adapter, "BasicAuthentication", return_value=sentinel.credentials) as auth:
            with patch.object(ado_adapter, "Connection", return_value=sentinel.connection) as connection:
                assert ado_adapter.get_ado_client() is sentinel.connection

    get_secret.assert_called_once_with("ado/pat")
    auth.assert_called_once_with("", _TEST_SECRET_VALUE)
    connection.assert_called_once_with(
        base_url="https://example.invalid",
        creds=sentinel.credentials,
    )


def test_get_ado_client_requires_a_secret_manager_secret_id(monkeypatch):
    monkeypatch.setenv("ADO_ORG_URL", "https://example.invalid")
    monkeypatch.delenv("ADO_PAT_SECRET_NAME", raising=False)
    monkeypatch.setenv("ADO_PAT", _TEST_SECRET_VALUE)

    with pytest.raises(EnvironmentError, match="ADO_PAT_SECRET_NAME"):
        ado_adapter.get_ado_client()


def test_get_ado_client_rejects_an_empty_pat(monkeypatch):
    monkeypatch.setenv("ADO_ORG_URL", "https://example.invalid")
    monkeypatch.setenv("ADO_PAT_SECRET_NAME", "ado/pat")

    with patch.object(ado_adapter, "aws_get_secret", return_value=""):
        with pytest.raises(RuntimeError, match="Unable to load"):
            ado_adapter.get_ado_client()


def test_list_secrets_filters_by_prefix_and_returns_relative_names(monkeypatch):
    monkeypatch.setenv("AWS_SECRETS_MANAGER_SECRET_PREFIX", "team/")
    secret_names = [
        "team/db/password",
        "team/api-token",
        "team-other/not-included",
        "other/secret",
    ]

    with patch.object(ado_adapter, "aws_get_all_secrets", return_value=secret_names):
        assert ado_adapter.ado_list_keyvault_secrets() == ["db/password", "api-token"]


def test_get_secret_uses_prefix_and_raises_for_empty_value(monkeypatch):
    monkeypatch.setenv("AWS_SECRETS_MANAGER_SECRET_PREFIX", "team")

    with patch.object(ado_adapter, "aws_get_secret", return_value=_TEST_SECRET_VALUE) as get_secret:
        assert ado_adapter.ado_get_keyvault_secret("api-token") == _TEST_SECRET_VALUE
    get_secret.assert_called_once_with("team/api-token")

    with patch.object(ado_adapter, "aws_get_secret", return_value=""):
        with pytest.raises(ValueError, match="not found or is empty"):
            ado_adapter.ado_get_keyvault_secret("missing")


def test_copy_secret_uses_source_and_target_prefixes(monkeypatch):
    monkeypatch.setenv("AWS_SECRETS_MANAGER_SECRET_PREFIX", "default")

    with patch.object(ado_adapter, "aws_get_secret", return_value=_TEST_SECRET_VALUE) as get_secret:
        with patch.object(ado_adapter, "aws_set_secret") as set_secret:
            result = ado_adapter.ado_sync_secret_to_keyvault(
                secret_name="db-password",
                source_vault_name="staging",
                target_vault_name="production",
            )

    assert result == "Secret synced to AWS Secrets Manager."
    get_secret.assert_called_once_with("staging/db-password")
    set_secret.assert_called_once_with("production/db-password", _TEST_SECRET_VALUE)


def test_pipeline_secret_sync_fetches_from_prefix_without_returning_value(monkeypatch):
    monkeypatch.setenv("AWS_SECRETS_MANAGER_SECRET_PREFIX", "team")
    connection = sentinel.ado_connection

    with patch.object(ado_adapter, "ado_get_keyvault_secret", return_value=_TEST_SECRET_VALUE) as get_secret:
        with patch.object(ado_adapter, "get_ado_client", return_value=connection):
            with patch.object(ado_adapter, "_ado_update_variable_group") as update_group:
                result = ado_adapter.ado_sync_kv_secret_to_pipeline_variable(
                    project="project",
                    group_name="variables",
                    kv_secret_name="db-password",
                    is_secret=True,
                )

    assert "db-password" in result
    assert _TEST_SECRET_VALUE not in result
    get_secret.assert_called_once_with("db-password", "team")
    update_args = update_group.call_args.args
    assert update_args[:3] == (connection, "project", "variables")
    variable = update_args[3]["db-password"]
    assert variable.value == _TEST_SECRET_VALUE
    assert variable.is_secret is True
