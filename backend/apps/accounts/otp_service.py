"""OTP issuance, verification, and proof token consumption backed by `otp_verifications`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import OtpPurpose, User
from apps.accounts.otp_tokens import (
    OTP_DEFAULT_MAX_ATTEMPTS,
    OTP_PROOF_TTL_SECONDS,
    OTP_RESEND_COOLDOWN_SECONDS,
    OTP_TTL_SECONDS,
    OtpError,
    create_otp_proof_token,
    generate_otp_code,
    hash_otp_code,
    verify_otp_hash,
    verify_otp_proof_token,
)
from apps.accounts.sms_provider import SmsDeliveryError, get_configured_sms_provider
from apps.core.validators import validate_iranian_mobile, validate_otp_code

logger = logging.getLogger("sportlink.otp")


@dataclass(frozen=True)
class OtpRequestOutcome:
    mobile: str
    purpose: str
    expires_in_seconds: int
    resend_after_seconds: int
    dispatched: bool


@dataclass(frozen=True)
class OtpVerifyOutcome:
    otp_id: str
    mobile: str
    purpose: str
    verification_token: str
    expires_in_seconds: int


def deliver_otp_code(*, mobile: str, purpose: str, code: str) -> None:
    """Dispatch an OTP via the configured SMS provider without logging sensitive data."""
    provider = get_configured_sms_provider()
    provider.send_otp(mobile=mobile, code=code, purpose=purpose)


def _rollback_undelivered_otp(otp_id: object) -> None:
    if not otp_id:
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM otp_verifications
                WHERE id = %s AND verified_at IS NULL
                """,
                [otp_id],
            )
    except Exception:
        logger.exception("Failed to remove undelivered OTP row after SMS failure")


def request_otp(*, raw_mobile: str, purpose: str) -> OtpRequestOutcome:
    if purpose not in set(OtpPurpose.values):
        raise OtpError("نوع درخواست کد تأیید نامعتبر است.", status_code=400, code="invalid_purpose")

    mob_check = validate_iranian_mobile(raw_mobile)
    if not mob_check.valid:
        raise OtpError(mob_check.message, status_code=400, code="invalid_mobile")
    mobile = mob_check.normalized

    now = timezone.now()
    inserted_otp_id: object = None
    with transaction.atomic():
        active_user = (
            User.objects.filter(mobile=mobile, deleted_at__isnull=True, is_active=True)
            .only("id")
            .first()
        )

        # Anti-enumeration: for `reset_password` and `login`, return uniform success
        # even if no active user exists, without creating an active OTP record.
        if purpose in {OtpPurpose.RESET_PASSWORD, OtpPurpose.LOGIN} and active_user is None:
            return OtpRequestOutcome(
                mobile=mobile,
                purpose=purpose,
                expires_in_seconds=OTP_TTL_SECONDS,
                resend_after_seconds=OTP_RESEND_COOLDOWN_SECONDS,
                dispatched=False,
            )

        with connection.cursor() as cursor:
            # Serialize concurrent OTP requests for the same mobile+purpose;
            # `SELECT ... FOR UPDATE` locks zero rows when no recent OTP exists.
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                [f"sportlink:otp_req:{mobile}:{purpose}"],
            )
            cursor.execute(
                """
                SELECT created_at
                FROM otp_verifications
                WHERE mobile = %s
                  AND purpose = %s::otp_purpose
                  AND verified_at IS NULL
                  AND created_at > %s
                ORDER BY created_at DESC
                LIMIT 1
                FOR UPDATE
                """,
                [mobile, purpose, now - timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS)],
            )
            recent = cursor.fetchone()
            if recent:
                elapsed = int((now - recent[0]).total_seconds())
                wait_seconds = max(1, OTP_RESEND_COOLDOWN_SECONDS - elapsed)
                raise OtpError(
                    f"لطفاً {wait_seconds} ثانیه دیگر برای ارسال مجدد کد تأیید صبر کنید.",
                    status_code=429,
                    code="otp_rate_limited",
                )

            cursor.execute(
                """
                UPDATE otp_verifications
                SET expires_at = %s
                WHERE mobile = %s
                  AND purpose = %s::otp_purpose
                  AND verified_at IS NULL
                  AND expires_at > %s
                """,
                [now, mobile, purpose, now],
            )

            code = generate_otp_code()
            code_hash = hash_otp_code(mobile=mobile, purpose=purpose, code=code)
            expires_at = now + timedelta(seconds=OTP_TTL_SECONDS)
            user_id = str(active_user.id) if active_user is not None else None

            cursor.execute(
                """
                INSERT INTO otp_verifications (
                    user_id,
                    mobile,
                    purpose,
                    code_hash,
                    attempt_count,
                    max_attempts,
                    expires_at,
                    created_at
                )
                VALUES (%s, %s, %s::otp_purpose, %s, 0, %s, %s, %s)
                RETURNING id
                """,
                [
                    user_id,
                    mobile,
                    purpose,
                    code_hash,
                    OTP_DEFAULT_MAX_ATTEMPTS,
                    expires_at,
                    now,
                ],
            )
            row = cursor.fetchone()
            inserted_otp_id = row[0] if row else None

    try:
        deliver_otp_code(mobile=mobile, purpose=purpose, code=code)
    except SmsDeliveryError as exc:
        _rollback_undelivered_otp(inserted_otp_id)
        raise OtpError(
            "ارسال پیامک کد تأیید در حال حاضر ممکن نیست. لطفاً کمی بعد دوباره تلاش کنید.",
            status_code=503,
            code=exc.code or "sms_delivery_failed",
        ) from exc

    return OtpRequestOutcome(
        mobile=mobile,
        purpose=purpose,
        expires_in_seconds=OTP_TTL_SECONDS,
        resend_after_seconds=OTP_RESEND_COOLDOWN_SECONDS,
        dispatched=True,
    )


def verify_otp_and_issue_token(*, raw_mobile: str, purpose: str, raw_code: str) -> OtpVerifyOutcome:
    if purpose not in set(OtpPurpose.values):
        raise OtpError("نوع درخواست کد تأیید نامعتبر است.", status_code=400, code="invalid_purpose")

    mob_check = validate_iranian_mobile(raw_mobile)
    if not mob_check.valid:
        raise OtpError(mob_check.message, status_code=400, code="invalid_mobile")
    mobile = mob_check.normalized

    code_check = validate_otp_code(raw_code)
    if not code_check.valid:
        raise OtpError(code_check.message, status_code=400, code="invalid_otp_code")
    code = code_check.normalized

    now = timezone.now()
    deferred_error: OtpError | None = None
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, code_hash, attempt_count, max_attempts, expires_at
                FROM otp_verifications
                WHERE mobile = %s
                  AND purpose = %s::otp_purpose
                  AND verified_at IS NULL
                ORDER BY created_at DESC
                LIMIT 1
                FOR UPDATE
                """,
                [mobile, purpose],
            )
            row = cursor.fetchone()

            if not row:
                raise OtpError(
                    "کد تأیید معتبر یافت نشد یا منقضی شده است.",
                    status_code=400,
                    code="otp_invalid_or_expired",
                )

            otp_id, code_hash, attempt_count, max_attempts, expires_at = row

            if expires_at <= now:
                raise OtpError(
                    "مهلت اعتبار کد تأیید به پایان رسیده است.",
                    status_code=400,
                    code="otp_expired",
                )

            if attempt_count >= max_attempts:
                raise OtpError(
                    "تعداد تلاش‌های نامعتبر به حداکثر رسیده است. لطفاً کد جدید دریافت کنید.",
                    status_code=429,
                    code="otp_attempts_exceeded",
                )

            if not verify_otp_hash(
                mobile=mobile, purpose=purpose, code=code, encoded_hash=code_hash
            ):
                cursor.execute(
                    """
                    UPDATE otp_verifications
                    SET attempt_count = attempt_count + 1
                    WHERE id = %s AND attempt_count < max_attempts
                    """,
                    [otp_id],
                )
                # Commit the failed-attempt increment by raising outside transaction.atomic().
                deferred_error = OtpError(
                    "کد تأیید واردشده نادرست است.",
                    status_code=400,
                    code="otp_mismatch",
                )
            else:
                proof_expires_at = now + timedelta(seconds=OTP_PROOF_TTL_SECONDS)
                cursor.execute(
                    """
                    UPDATE otp_verifications
                    SET attempt_count = attempt_count + 1,
                        verified_at = %s,
                        expires_at = %s
                    WHERE id = %s
                    """,
                    [now, proof_expires_at, otp_id],
                )

    if deferred_error is not None:
        raise deferred_error

    proof_token = create_otp_proof_token(
        otp_id=str(otp_id),
        mobile=mobile,
        purpose=purpose,
        secret_key=settings.SECRET_KEY,
        now=now,
        ttl_seconds=OTP_PROOF_TTL_SECONDS,
    )
    return OtpVerifyOutcome(
        otp_id=str(otp_id),
        mobile=mobile,
        purpose=purpose,
        verification_token=proof_token,
        expires_in_seconds=OTP_PROOF_TTL_SECONDS,
    )


def consume_verified_otp_token(
    *,
    verification_token: str,
    mobile: str,
    purpose: str,
) -> str:
    """Validate and atomically consume a verified OTP proof token inside an active transaction."""
    otp_id = verify_otp_proof_token(
        verification_token,
        expected_mobile=mobile,
        expected_purpose=purpose,
        secret_key=settings.SECRET_KEY,
    )
    now = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, verified_at, expires_at
            FROM otp_verifications
            WHERE id = %s
              AND mobile = %s
              AND purpose = %s::otp_purpose
            FOR UPDATE
            """,
            [otp_id, mobile, purpose],
        )
        row = cursor.fetchone()
        if not row:
            raise OtpError(
                "کد تأیید معتبر یافت نشد.",
                status_code=400,
                code="otp_not_found",
            )
        _, verified_at, expires_at = row
        if verified_at is None or expires_at <= now:
            raise OtpError(
                "کد تأیید قبلاً استفاده شده یا منقضی شده است.",
                status_code=400,
                code="otp_already_used_or_expired",
            )

        cursor.execute(
            """
            UPDATE otp_verifications
            SET expires_at = %s
            WHERE id = %s
            """,
            [now, otp_id],
        )
    return otp_id
