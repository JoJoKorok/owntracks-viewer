"""Basic-auth helpers for the viewer."""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
from typing import Any

from . import config


def hash_password(password: str, iterations: int = 200_000) -> dict[str, Any]:
    salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        iterations,
    ).hex()
    return {
        "salt": salt,
        "password_hash": password_hash,
        "iterations": iterations,
    }


def normalize_auth(auth: dict[str, Any]) -> dict[str, Any]:
    if "users" in auth:
        return auth

    username = auth.get("username")
    if not username:
        return {"realm": auth.get("realm", "OwnTracks Viewer"), "users": {}}

    return {
        "realm": auth.get("realm", "OwnTracks Viewer"),
        "users": {
            username: {
                "salt": auth.get("salt"),
                "password_hash": auth.get("password_hash"),
                "iterations": auth.get("iterations", 200_000),
            }
        },
    }


def _auth_from_env() -> dict[str, Any]:
    raw_json = config.env("OT_VIEWER_AUTH_JSON")
    if raw_json:
        return normalize_auth(json.loads(raw_json))

    username = config.env("OT_VIEWER_USERNAME")
    password = config.env("OT_VIEWER_PASSWORD")
    if username and password:
        return {
            "realm": config.env("OT_VIEWER_REALM", "OwnTracks Viewer"),
            "plain_users": {username: password},
            "users": {},
        }

    salt = config.env("OT_VIEWER_PASSWORD_SALT")
    password_hash = config.env("OT_VIEWER_PASSWORD_HASH")
    if username and salt and password_hash:
        return {
            "realm": config.env("OT_VIEWER_REALM", "OwnTracks Viewer"),
            "users": {
                username: {
                    "salt": salt,
                    "password_hash": password_hash,
                    "iterations": config.env_int("OT_VIEWER_PASSWORD_ITERATIONS", 200_000),
                }
            },
        }

    return {"realm": config.env("OT_VIEWER_REALM", "OwnTracks Viewer"), "users": {}}


def load_auth(path: Path | None = None) -> dict[str, Any]:
    auth_file = path or config.AUTH_FILE
    if auth_file.exists():
        return normalize_auth(json.loads(auth_file.read_text(encoding="utf-8")))
    return _auth_from_env()


def save_auth(data: dict[str, Any], path: Path | None = None) -> None:
    auth_file = path or config.AUTH_FILE
    auth_file.parent.mkdir(parents=True, exist_ok=True)
    auth_file.write_text(json.dumps(normalize_auth(data), indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(auth_file, 0o600)
    except OSError:
        pass


def verify_basic_auth(header: str | None) -> bool:
    auth = load_auth()

    if not header or not header.startswith("Basic "):
        return False

    try:
        encoded = header.split(" ", 1)[1].strip()
        decoded = base64.b64decode(encoded).decode("utf-8")
        username, password = decoded.split(":", 1)
    except Exception:
        return False

    plain_password = auth.get("plain_users", {}).get(username)
    if plain_password is not None:
        return hmac.compare_digest(password, str(plain_password))

    user = auth.get("users", {}).get(username)
    if not user:
        return False

    try:
        salt = bytes.fromhex(str(user["salt"]))
        iterations = int(user.get("iterations", 200_000))
        expected = str(user["password_hash"])
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations,
        ).hex()
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def auth_realm() -> str:
    return str(load_auth().get("realm", "OwnTracks Viewer"))


def main() -> None:
    data = load_auth()
    username = input("Username to add/update: ").strip()

    if not username:
        raise SystemExit("Username cannot be blank.")

    password = getpass.getpass("Password: ")
    password2 = getpass.getpass("Confirm password: ")

    if password != password2:
        raise SystemExit("Passwords did not match.")
    if not password:
        raise SystemExit("Password cannot be blank.")

    data.setdefault("realm", "OwnTracks Viewer")
    data.setdefault("users", {})
    data["users"][username] = hash_password(password)
    data.pop("plain_users", None)

    save_auth(data)
    print()
    print(f"Saved user: {username}")
    print(f"Auth file: {config.AUTH_FILE}")
    print("Plain password was not stored.")


if __name__ == "__main__":
    main()
