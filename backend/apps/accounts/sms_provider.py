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
from typing import Mapping, Protocol
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger("sportlink.otp.sms")

DEFAULT_SMS_TIMEOUT_SECONDS = 8.0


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
    return f"کد {label} شما در SPORTLINK: {code}\nاین کد محرمانه است و تا ۵ دقیقه اعتبار دارد."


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


class UrllibHttpTransport:
    """Stdlib HTTP JSON transport with strict HTTPS check and bounded timeout."""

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
            with urllib.request.urlopen(req, timeout=timeout) as resp:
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
            raise SmsDeliveryError(
                "خطا در برقراری ارتباط با درگاه پیامک.",
                code="sms_gateway_unreachable",
                retryable=True,
            ) from exc


class GenericHttpSmsProvider:
    """Configurable HTTP POST JSON SMS provider (compatible with standard Iranian/REST SMS APIs)."""

    name = "http"

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        sender_line: str = "",
        timeout_seconds: float = DEFAULT_SMS_TIMEOUT_SECONDS,
        allow_insecure_http: bool = False,
        transport: HttpTransport | None = None,
    ) -> None:
        self.api_url = str(api_url or "").strip()
        self.api_key = str(api_key or "").strip()
        self.sender_line = str(sender_line or "").strip()
        self.timeout_seconds = max(1.0, min(float(timeout_seconds or DEFAULT_SMS_TIMEOUT_SECONDS), 30.0))
        self.allow_insecure_http = bool(allow_insecure_http)
        self.transport: HttpTransport = transport or UrllibHttpTransport()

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

    def send_otp(self, *, mobile: str, code: str, purpose: str) -> SmsDeliveryResult:
        payload: dict[str, object] = {
            "to": mobile,
            "message": build_otp_message(code, purpose),
            "purpose": purpose,
        }
        if self.sender_line:
            payload["from"] = self.sender_line

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-API-Key": self.api_key,
        }

        status_code, raw_body = self.transport.post_json(
            url=self.api_url,
            payload=payload,
            headers=headers,
            timeout=self.timeout_seconds,
        )
        if status_code < 200 or status_code >= 300:
            logger.error(
                "SPORTLINK SMS gateway rejected request status=%s [%s] mobile=%s",
                status_code,
                purpose,
                mask_mobile(mobile),
            )
            raise SmsDeliveryError(
                "درگاه پیامک درخواست ارسال کد را نپذیرفت.",
                code="sms_gateway_rejected",
                retryable=status_code >= 500 or status_code == 429,
            )

        message_id: str | None = None
        if raw_body:
            try:
                parsed = json.loads(raw_body)
                if isinstance(parsed, dict):
                    raw_id = parsed.get("message_id") or parsed.get("id") or parsed.get("tracking_id")
                    if raw_id is not None:
                        message_id = str(raw_id)[:120]
            except (ValueError, TypeError):
                pass

        logger.info(
            "SPORTLINK SMS OTP accepted [%s] mobile=%s provider=%s",
            purpose,
            mask_mobile(mobile),
            self.name,
        )
        return SmsDeliveryResult(provider=self.name, message_id=message_id, accepted=True)


def build_sms_provider(
    *,
    delivery_mode: str,
    provider_name: str = "",
    api_url: str = "",
    api_key: str = "",
    sender_line: str = "",
    timeout_seconds: float = DEFAULT_SMS_TIMEOUT_SECONDS,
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
        debug=bool(getattr(settings, "DEBUG", False)),
    )
