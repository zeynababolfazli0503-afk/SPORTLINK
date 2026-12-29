"""Privacy-safe fixed-window rate limiting for authentication & OTP endpoints.

Designed with a pure Python core (`check_rate_limit`, `reset_rate_limit`) so it
can be unit-tested without Django while integrating cleanly with Django's cache
framework (`django.core.cache.cache`) at runtime.

Security notes:
- Identifiers (mobile, email, user ID) and client IPs are hashed with SHA-256
  before constructing cache keys so raw PII never appears in cache keys or logs.
- For multi-worker production deployments, configure a shared Django cache
  backend (e.g. Redis) so limits apply consistently across workers.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
import math
import threading
import time
from typing import Protocol

logger = logging.getLogger("sportlink.rate_limit")

FAIL_CLOSED_RETRY_AFTER_SECONDS = 30


class CacheLike(Protocol):
    def get(self, key: str, default: object = None) -> object: ...
    def set(self, key: str, value: object, timeout: int | None = None) -> object: ...
    def delete(self, key: str) -> object: ...


@dataclass(frozen=True)
class RateLimitRule:
    scope: str
    limit: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after_seconds: int
    unavailable: bool = False


AUTH_RATE_LIMITS: dict[str, tuple[RateLimitRule, RateLimitRule]] = {
    "login": (
        RateLimitRule(scope="login_ip", limit=15, window_seconds=900),
        RateLimitRule(scope="login_id", limit=6, window_seconds=900),
    ),
    "register": (
        RateLimitRule(scope="reg_ip", limit=10, window_seconds=900),
        RateLimitRule(scope="reg_mobile", limit=5, window_seconds=900),
    ),
    "otp_request": (
        RateLimitRule(scope="otp_req_ip", limit=8, window_seconds=900),
        RateLimitRule(scope="otp_req_mobile", limit=4, window_seconds=900),
    ),
    "otp_verify": (
        RateLimitRule(scope="otp_ver_ip", limit=15, window_seconds=900),
        RateLimitRule(scope="otp_ver_mobile", limit=8, window_seconds=900),
    ),
    "otp_login": (
        RateLimitRule(scope="otp_login_ip", limit=15, window_seconds=900),
        RateLimitRule(scope="otp_login_mobile", limit=8, window_seconds=900),
    ),
    "password_change": (
        RateLimitRule(scope="pwd_chg_ip", limit=12, window_seconds=900),
        RateLimitRule(scope="pwd_chg_user", limit=6, window_seconds=900),
    ),
    "password_reset": (
        RateLimitRule(scope="pwd_rst_ip", limit=10, window_seconds=900),
        RateLimitRule(scope="pwd_rst_mobile", limit=5, window_seconds=900),
    ),
    "profile_update": (
        RateLimitRule(scope="prof_upd_ip", limit=30, window_seconds=900),
        RateLimitRule(scope="prof_upd_user", limit=20, window_seconds=900),
    ),
    "report_create": (
        RateLimitRule(scope="report_ip", limit=15, window_seconds=900),
        RateLimitRule(scope="report_user", limit=10, window_seconds=900),
    ),
    "management_request_create": (
        RateLimitRule(scope="mgmt_req_ip", limit=10, window_seconds=900),
        RateLimitRule(scope="mgmt_req_user", limit=5, window_seconds=900),
    ),
    "club_registration_create": (
        RateLimitRule(scope="club_reg_ip", limit=8, window_seconds=900),
        RateLimitRule(scope="club_reg_user", limit=4, window_seconds=3600),
    ),
    "contact_create": (
        RateLimitRule(scope="contact_ip", limit=10, window_seconds=900),
        RateLimitRule(scope="contact_email", limit=5, window_seconds=900),
    ),
    "manager_club_update": (
        RateLimitRule(scope="mgr_upd_ip", limit=40, window_seconds=900),
        RateLimitRule(scope="mgr_upd_user", limit=30, window_seconds=900),
    ),
    "manager_change_request_create": (
        RateLimitRule(scope="mgr_creq_ip", limit=15, window_seconds=900),
        RateLimitRule(scope="mgr_creq_user", limit=10, window_seconds=900),
    ),
    "admin_sensitive_action": (
        RateLimitRule(scope="adm_sens_ip", limit=60, window_seconds=900),
        RateLimitRule(scope="adm_sens_user", limit=40, window_seconds=900),
    ),
    "admin_announcement_create": (
        RateLimitRule(scope="adm_ann_ip", limit=15, window_seconds=900),
        RateLimitRule(scope="adm_ann_user", limit=10, window_seconds=900),
    ),
    "avatar_upload": (
        RateLimitRule(scope="avatar_up_ip", limit=20, window_seconds=900),
        RateLimitRule(scope="avatar_up_user", limit=10, window_seconds=900),
    ),
    "club_image_upload": (
        RateLimitRule(scope="club_img_ip", limit=30, window_seconds=900),
        RateLimitRule(scope="club_img_user", limit=20, window_seconds=900),
    ),
    "file_upload": (
        RateLimitRule(scope="file_up_ip", limit=25, window_seconds=900),
        RateLimitRule(scope="file_up_user", limit=15, window_seconds=900),
    ),
}

_PROCESS_LOCK = threading.Lock()


def build_hashed_rate_key(scope: str, subject: str) -> str:
    normalized = str(subject or "unknown").strip().lower() or "unknown"
    digest = hashlib.sha256(f"{scope}:{normalized}".encode("utf-8")).hexdigest()[:32]
    return f"sportlink:rl:{scope}:{digest}"


def _parse_bucket(raw: object, now: float, window_seconds: int) -> tuple[int, float]:
    if isinstance(raw, dict):
        count = int(raw.get("count", 0) or 0)
        reset_at = float(raw.get("reset_at", 0.0) or 0.0)
        if reset_at > now and count >= 0:
            return count, reset_at
    return 0, now + window_seconds


def _check_rate_limit_atomic(
    *,
    cache_backend: CacheLike,
    rule: RateLimitRule,
    key: str,
    current: float,
) -> RateLimitDecision:
    """Multi-worker safe fixed-window counter using cache `add` + `incr`."""
    bucket = int(current // rule.window_seconds)
    bucket_end = (bucket + 1) * rule.window_seconds
    ttl = max(1, int(math.ceil(bucket_end - current)))
    counter_key = f"{key}:{bucket}"

    add_fn = getattr(cache_backend, "add")
    incr_fn = getattr(cache_backend, "incr")

    if add_fn(counter_key, 1, timeout=ttl):
        return RateLimitDecision(
            allowed=True,
            remaining=max(0, rule.limit - 1),
            retry_after_seconds=0,
        )

    try:
        count = int(incr_fn(counter_key))
    except ValueError:
        # Key expired between add() and incr(); re-create cleanly.
        if add_fn(counter_key, 1, timeout=ttl):
            return RateLimitDecision(
                allowed=True,
                remaining=max(0, rule.limit - 1),
                retry_after_seconds=0,
            )
        count = int(cache_backend.get(counter_key) or 1)

    if count > rule.limit:
        return RateLimitDecision(
            allowed=False,
            remaining=0,
            retry_after_seconds=ttl,
        )
    return RateLimitDecision(
        allowed=True,
        remaining=max(0, rule.limit - count),
        retry_after_seconds=0,
    )


def check_rate_limit(
    *,
    cache_backend: CacheLike,
    rule: RateLimitRule,
    subject: str,
    now: float | None = None,
    fail_closed: bool = True,
) -> RateLimitDecision:
    """Increment and evaluate a fixed-window counter safely across single or multi-worker caches."""
    current = time.time() if now is None else float(now)
    key = build_hashed_rate_key(rule.scope, subject)

    try:
        supports_atomic = callable(getattr(cache_backend, "add", None)) and callable(
            getattr(cache_backend, "incr", None)
        )
        if supports_atomic:
            return _check_rate_limit_atomic(
                cache_backend=cache_backend,
                rule=rule,
                key=key,
                current=current,
            )

        with _PROCESS_LOCK:
            count, reset_at = _parse_bucket(cache_backend.get(key), current, rule.window_seconds)
            if count >= rule.limit:
                retry_after = max(1, int(math.ceil(reset_at - current)))
                return RateLimitDecision(
                    allowed=False,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            next_count = count + 1
            ttl = max(1, int(math.ceil(reset_at - current)))
            cache_backend.set(key, {"count": next_count, "reset_at": reset_at}, timeout=ttl)
            return RateLimitDecision(
                allowed=True,
                remaining=max(0, rule.limit - next_count),
                retry_after_seconds=0,
            )
    except Exception:
        logger.exception("Rate limit cache backend error for scope=%s", rule.scope)
        if fail_closed:
            return RateLimitDecision(
                allowed=False,
                remaining=0,
                retry_after_seconds=FAIL_CLOSED_RETRY_AFTER_SECONDS,
                unavailable=True,
            )
        raise


def reset_rate_limit(
    *,
    cache_backend: CacheLike,
    rule: RateLimitRule,
    subject: str,
    now: float | None = None,
) -> None:
    """Clear a specific counter (e.g. identifier bucket after successful password login)."""
    key = build_hashed_rate_key(rule.scope, subject)
    current = time.time() if now is None else float(now)
    bucket = int(current // rule.window_seconds)
    with _PROCESS_LOCK:
        try:
            cache_backend.delete(key)
            cache_backend.delete(f"{key}:{bucket}")
        except Exception:
            logger.exception("Failed to clear rate limit key for scope=%s", rule.scope)


def enforce_auth_rate_limit(
    *,
    action: str,
    ip_address: str | None,
    subject: str | None,
    cache_backend: CacheLike | None = None,
    now: float | None = None,
) -> RateLimitDecision:
    """Evaluate both IP and subject rate limits for an auth action."""
    if action not in AUTH_RATE_LIMITS:
        raise ValueError(f"Unknown auth rate limit action: {action!r}")

    if cache_backend is None:
        from django.core.cache import cache as django_cache

        cache_backend = django_cache

    ip_rule, subject_rule = AUTH_RATE_LIMITS[action]
    ip_decision = check_rate_limit(
        cache_backend=cache_backend,
        rule=ip_rule,
        subject=ip_address or "unknown",
        now=now,
    )
    if not ip_decision.allowed:
        return ip_decision

    if subject:
        subject_decision = check_rate_limit(
            cache_backend=cache_backend,
            rule=subject_rule,
            subject=subject,
            now=now,
        )
        if not subject_decision.allowed:
            return subject_decision
        return subject_decision

    return ip_decision


def clear_auth_subject_limit(
    *,
    action: str,
    subject: str | None,
    cache_backend: CacheLike | None = None,
) -> None:
    """Reset the subject bucket for `action` after a legitimate authentication."""
    if not subject or action not in AUTH_RATE_LIMITS:
        return
    if cache_backend is None:
        from django.core.cache import cache as django_cache

        cache_backend = django_cache

    _, subject_rule = AUTH_RATE_LIMITS[action]
    reset_rate_limit(cache_backend=cache_backend, rule=subject_rule, subject=subject)
