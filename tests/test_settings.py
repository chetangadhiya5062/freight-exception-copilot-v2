import pytest

from freight_exceptions.settings import DbSettings, SettingsError

ENV = {
    "POSTGRES_DB": "freight",
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p@ss/word",
    "POSTGRES_HOST": "127.0.0.1",
    "POSTGRES_PORT": "5432",
}


def test_url_is_built_and_password_is_escaped():
    s = DbSettings.from_env(ENV)
    assert s.port == 5432
    assert s.url == "postgresql://u:p%40ss%2Fword@127.0.0.1:5432/freight"


@pytest.mark.parametrize("name", sorted(ENV))
def test_missing_variable_raises(name):
    env = {k: v for k, v in ENV.items() if k != name}
    with pytest.raises(SettingsError, match=name):
        DbSettings.from_env(env)


def test_empty_variable_raises():
    with pytest.raises(SettingsError, match="POSTGRES_USER"):
        DbSettings.from_env({**ENV, "POSTGRES_USER": ""})


def test_non_integer_port_raises():
    with pytest.raises(SettingsError, match="POSTGRES_PORT"):
        DbSettings.from_env({**ENV, "POSTGRES_PORT": "abc"})


def test_reads_os_environ_by_default(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    assert DbSettings.from_env().db == "freight"


def test_temporal_settings_need_both_keys():
    from freight_exceptions.settings import SettingsError, TemporalSettings

    ok = {"TEMPORAL_ADDRESS": "127.0.0.1:7233", "TEMPORAL_TASK_QUEUE": "q"}
    s = TemporalSettings.from_env(ok)
    assert (s.address, s.task_queue) == ("127.0.0.1:7233", "q")
    for key in ok:
        env = {k: v for k, v in ok.items() if k != key}
        with pytest.raises(SettingsError, match=key):
            TemporalSettings.from_env(env)
