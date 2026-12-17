from __future__ import annotations

import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from fastapi import HTTPException
from cryptography.hazmat.primitives.asymmetric import rsa

import backend.security as security
from backend.security import _extract_roles, _required_scope_identifier, validate_security_configuration


class SecurityTest(unittest.TestCase):
    def test_production_rejects_development_tokens(self) -> None:
        for app_env in ("test", "staging", "production"):
            with self.subTest(app_env=app_env), self.assertRaisesRegex(RuntimeError, "APP_ENV=development"):
                validate_security_configuration(app_env=app_env, auth_mode="dev")

    def test_development_tokens_require_explicit_development_mode(self) -> None:
        validate_security_configuration(app_env="development", auth_mode="dev")

    def test_unknown_environment_and_authentication_modes_fail_closed(self) -> None:
        for app_env, auth_mode in (("prod", "oidc"), ("", "dev"), ("development", "deev"), ("production", "")):
            with self.subTest(app_env=app_env, auth_mode=auth_mode), self.assertRaises(RuntimeError):
                validate_security_configuration(app_env=app_env, auth_mode=auth_mode)

    def test_oidc_requires_issuer_and_jwks(self) -> None:
        with self.assertRaises(RuntimeError):
            validate_security_configuration(app_env="production", auth_mode="oidc", oidc_issuer="", oidc_jwks_url="")

    def test_oidc_validates_transport_urls_and_audience(self) -> None:
        issuer = "https://identity.example.com/realms/risk-platform"
        jwks = f"{issuer}/protocol/openid-connect/certs"
        validate_security_configuration("production", "oidc", issuer, jwks)
        for invalid in ("http://identity.example.com/realm", "https://", "https://user:pass@example.com/jwks", "https://example.com/jwks#fragment", "https://example.com:bad/jwks"):
            for field in ("oidc_issuer", "oidc_jwks_url"):
                config = {"app_env": "production", "auth_mode": "oidc", "oidc_issuer": issuer, "oidc_jwks_url": jwks, field: invalid}
                with self.subTest(field=field, invalid=invalid), self.assertRaises(RuntimeError):
                    validate_security_configuration(**config)
        with self.assertRaisesRegex(RuntimeError, "audience"):
            validate_security_configuration("production", "oidc", issuer, jwks, " ")
        validate_security_configuration("development", "oidc", "http://127.0.0.1:8080/realm", "http://127.0.0.1:8080/jwks")

    def test_role_claim_accepts_string_and_keycloak_roles(self) -> None:
        roles = _extract_roles(
            {
                "roles": "auditor",
                "realm_access": {"roles": ["risk_manager"]},
                "resource_access": {"risk-platform-api": {"roles": ["approver"]}},
            }
        )
        self.assertEqual(roles, ["approver", "auditor", "risk_manager"])

    def test_tenant_claim_is_required_and_validated(self) -> None:
        self.assertEqual(
            _required_scope_identifier({"tenant_id": "tenant-cn-east-01"}, "tenant_id"),
            "tenant-cn-east-01",
        )
        with self.assertRaises(HTTPException):
            _required_scope_identifier({}, "tenant_id")
        with self.assertRaises(HTTPException):
            _required_scope_identifier({"tenant_id": "../other-tenant"}, "tenant_id")

    def test_oidc_token_signature_and_claims_are_verified(self) -> None:
        issuer = "https://identity.example.com/realms/risk-platform"
        audience = "risk-platform-api"
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode(
            {
                "sub": "manager-oidc",
                "tenant_id": "tenant-demo-hengxin",
                "azp": "platform-console",
                "roles": ["relationship_manager"],
                "iss": issuer,
                "aud": audience,
                "exp": int(time.time()) + 300,
            },
            private_key,
            algorithm="RS256",
        )

        class FakeJwkClient:
            def get_signing_key_from_jwt(self, value: str):
                self.seen_token = value
                return SimpleNamespace(key=private_key.public_key())

        with patch.object(security, "OIDC_ISSUER", issuer), patch.object(security, "OIDC_AUDIENCE", audience), patch.object(security, "OIDC_JWKS_URL", f"{issuer}/protocol/openid-connect/certs"), patch.object(security, "_get_jwk_client", return_value=FakeJwkClient()):
            claims = security._decode_oidc_token(token)

        self.assertEqual(claims["sub"], "manager-oidc")
        self.assertEqual(claims["tenant_id"], "tenant-demo-hengxin")

    def test_oidc_token_rejects_invalid_signature_and_claims(self) -> None:
        configured_issuer = "https://identity.example.com/realms/risk-platform"
        audience = "risk-platform-api"
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        valid_claims = {
            "sub": "manager-oidc",
            "tenant_id": "tenant-demo-hengxin",
            "azp": "platform-console",
            "iss": configured_issuer,
            "aud": audience,
            "exp": int(time.time()) + 300,
        }

        class FakeJwkClient:
            def get_signing_key_from_jwt(self, value: str):
                return SimpleNamespace(key=private_key.public_key())

        invalid_cases = {
            "issuer": ({**valid_claims, "iss": "https://attacker.example.com/realm"}, private_key),
            "audience": ({**valid_claims, "aud": "another-api"}, private_key),
            "expired": ({**valid_claims, "exp": int(time.time()) - 300}, private_key),
            "signature": (valid_claims, other_key),
        }
        with patch.object(security, "OIDC_ISSUER", configured_issuer), patch.object(security, "OIDC_AUDIENCE", audience), patch.object(security, "OIDC_JWKS_URL", f"{configured_issuer}/protocol/openid-connect/certs"), patch.object(security, "_get_jwk_client", return_value=FakeJwkClient()):
            for label, (claims, signing_key) in invalid_cases.items():
                token = jwt.encode(claims, signing_key, algorithm="RS256")
                with self.subTest(case=label), self.assertRaisesRegex(HTTPException, "访问令牌校验失败"):
                    security._decode_oidc_token(token)


if __name__ == "__main__":
    unittest.main()
