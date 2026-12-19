"""Pure input validators maintaining 1:1 parity with `js/validation.js`."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

COMMON_PASSWORDS: frozenset[str] = frozenset(
    {
        "12345678",
        "123456789",
        "1234567890",
        "password",
        "password1",
        "qwerty123",
        "11111111",
        "00000000",
        "87654321",
        "abcdefgh",
        "sportlink",
        "mashhad123",
        "admin1234",
        "user1234",
    }
)

_PERSIAN_ARABIC_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MOBILE_RE = re.compile(r"^09\d{9}$")
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
_OTP_RE = re.compile(r"^\d{6}$")
_LETTER_RE = re.compile(r"[a-zA-Z\u0600-\u06FF]")
_DIGIT_RE = re.compile(r"\d")


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    message: str
    normalized: str = ""
    identifier_type: str | None = None
    score: int | None = None
    level: str | None = None


def normalize_digits(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.translate(_PERSIAN_ARABIC_DIGIT_MAP)


def validate_iranian_mobile(raw: object) -> ValidationResult:
    text = raw if isinstance(raw, str) else ""
    value = re.sub(r"[\s-]+", "", normalize_digits(text).strip())
    if not value:
        return ValidationResult(valid=False, message="شماره موبایل الزامی است.", normalized="")
    if not _MOBILE_RE.match(value):
        return ValidationResult(
            valid=False,
            message="شماره موبایل باید ۱۱ رقم و با ۰۹ شروع شود.",
            normalized=value,
        )
    return ValidationResult(valid=True, message="", normalized=value)


def validate_email(raw: object, *, required: bool = True) -> ValidationResult:
    text = raw if isinstance(raw, str) else ""
    value = text.strip().lower()
    if not value:
        if required:
            return ValidationResult(valid=False, message="ایمیل الزامی است.", normalized="")
        return ValidationResult(valid=True, message="", normalized="")
    if not _EMAIL_RE.match(value):
        return ValidationResult(valid=False, message="فرمت ایمیل معتبر نیست.", normalized=value)
    return ValidationResult(valid=True, message="", normalized=value)


def validate_identifier(raw: object) -> ValidationResult:
    text = raw if isinstance(raw, str) else ""
    value = normalize_digits(text).strip()
    if not value:
        return ValidationResult(
            valid=False,
            message="لطفاً شماره موبایل یا ایمیل را وارد کنید.",
            normalized="",
            identifier_type=None,
        )
    if "@" in value:
        res = validate_email(value, required=True)
        return ValidationResult(
            valid=res.valid,
            message=res.message,
            normalized=res.normalized,
            identifier_type="email",
        )
    res = validate_iranian_mobile(value)
    return ValidationResult(
        valid=res.valid,
        message=res.message,
        normalized=res.normalized,
        identifier_type="mobile",
    )


def evaluate_password_strength(password: object) -> ValidationResult:
    pwd = password if isinstance(password, str) else ""
    if not pwd:
        return ValidationResult(
            valid=False,
            message="رمز عبور الزامی است.",
            score=0,
            level="empty",
        )
    if len(pwd) < 8:
        return ValidationResult(
            valid=False,
            message="رمز عبور باید حداقل ۸ کاراکتر باشد.",
            score=1,
            level="weak",
        )
    if pwd.lower() in COMMON_PASSWORDS or len(set(pwd)) == 1:
        return ValidationResult(
            valid=False,
            message="این رمز عبور بسیار رایج یا قابل حدس است. لطفاً عبارت امن‌تری انتخاب کنید.",
            score=1,
            level="weak",
        )

    score = 2
    if len(pwd) >= 10:
        score += 1
    if len(pwd) >= 13 or (_LETTER_RE.search(pwd) and _DIGIT_RE.search(pwd)):
        score += 1
    score = min(score, 4)

    levels = {2: "fair", 3: "good", 4: "strong"}
    return ValidationResult(
        valid=True,
        message="",
        score=score,
        level=levels[score],
    )


def validate_required_text(
    raw: object,
    field_label: str,
    *,
    min_len: int = 2,
    max_len: int = 120,
) -> ValidationResult:
    text = raw if isinstance(raw, str) else ""
    value = text.strip()
    if not value:
        return ValidationResult(valid=False, message=f"{field_label} الزامی است.", normalized="")
    if len(value) < min_len:
        return ValidationResult(
            valid=False,
            message=f"{field_label} باید حداقل {min_len} کاراکتر باشد.",
            normalized=value,
        )
    if len(value) > max_len:
        return ValidationResult(
            valid=False,
            message=f"{field_label} نباید بیشتر از {max_len} کاراکتر باشد.",
            normalized=value,
        )
    return ValidationResult(valid=True, message="", normalized=value)


def validate_otp_code(raw: object) -> ValidationResult:
    text = raw if isinstance(raw, str) else ""
    value = normalize_digits(text).strip()
    if not _OTP_RE.match(value):
        return ValidationResult(valid=False, message="کد تأیید باید ۶ رقم باشد.", normalized=value)
    return ValidationResult(valid=True, message="", normalized=value)


def validate_optional_url(raw: object) -> ValidationResult:
    text = raw if isinstance(raw, str) else ""
    value = text.strip()
    if not value:
        return ValidationResult(valid=True, message="", normalized="")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        if "://" not in value:
            return ValidationResult(valid=False, message="آدرس وب‌سایت معتبر نیست.", normalized=value)
        return ValidationResult(
            valid=False,
            message="آدرس وب‌سایت باید با http:// یا https:// شروع شود.",
            normalized=value,
        )
    return ValidationResult(valid=True, message="", normalized=value)
