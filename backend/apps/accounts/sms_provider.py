"""SMS delivery provider abstraction for SPORTLINK OTP dispatch.

Security & reliability invariants:
- Never logs OTP codes, API keys, or full mobile numbers (always masks to ``***XXXX``).
- Uses explicit network timeouts and maps transport/gateway errors to ``SmsDeliveryError``
  so callers can expire undelivered OTP rows cleanly instead of locking users out.
- Keeps credentials strictly in environment variables (never hardcoded or exposed via API).
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import re
import time
from typing import Callable, Mapping, Protocol
import urllib.error
import urllib.parse
import urllib.request

from apps.accounts.otp_tokens import OTP_TTL_SECONDS

logger = logging.getLogger("sportlink.otp.sms")

DEFAULT_SMS_TIMEOUT_SECONDS = 8.0
DEFAULT_SMS_AUTH_MODE = "bearer"
DEFAULT_SMS_MAX_RETRIES = 0
_SAFE_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
_VALID_AUTH_MODES = {"bearer", "x_api_key", "both", "custom"}
_RETRYABLE_PREACCEPT_STATUSES = {429, 503}


class SmsDeliveryError(RuntimeError):
    """Raised when an OTP SMS cannot be dispatched by the configured provider."""

    def __init__(self, message: str, *, code: str = "sms_delivery_failed", retryable: bool = True) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class SmsDeliveryResult:
    provider: str
    message_id: str | None = None
    accepted: bool = True


class SmsProvider(Protocol):
    name: str

    def send_otp(self, *, mobile: str, code: str, purpose: str) -> SmsDeliveryResult: ...


def mask_mobile(mobile: str) -> str:
    clean = str(mobile or "").strip()
    if len(clean) <= 4:
        return "***"
    return f"***{clean[-4:]}"


def build_otp_message(code: str, purpose: str) -> str:
    purpose_labels = {
        "register": "تکمیل ثبت‌نام",
        "login": "ورود به حساب کاربری",
        "reset_password": "بازیابی رمز عبور",
    }
    label = purpose_labels.get(purpose, "تأیید شماره موبایل")
    ttl_minutes = max(1, OTP_TTL_SECONDS // 60)
    return f"کد {label} شما در SPORTLINK: {code}\nاین کد محرمانه است و تا {ttl_minutes} دقیقه اعتبار دارد."


class ConsoleSmsProvider:
    """Non-network provider for local development and isolated test runs.

    Intentionally never logs the OTP code or full mobile number.
    """

    name = "console"

    def send_otp(self, *, mobile: str, code: str, purpose: str) -> SmsDeliveryResult:
        del code  # Never log or print OTP codes.
        logger.info(
            "SPORTLINK OTP queued [console mode] [%s] mobile=%s",
            purpose,
            mask_mobile(mobile),
        )
        return SmsDeliveryResult(provider=self.name, message_id=None, accepted=True)


class UnconfiguredSmsProvider:
    """Fail-safe provider used when SMS mode is requested without gateway credentials."""

    name = "unconfigured"

    def send_otp(self, *, mobile: str, code: str, purpose: str) -> SmsDeliveryResult:
        del code
        logger.error(
            "SPORTLINK SMS provider is not configured [%s] mobile=%s",
            purpose,
            mask_mobile(mobile),
        )
        raise SmsDeliveryError(
            "سرویس ارسال پیامک هنوز پیکربندی نشده است.",
            code="sms_provider_not_configured",
            retryable=False,
        )


class HttpTransport(Protocol):
    def post_json(
        self,
        *,
        url: str,
        payload: Mapping[str, object],
        headers: Mapping[str, str],
        timeout: float,
    ) -> tuple[int, str]: ...


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent forwarding auth headers on HTTP redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        del req, fp, headers, newurl
        raise urllib.error.HTTPError(
            "",
            code,
            f"SMS gateway redirect blocked (HTTP {code}): {msg}",
            None,  # type: ignore[arg-type]
            None,
        )


class UrllibHttpTransport:
    """Stdlib HTTP JSON transport with strict HTTPS check, no redirects, and bounded timeout."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_NoRedirectHandler())

    def post_json(
        self,
        *,
        url: str,
        payload: Mapping[str, object],
        headers: Mapping[str, str],
        timeout: float,
    ) -> tuple[int, str]:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise SmsDeliveryError("آدرس درگاه پیامک معتبر نیست.", code="sms_invalid_endpoint", retryable=False)

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url=url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Accept": "application/json",
                **dict(headers),
            },
        )
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                status_code = int(resp.getcode() or 200)
                raw = resp.read(8192).decode("utf-8", errors="replace")
                return status_code, raw
        except urllib.error.HTTPError as exc:
            raw = ""
            try:
                raw = exc.read(2048).decode("utf-8", errors="replace")
            except Exception:
                pass
            return int(exc.code), raw
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # Do NOT mark ambiguous network timeouts retryable so callers avoid duplicate SMS dispatch.
            is_timeout = isinstance(exc, TimeoutError) or (
                isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError)
            )
            raise SmsDeliveryError(
                "خطا در برقراری ارتباط با درگاه پیامک.",
                code="sms_gateway_timeout" if is_timeout else "sms_gateway_unreachable",
                retryable=False,
            ) from exc


def _build_auth_headers(api_key: str, auth_mode: str, auth_header_name: str) -> dict[str, str]:
    if auth_mode == "bearer":
        return {"Authorization": f"Bearer {api_key}"}
    if auth_mode == "x_api_key":
        return {"X-API-Key": api_key}
    if auth_mode == "both":
        return {
            "Authorization": f"Bearer {api_key}",
            "X-API-Key": api_key,
        }
    if auth_mode == "custom":
        clean_name = str(auth_header_name or "").strip()
        if not clean_name or not _SAFE_HEADER_NAME_RE.match(clean_name):
            raise SmsDeliveryError(
                "نام هدر احراز هویت درگاه پیامک معتبر نیست.",
                code="sms_invalid_auth_header",
                retryable=False,
            )
        return {clean_name: api_key}
    raise SmsDeliveryError(
        "روش احراز هویت درگاه پیامک معتبر نیست.",
        code="sms_invalid_auth_mode",
        retryable=False,
    )


def _extract_nested_field(obj: Mapping[str, object], dotted_path: str) -> tuple[bool, object]:
    current: object = obj
    for part in dotted_path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _parse_and_validate_response(
    raw_body: str,
    *,
    success_field: str = "",
) -> str | None:
    """Validate optional JSON response body and extract tracking message_id."""
    trimmed = str(raw_body or "").strip()
    if not trimmed:
        if success_field:
            raise SmsDeliveryError(
                "پاسخ درگاه پیامک فاقد فیلد تأیید است.",
                code="sms_gateway_invalid_response",
                retryable=False,
            )
        return None

    looks_json = trimmed.startswith("{") or trimmed.startswith("[")
    if not looks_json:
        if success_field:
            raise SmsDeliveryError(
                "پاسخ درگاه پیامک در قالب JSON معتبر نبود.",
                code="sms_gateway_invalid_response",
                retryable=False,
            )
        return None

    try:
        parsed = json.loads(trimmed)
    except (ValueError, TypeError) as exc:
        raise SmsDeliveryError(
            "پاسخ درگاه پیامک قابل پردازش نبود.",
            code="sms_gateway_invalid_response",
            retryable=False,
        ) from exc

    if not isinstance(parsed, dict):
        if success_field:
            raise SmsDeliveryError(
                "ساختار پاسخ درگاه پیامک نامعتبر است.",
                code="sms_gateway_invalid_response",
                retryable=False,
            )
        return None

    if success_field:
        found, value = _extract_nested_field(parsed, success_field)
        if not found or not bool(value):
            raise SmsDeliveryError(
                "درگاه پیامک ارسال کد را تأیید نکرد.",
                code="sms_gateway_rejected",
                retryable=False,
            )
    else:
        for flag_key in ("success", "ok"):
            if flag_key in parsed and parsed[flag_key] is False:
                raise SmsDeliveryError(
                    "درگاه پیامک ارسال کد را تأیید نکرد.",
                    code="sms_gateway_rejected",
                    retryable=False,
                )
        raw_status = parsed.get("status")
        if isinstance(raw_status, str) and raw_status.strip().lower() in {"error", "failed", "failure"}:
            raise SmsDeliveryError(
                "درگاه پیامک خطا برگرداند.",
                code="sms_gateway_rejected",
                retryable=False,
            )

    raw_id = parsed.get("message_id") or parsed.get("id") or parsed.get("tracking_id")
    if raw_id is not None:
        return str(raw_id)[:120]
    return None


class GenericHttpSmsProvider:
    """Configurable HTTP POST JSON SMS provider.

    Safety guarantees:
    - Auth header mode is explicit (`bearer`, `x_api_key`, `both`, or `custom`).
    - Retries are bounded (0..2) and occur ONLY on explicit HTTP 429/503 responses
      where the gateway explicitly declined the request before acceptance; network
      timeouts and ambiguous 5xx outcomes are never retried automatically to prevent
      duplicate SMS delivery.
    """

    name = "http"

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        sender_line: str = "",
        timeout_seconds: float = DEFAULT_SMS_TIMEOUT_SECONDS,
        auth_mode: str = DEFAULT_SMS_AUTH_MODE,
        auth_header_name: str = "",
        payload_mode: str = "generic",
        success_field: str = "",
        max_retries: int = DEFAULT_SMS_MAX_RETRIES,
        allow_insecure_http: bool = False,
        transport: HttpTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_url = str(api_url or "").strip()
        self.api_key = str(api_key or "").strip()
        self.sender_line = str(sender_line or "").strip()
        self.timeout_seconds = max(1.0, min(float(timeout_seconds or DEFAULT_SMS_TIMEOUT_SECONDS), 30.0))
        self.auth_mode = str(auth_mode or DEFAULT_SMS_AUTH_MODE).strip().lower()
        self.auth_header_name = str(auth_header_name or "").strip()
        self.payload_mode = str(payload_mode or "generic").strip().lower()
        self.success_field = str(success_field or "").strip()
        self.max_retries = max(0, min(int(max_retries or 0), 2))
        self.allow_insecure_http = bool(allow_insecure_http)
        self.transport: HttpTransport = transport or UrllibHttpTransport()
        self._sleep = sleep_fn

        parsed = urllib.parse.urlparse(self.api_url)
        if not self.api_url or not self.api_key:
            raise SmsDeliveryError(
                "پیکربندی درگاه پیامک کامل نیست.",
                code="sms_provider_not_configured",
                retryable=False,
            )
        if parsed.scheme != "https" and not (self.allow_insecure_http and parsed.scheme == "http"):
            raise SmsDeliveryError(
                "درگاه پیامک باید از پروتکل امن HTTPS استفاده کند.",
                code="sms_insecure_endpoint",
                retryable=False,
            )
        if self.auth_mode not in _VALID_AUTH_MODES:
            raise SmsDeliveryError(
                "روش احراز هویت درگاه پیامک معتبر نیست.",
                code="sms_invalid_auth_mode",
                retryable=False,
            )
        if self.payload_mode != "generic":
            raise SmsDeliveryError(
                "قالب بدنه درگاه پیامک پشتیبانی نمی‌شود.",
                code="sms_invalid_payload_mode",
                retryable=False,
            )
        # Validate header configuration eagerly so broken settings fail cleanly.
        self._auth_headers = _build_auth_headers(self.api_key, self.auth_mode, self.auth_header_name)

    def _build_payload(self, *, mobile: str, code: str, purpose: str) -> dict[str, object]:
        payload: dict[str, object] = {
            "to": mobile,
            "message": build_otp_message(code, purpose),
            "purpose": purpose,
        }
        if self.sender_line:
            payload["from"] = self.sender_line
        return payload

    def send_otp(self, *, mobile: str, code: str, purpose: str) -> SmsDeliveryResult:
        payload = self._build_payload(mobile=mobile, code=code, purpose=purpose)
        attempts = self.max_retries + 1

        for attempt in range(attempts):
            status_code, raw_body = self.transport.post_json(
                url=self.api_url,
                payload=payload,
                headers=self._auth_headers,
                timeout=self.timeout_seconds,
            )
            if 200 <= status_code < 300:
                message_id = _parse_and_validate_response(
                    raw_body,
                    success_field=self.success_field,
                )
                logger.info(
                    "SPORTLINK SMS OTP accepted [%s] mobile=%s provider=%s",
                    purpose,
                    mask_mobile(mobile),
                    self.name,
                )
                return SmsDeliveryResult(provider=self.name, message_id=message_id, accepted=True)

            is_safe_retry = status_code in _RETRYABLE_PREACCEPT_STATUSES
            if is_safe_retry and attempt + 1 < attempts:
                logger.warning(
                    "SPORTLINK SMS gateway temporary reject status=%s [%s] mobile=%s attempt=%s/%s",
                    status_code,
                    purpose,
                    mask_mobile(mobile),
                    attempt + 1,
                    attempts,
                )
                self._sleep(0.25 * (attempt + 1))
                continue

            logger.error(
                "SPORTLINK SMS gateway rejected request status=%s [%s] mobile=%s",
                status_code,
                purpose,
                mask_mobile(mobile),
            )
            raise SmsDeliveryError(
                "درگاه پیامک درخواست ارسال کد را نپذیرفت.",
                code="sms_gateway_rejected",
                retryable=status_code in _RETRYABLE_PREACCEPT_STATUSES,
            )

        raise SmsDeliveryError(
            "درگاه پیامک درخواست ارسال کد را نپذیرفت.",
            code="sms_gateway_rejected",
            retryable=False,
        )


def build_sms_provider(
    *,
    delivery_mode: str,
    provider_name: str = "",
    api_url: str = "",
    api_key: str = "",
    sender_line: str = "",
    timeout_seconds: float = DEFAULT_SMS_TIMEOUT_SECONDS,
    auth_mode: str = DEFAULT_SMS_AUTH_MODE,
    auth_header_name: str = "",
    payload_mode: str = "generic",
    success_field: str = "",
    max_retries: int = DEFAULT_SMS_MAX_RETRIES,
    debug: bool = False,
) -> SmsProvider:
    mode = str(delivery_mode or "console").strip().lower()
    if mode == "console":
        return ConsoleSmsProvider()

    chosen = str(provider_name or "http").strip().lower()
    if chosen in {"", "http", "generic_http"}:
        if not str(api_url or "").strip() or not str(api_key or "").strip():
            return UnconfiguredSmsProvider()
        return GenericHttpSmsProvider(
            api_url=api_url,
            api_key=api_key,
            sender_line=sender_line,
            timeout_seconds=timeout_seconds,
            auth_mode=auth_mode,
            auth_header_name=auth_header_name,
            payload_mode=payload_mode,
            success_field=success_field,
            max_retries=max_retries,
            allow_insecure_http=debug,
        )

    return UnconfiguredSmsProvider()


def get_configured_sms_provider() -> SmsProvider:
    from django.conf import settings

    return build_sms_provider(
        delivery_mode=getattr(settings, "OTP_DELIVERY_MODE", "console"),
        provider_name=getattr(settings, "SMS_PROVIDER", ""),
        api_url=getattr(settings, "SMS_API_URL", ""),
        api_key=getattr(settings, "SMS_API_KEY", ""),
        sender_line=getattr(settings, "SMS_SENDER_LINE", ""),
        timeout_seconds=getattr(settings, "SMS_TIMEOUT_SECONDS", DEFAULT_SMS_TIMEOUT_SECONDS),
        auth_mode=getattr(settings, "SMS_AUTH_MODE", DEFAULT_SMS_AUTH_MODE),
        auth_header_name=getattr(settings, "SMS_AUTH_HEADER_NAME", ""),
        payload_mode=getattr(settings, "SMS_PAYLOAD_MODE", "generic"),
        success_field=getattr(settings, "SMS_SUCCESS_FIELD", ""),
        max_retries=getattr(settings, "SMS_MAX_RETRIES", DEFAULT_SMS_MAX_RETRIES),
        debug=bool(getattr(settings, "DEBUG", False)),
    )
