import os

import settings


def test_parse_ignores_comments_and_strips_quotes():
    text = "# comment\n\nA=1\nB = 'two words'\nC=\"x\"\nnot a setting\nD=\n"
    assert settings.parse(text) == {"A": "1", "B": "two words", "C": "x", "D": ""}


def test_config_path_from_argv_and_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("HALLERSEED_CONFIG", raising=False)
    assert settings.config_path(["prog"]) is None
    assert str(settings.config_path(["prog", "--config", "a.env"])) == "a.env"
    assert str(settings.config_path(["prog", "--config=b.env"])) == "b.env"
    monkeypatch.setenv("HALLERSEED_CONFIG", "c.env")
    assert str(settings.config_path(["prog"])) == "c.env"


def test_environment_wins_over_file(tmp_path, monkeypatch):
    f = tmp_path / "x.env"
    f.write_text("HS_TEST_A=file\nHS_TEST_B=file\n")
    monkeypatch.setenv("HS_TEST_A", "env")
    monkeypatch.setattr(settings, "_loaded", [])
    settings.load(["prog", "--config", str(f)])
    assert os.environ["HS_TEST_A"] == "env"
    assert os.environ["HS_TEST_B"] == "file"
    monkeypatch.delenv("HS_TEST_B")


def test_strip_config_args():
    assert settings.strip_config_args(["--config", "f", "--port", "1", "--config=g"]) == ["--port", "1"]
