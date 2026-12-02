import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from app import auth


def _claims(supabase_url, **overrides):
    claims = {
        "sub": "account-123",
        "aud": "authenticated",
        "iss": f"{supabase_url}/auth/v1",
        "exp": int(time.time()) + 60,
    }
    claims.update(overrides)
    return claims


def test_authentication_verifies_supabase_es256_token(monkeypatch):
    supabase_url = "https://project.example"
    private_key = ec.generate_private_key(ec.SECP256R1())
    token = jwt.encode(_claims(supabase_url), private_key, algorithm="ES256")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", supabase_url)
    monkeypatch.setattr(
        auth,
        "_jwk_client",
        lambda url: SimpleNamespace(
            get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=private_key.public_key())
        ),
    )

    assert auth.get_current_user(f"Bearer {token}") == "account-123"


def test_authentication_rejects_bad_supabase_claims(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")
    secret = "test-signing-secret-with-32-bytes"
    monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)
    token = jwt.encode(
        _claims("https://project.example", aud="wrong-audience"),
        secret,
        algorithm="HS256",
    )

    with pytest.raises(HTTPException) as error:
        auth.get_current_user(f"Bearer {token}")

    assert error.value.status_code == 401


def test_authentication_fails_closed_when_bearer_is_missing(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")

    with pytest.raises(HTTPException) as error:
        auth.get_current_user(None)

    assert error.value.status_code == 401
