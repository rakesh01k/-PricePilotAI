import os
from functools import lru_cache
from typing import Optional

import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient


def auth_required() -> bool:
    return os.getenv("AUTH_REQUIRED", "true").casefold() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=4)
def _jwk_client(supabase_url: str) -> PyJWKClient:
    return PyJWKClient(
        f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json",
        timeout=5,
        cache_keys=True,
    )


def get_current_user(authorization: Optional[str] = Header(default=None)) -> str:
    if not auth_required():
        return "local-dev"

    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    if not supabase_url:
        raise HTTPException(503, "Authentication is not configured.")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})

    token = authorization[7:].strip()
    try:
        algorithm = jwt.get_unverified_header(token).get("alg")
        if algorithm == "HS256":
            signing_key = os.getenv("SUPABASE_JWT_SECRET")
            if not signing_key:
                raise HTTPException(503, "Configure the Supabase JWT secret for this signing-key type.")
        elif algorithm in {"ES256", "RS256"}:
            signing_key = _jwk_client(supabase_url).get_signing_key_from_jwt(token).key
        else:
            raise jwt.InvalidAlgorithmError("Unsupported JWT signing algorithm")
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[algorithm],
            audience="authenticated",
            issuer=f"{supabase_url}/auth/v1",
            options={"require": ["exp", "sub"]},
        )
    except (jwt.PyJWTError, OSError, ValueError) as exc:
        raise HTTPException(401, "Session is invalid or expired.", headers={"WWW-Authenticate": "Bearer"}) from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(401, "Session is invalid or expired.", headers={"WWW-Authenticate": "Bearer"})
    return subject
