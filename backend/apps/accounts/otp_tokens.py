"""Pure-Python OTP generation, scrypt code hashing, and HMAC proof token signing.

Kept free of Django ORM imports so pure logic can run under stdlib `unittest` as well
as inside `apps.accounts.otp_service`.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone as dt_timezone
import hashlib
import hmac
import json
import secrets
import uuid

from apps.accounts.scrypt_utils import hash_node_scrypt, verify_node_scrypt

OTP_CODE_LENGTH = 6
OTP_TTL_SECONDS = 180
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_DEFAULT_MAX_ATTEMPTS = 5
OTP_PROOF_TTL_SECONDS = 600


class OtpError(Exception):
    """Domain error for OTP issuance, verification, or proof token consumption."""

    def __init__(self, message: str, *, status_code: int = 400, code: str = "otp_error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def generate_otp_code() -> str:
    """Return a cryptographically random 6-digit numeric OTP code."""
    return f"{secrets.randbelow(900000) + 100000:06d}"


def build_otp_secret_input(*, mobile: str, purpose: str, code: str) -> str:
    return f"otp:{purpose}:{mobile}:{code}"


def hash_otp_code(*, mobile: str, purpose: str, code: str) -> str:
    return hash_node_scrypt(build_otp_secret_input(mobile=mobile, purpose=purpose, code=code))


def verify_otp_hash(*, mobile: str, purpose: str, code: str, encoded_hash: str) -> bool:
    return verify_node_scrypt(
        build_otp_secret_input(mobile=mobile, purpose=purpose, code=code),
        encoded_hash,
    )


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def _sign_payload(payload_b64: str, secret_key: str) -> str:
    mac = hmac.new(
        secret_key.encode("utf-8"),
        f"sportlink-otp-proof:{payload_b64}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return _b64url_encode(mac)


def create_otp_proof_token(
    *,
    otp_id: str,
    mobile: str,
    purpose: str,
    secret_key: str,
    now: datetime | None = None,
    ttl_seconds: int = OTP_PROOF_TTL_SECONDS,
) -> str:
    if not secret_key:
        raise ValueError("secret_key is required for OTP proof token signing")
    anchor = now or datetime.now(dt_timezone.utc)
    exp = int((anchor + timedelta(seconds=ttl_seconds)).timestamp())
    payload = {
        "oid": str(otp_id),
        "mob": mobile,
        "pur": purpose,
        "exp": exp,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig_b64 = _sign_payload(payload_b64, secret_key)
    return f"{payload_b64}.{sig_b64}"


def verify_otp_proof_token(
    token: str,
    *,
    expected_mobile: str,
    expected_purpose: str,
    secret_key: str,
    now: datetime | None = None,
) -> str:
    """Validate signature, expiration, mobile, and purpose; return `otp_id`."""
    if not secret_key:
        raise ValueError("secret_key is required for OTP proof token verification")
    if not isinstance(token, str) or "." not in token:
        raise OtpError("توکن تأیید پیامکی نامعتبر است.", status_code=400, code="invalid_otp_token")

    parts = token.split(".")
    if len(parts) != 2:
        raise OtpError("توکن تأیید پیامکی نامعتبر است.", status_code=400, code="invalid_otp_token")

    payload_b64, provided_sig = parts
    expected_sig = _sign_payload(payload_b64, secret_key)
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise OtpError("توکن تأیید پیامکی معتبر نیست.", status_code=400, code="invalid_otp_token")

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise OtpError("توکن تأیید پیامکی نامعتبر است.", status_code=400, code="invalid_otp_token") from exc

    if not isinstance(payload, dict):
        raise OtpError("توکن تأیید پیامکی نامعتبر است.", status_code=400, code="invalid_otp_token")

    anchor_ts = int((now or datetime.now(dt_timezone.utc)).timestamp())
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < anchor_ts:
        raise OtpError(
            "مهلت استفاده از کد تأیید به پایان رسیده است. لطفاً دوباره کد دریافت کنید.",
            status_code=400,
            code="otp_token_expired",
        )

    if payload.get("mob") != expected_mobile or payload.get("pur") != expected_purpose:
        raise OtpError(
            "توکن تأیید با شماره موبایل یا عملیات درخواستی مطابقت ندارد.",
            status_code=400,
            code="otp_token_mismatch",
        )

    otp_id = str(payload.get("oid") or "")
    try:
        uuid.UUID(otp_id)
    except ValueError as exc:
        raise OtpError("توکن تأیید پیامکی نامعتبر است.", status_code=400, code="invalid_otp_token") from exc

    return otp_id
