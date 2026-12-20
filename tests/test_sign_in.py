"""X2 part 2: what the browser needs to sign in, and the emulator guard.

/api/config hands the browser Firebase's web config (from the environment,
never the repo) in accounts mode only. With FIREBASE_AUTH_EMULATOR_HOST set,
firebase-admin accepts unsigned tokens, so accounts mode refuses to start
unless the app listens on a loopback address.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import accounts
import app as app_module
from test_accounts import PROJECT, fake_verifier

ROOT = Path(__file__).resolve().parent.parent
EMULATOR = {accounts.EMULATOR_VAR: "127.0.0.1:9099"}
REAL = {accounts.API_KEY_VAR: "web-key", accounts.AUTH_DOMAIN_VAR: "example.firebaseapp.com"}


def test_web_config_from_the_environment():
    assert accounts.web_config(REAL, PROJECT) == {"firebase": {
        "apiKey": "web-key", "authDomain": "example.firebaseapp.com", "projectId": PROJECT}}
    padded = {k: f"  {v} " for k, v in REAL.items()}
    assert accounts.web_config(padded, PROJECT) == accounts.web_config(REAL, PROJECT)


def test_web_config_with_the_emulator_needs_no_key():
    assert accounts.web_config(EMULATOR, PROJECT) == {
        "firebase": {"apiKey": accounts.EMULATOR_API_KEY,
                     "authDomain": f"{PROJECT}.firebaseapp.com", "projectId": PROJECT},
        "auth_emulator": "http://127.0.0.1:9099"}
    both = accounts.web_config({**EMULATOR, **REAL}, PROJECT)
    assert both["firebase"]["apiKey"] == "web-key"
    assert both["auth_emulator"] == "http://127.0.0.1:9099"


@pytest.mark.parametrize("env, missing", [
    ({}, "FIREBASE_API_KEY and FIREBASE_AUTH_DOMAIN"),
    ({accounts.API_KEY_VAR: "k"}, "FIREBASE_AUTH_DOMAIN"),
    ({accounts.AUTH_DOMAIN_VAR: "d", accounts.API_KEY_VAR: " "}, "FIREBASE_API_KEY"),
])
def test_web_config_without_the_emulator_needs_key_and_domain(env, missing):
    with pytest.raises(ValueError, match=f"needs {missing} "):
        accounts.web_config(env, PROJECT)


def test_config_carries_the_web_config_in_accounts_mode_only(tmp_path):
    web = accounts.web_config(EMULATOR, PROJECT)
    signed = app_module.create_app(tmp_path / "a" / "app.db", verifier=fake_verifier,
                                   web_config=web)
    assert signed.test_client().get("/api/config").get_json() == {
        "demo": False, "inbox_url": None, "accounts": True, **web}
    plain = app_module.create_app(tmp_path / "b" / "app.db", web_config=web)
    assert plain.test_client().get("/api/config").get_json() == {"demo": False,
                                                                 "inbox_url": None}


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "LOCALHOST", "::1", "[::1]",
                                  "127.0.0.2"])
def test_the_emulator_is_allowed_on_loopback(host):
    assert accounts.emulator_refusal(EMULATOR, host) is None


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.20", "10.0.0.5", "tabby.example",
                                  ""])
def test_the_emulator_is_refused_off_loopback(host):
    refusal = accounts.emulator_refusal(EMULATOR, host)
    assert refusal and "unsigned emulator tokens" in refusal


def test_without_the_emulator_any_host_is_fine():
    assert accounts.emulator_refusal({}, "0.0.0.0") is None
    assert accounts.emulator_refusal({accounts.EMULATOR_VAR: " "}, "0.0.0.0") is None


def run_app(tmp_path, env, *args):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("FIREBASE_")}
    return subprocess.run([sys.executable, str(ROOT / "app.py"), "--db",
                           str(tmp_path / "data" / "app.db"), *args],
                          env={**clean, **env}, capture_output=True, text=True, timeout=30)


def test_app_refuses_accounts_mode_with_the_emulator_off_loopback(tmp_path):
    result = run_app(tmp_path, {accounts.PROJECT_VAR: PROJECT, **EMULATOR},
                     "--host", "0.0.0.0", "--port", "1", "--service-port", "1")
    assert result.returncode == 2
    assert "unsigned emulator tokens" in result.stderr
    assert not (tmp_path / "data").exists()   # stopped before the service or app.db


def test_app_refuses_accounts_mode_without_the_web_config(tmp_path):
    result = run_app(tmp_path, {accounts.PROJECT_VAR: PROJECT},
                     "--port", "1", "--service-port", "1")
    assert result.returncode == 2
    assert "needs FIREBASE_API_KEY and FIREBASE_AUTH_DOMAIN" in result.stderr
    assert not (tmp_path / "data").exists()
