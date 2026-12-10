import os

import pytest
from sqlalchemy.engine import make_url

from backend import config
from backend.config import (
    ConfigurationError,
    build_postgres_url,
    get_mongo_settings,
    get_postgres_url,
    mask_url,
)


# ---------------- PostgreSQL ----------------

def test_postgres_url_takes_precedence(clean_env, monkeypatch):
    monkeypatch.setenv("POSTGRES_URL", "postgresql+psycopg://a:b@db.example:5433/x")
    monkeypatch.setenv("POSTGRES_HOST", "ignored")
    assert get_postgres_url() == "postgresql+psycopg://a:b@db.example:5433/x"


@pytest.mark.parametrize("prefix", ["postgres://", "postgresql://"])
def test_plain_postgres_url_uses_psycopg_driver(clean_env, monkeypatch, prefix):
    monkeypatch.setenv("POSTGRES_URL", f"{prefix}u:p@localhost:5432/vehicle_db")
    assert get_postgres_url().startswith("postgresql+psycopg://")


def set_parts(monkeypatch, password="s3cret"):
    monkeypatch.setenv("POSTGRES_HOST", "localhost")
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv("POSTGRES_DB", "vehicle_db")
    monkeypatch.setenv("POSTGRES_USER", "vehicle_admin")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)


def test_postgres_url_built_from_parts(clean_env, monkeypatch):
    set_parts(monkeypatch)
    url = make_url(get_postgres_url())
    assert (url.drivername, url.host, url.port, url.database, url.username, url.password) == (
        "postgresql+psycopg", "localhost", 5432, "vehicle_db", "vehicle_admin", "s3cret"
    )


@pytest.mark.parametrize("password", ["p@ss:w/rd#1", "with space", "a%b?c&d=e"])
def test_special_character_passwords_are_encoded(clean_env, monkeypatch, password):
    set_parts(monkeypatch, password)
    url = get_postgres_url()
    assert make_url(url).password == password
    assert make_url(url).host == "localhost"


def test_missing_postgres_config_names_variables_without_secrets(clean_env, monkeypatch):
    monkeypatch.setenv("POSTGRES_HOST", "localhost")
    monkeypatch.setenv("POSTGRES_PASSWORD", "TopSecret123")
    with pytest.raises(ConfigurationError) as info:
        get_postgres_url()
    message = str(info.value)
    assert "POSTGRES_USER" in message and "POSTGRES_DB" in message
    assert "TopSecret123" not in message


def test_invalid_port_is_reported(clean_env, monkeypatch):
    set_parts(monkeypatch)
    monkeypatch.setenv("POSTGRES_PORT", "not-a-port")
    with pytest.raises(ConfigurationError, match="POSTGRES_PORT"):
        get_postgres_url()


def test_build_postgres_url_rejects_bad_port():
    with pytest.raises(ConfigurationError):
        build_postgres_url("h", "x", "d", "u", "p")


# ---------------- MongoDB ----------------

def test_mongo_url(clean_env, monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb://u:p@localhost:27018/")
    settings = get_mongo_settings()
    assert settings.uri == "mongodb://u:p@localhost:27018/"
    assert settings.database == "vehicle_telemetry"
    assert settings.timeout_ms == 5000


def test_mongo_uri_alias(clean_env, monkeypatch):
    monkeypatch.setenv("MONGO_URI", "mongodb://alias:27017/")
    assert get_mongo_settings().uri == "mongodb://alias:27017/"


def test_mongo_url_preferred_over_uri(clean_env, monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb://primary:27017/")
    monkeypatch.setenv("MONGO_URI", "mongodb://alias:27017/")
    assert get_mongo_settings().uri == "mongodb://primary:27017/"


def test_mongo_database_and_timeout(clean_env, monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb://h/")
    monkeypatch.setenv("MONGO_DATABASE", "custom_db")
    monkeypatch.setenv("MONGO_TIMEOUT_MS", "1234")
    settings = get_mongo_settings()
    assert (settings.database, settings.timeout_ms) == ("custom_db", 1234)


def test_missing_mongo_config(clean_env):
    with pytest.raises(ConfigurationError, match="MONGO_URL"):
        get_mongo_settings()


def test_mongo_settings_repr_hides_credentials(clean_env, monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb://admin:TopSecret@localhost:27018/")
    assert "TopSecret" not in repr(get_mongo_settings())


# ---------------- .env loading ----------------

def test_default_env_file_is_absolute_project_root():
    assert config.DEFAULT_ENV_FILE.is_absolute()
    assert config.DEFAULT_ENV_FILE == config.PROJECT_ROOT / ".env"
    assert (config.PROJECT_ROOT / "backend" / "config.py").is_file()


def test_env_file_loaded_independent_of_working_directory(clean_env, monkeypatch, tmp_path):
    clean_env.write_text(
        "POSTGRES_URL=postgresql+psycopg://f:g@from-env-file:5432/db\n"
        "MONGO_URI=mongodb://from-env-file:27018/\n"
    )
    other_dir = tmp_path / "somewhere" / "else"
    other_dir.mkdir(parents=True)
    monkeypatch.chdir(other_dir)
    try:
        assert make_url(get_postgres_url()).host == "from-env-file"
        assert get_mongo_settings().uri == "mongodb://from-env-file:27018/"
    finally:
        # load_dotenv writes into os.environ; monkeypatch cannot undo that.
        os.environ.pop("POSTGRES_URL", None)
        os.environ.pop("MONGO_URI", None)


def test_real_environment_overrides_env_file(clean_env, monkeypatch):
    clean_env.write_text("MONGO_URL=mongodb://from-file/\n")
    monkeypatch.setenv("MONGO_URL", "mongodb://from-process/")
    assert get_mongo_settings().uri == "mongodb://from-process/"


# ---------------- masking ----------------

@pytest.mark.parametrize("url, expected", [
    ("postgresql+psycopg://user:pw@localhost:5432/vehicle_db", "postgresql+psycopg://localhost:5432/vehicle_db"),
    ("mongodb://admin:secret@localhost:27018/?authSource=admin", "mongodb://localhost:27018"),
    ("mongodb://localhost:27017", "mongodb://localhost:27017"),
    (None, "<not set>"),
])
def test_mask_url(url, expected):
    assert mask_url(url) == expected
