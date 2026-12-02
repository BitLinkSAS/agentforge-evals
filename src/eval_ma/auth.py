"""Credenciales de evals (contracts/04-acceso-y-credenciales.md).

Tres clases de principal, y la organización sale siempre de la credencial:

- service: token de servicio `afe1.<propósito>.<org>.<mac>` derivado con HKDF
  de EVALS_TOKEN_SEED (mismo patrón que la telemetría de Sentinel). Ingiere y
  lee su organización. Las llaves estáticas EVAL_KEYS quedan para la demo.
- customer: JWT RS256 de Django con `org`. Sólo lee; `evals:evidence` abre el
  original (prompts, mensajes) y sin él se ven agregados.
- platform: JWT con `platform: true`. Lee todas las organizaciones y nunca
  escribe en los datos de un cliente.

El propósito va dentro del material derivado: un token `run` (evals → API) no
sirve para ingerir aunque comparta semilla.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import re

import jwt

PREFIX = "afe1"
SALT = b"agentforge-evals"
PURPOSES = ("ingest", "run")
AUDIENCE = "agentforge-evals"
MAX_LIFETIME_S = 900
LEEWAY_S = 30
_ORG = re.compile(r"^[A-Za-z0-9-]{1,64}$")
SERVICE_SCOPES = frozenset({"evals:read", "evals:evidence", "evals:ingest"})


def _hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """HKDF (RFC 5869) con HMAC-SHA256, igual que users/telemetria_sentinel.py."""
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    okm, block, counter = b"", b"", 1
    while len(okm) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        okm += block
        counter += 1
    return okm[:length]


def service_token(seed: str, purpose: str, org: str) -> str:
    if purpose not in PURPOSES or not _ORG.match(org):
        raise ValueError("Propósito u organización inválidos")
    mac = _hkdf_sha256(seed.encode("utf-8"), SALT, f"{purpose}:{org}".encode("utf-8"))
    return f"{PREFIX}.{purpose}.{org}.{base64.urlsafe_b64encode(mac).rstrip(b'=').decode('ascii')}"


def service_org(seed: str, token: str, purpose: str) -> str | None:
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != PREFIX or parts[1] != purpose or not _ORG.match(parts[2]):
        return None
    expected = service_token(seed, purpose, parts[2])
    return parts[2] if hmac.compare_digest(expected.encode(), token.encode()) else None


@dataclass(frozen=True)
class Principal:
    kind: str  # service | customer | platform
    org: str | None
    scopes: frozenset
    subject: str = ""

    def can(self, scope: str) -> bool:
        return scope in self.scopes


class Authenticator:
    def __init__(self, keys: dict | None = None, token_seed: str | None = None,
                 jwt_issuer: str | None = None, jwks: dict | None = None, jwks_url: str | None = None):
        self.keys = keys or {}
        self.seed = token_seed or None
        self.issuer = jwt_issuer
        self._jwks = jwt.PyJWKSet.from_dict(jwks) if jwks else None
        self._client = jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=300) if jwks_url and not jwks else None
        if self.seed is not None and len(self.seed) < 32:
            raise ValueError("EVALS_TOKEN_SEED debe tener al menos 32 caracteres")
        if (self._jwks or self._client) and not self.issuer:
            raise ValueError("Configure EVALS_JWT_ISSUER junto con las llaves públicas")
        if not (self.keys or self.seed or self._jwks or self._client):
            raise ValueError("Configure al menos un tipo de credencial")

    def _signing_key(self, token: str):
        if self._client:
            return self._client.get_signing_key_from_jwt(token).key
        kid = jwt.get_unverified_header(token).get("kid")
        for key in self._jwks.keys:
            if key.key_id == kid:
                return key.key
        raise jwt.InvalidTokenError("kid desconocido")

    def _from_jwt(self, token: str) -> Principal | None:
        from .bundles import _validator  # el esquema publicado es la fuente de las reglas de claims
        try:
            claims = jwt.decode(token, self._signing_key(token), algorithms=["RS256"], audience=AUDIENCE,
                                issuer=self.issuer, leeway=LEEWAY_S,
                                options={"require": ["exp", "iat", "iss", "aud", "sub", "jti"]})
        except (jwt.InvalidTokenError, jwt.PyJWKClientError):
            return None
        if claims["exp"] - claims["iat"] > MAX_LIFETIME_S or not _validator("token-claims").is_valid(claims):
            return None
        scopes = frozenset(claims["scope"])
        if claims.get("platform") is True:
            return Principal("platform", None, scopes, claims["sub"])
        return Principal("customer", claims["org"], scopes, claims["sub"])

    def authenticate(self, token: str) -> Principal | None:
        if not token:
            return None
        for org, key in self.keys.items():
            if hmac.compare_digest(key.encode(), token.encode()):
                return Principal("service", org, SERVICE_SCOPES)
        if token.startswith(PREFIX + "."):
            org = service_org(self.seed, token, "ingest") if self.seed else None
            return Principal("service", org, SERVICE_SCOPES) if org else None
        if self._jwks or self._client:
            return self._from_jwt(token)
        return None
