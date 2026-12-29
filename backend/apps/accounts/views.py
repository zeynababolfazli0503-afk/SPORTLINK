"""Step 1.2 Authentication, Session, CSRF, OTP, and Password Management REST views."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.middleware.csrf import get_token
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import OtpPurpose, User
from apps.accounts.otp_service import (
    OtpError,
    consume_verified_otp_token,
    request_otp,
    verify_otp_and_issue_token,
)
from apps.accounts.permissions import (
    IsAuthenticatedActive,
    get_client_ip,
    get_client_user_agent,
    is_active_authenticated_user,
)
from apps.accounts.serializers import (
    LoginSerializer,
    OtpLoginSerializer,
    OtpRequestSerializer,
    OtpVerifySerializer,
    PasswordChangeSerializer,
    PasswordResetSerializer,
    RegisterSerializer,
    UserPublicSerializer,
)
from apps.accounts.rate_limit import (
    clear_auth_subject_limit,
    enforce_auth_rate_limit,
)
from apps.accounts.services import (
    AuthServiceError,
    change_user_password,
    register_user_with_otp,
    reset_user_password_with_otp,
)


def _rate_limited_response(retry_after_seconds: int, *, unavailable: bool = False) -> Response:
    wait = max(1, int(retry_after_seconds))
    if unavailable:
        response = Response(
            {
                "detail": "سرویس کنترل درخواست‌ها موقتاً در دسترس نیست. لطفاً کمی بعد دوباره تلاش کنید.",
                "code": "rate_limit_unavailable",
                "retry_after_seconds": wait,
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        response["Retry-After"] = str(wait)
        return response
    response = Response(
        {
            "detail": f"تعداد درخواست‌ها بیش از حد مجاز است. لطفاً {wait} ثانیه دیگر دوباره تلاش کنید.",
            "code": "rate_limited",
            "retry_after_seconds": wait,
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(wait)
    return response


def _bind_session_metadata(request: Request) -> None:
    session = getattr(request, "session", None)
    if session is not None and hasattr(session, "set_client_metadata"):
        session.set_client_metadata(
            user_agent=get_client_user_agent(request),
            ip_address=get_client_ip(request),
        )


def csrf_enforced(view_func):
    """Ensure Django CsrfViewMiddleware protects DRF @api_view POST endpoints even when unauthenticated.

    DRF's `@api_view` sets `csrf_exempt = True`, and `@csrf_protect`'s `functools.wraps` copies
    `__dict__` (including `csrf_exempt = True`), which would bypass CSRF on unauthenticated POSTs.
    Clearing `csrf_exempt = False` restores strict CSRF checks for all callers.
    """
    protected = csrf_protect(view_func)
    protected.csrf_exempt = False
    return protected


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf_cookie_view(request: Request) -> Response:
    """Issue/refresh the CSRF cookie for static MPA frontend pages."""
    get_token(request._request)
    return Response(
        {
            "csrf_cookie_name": settings.CSRF_COOKIE_NAME,
            "csrf_header_name": "X-CSRFToken",
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def session_status_view(request: Request) -> Response:
    """Return current session authentication state cleanly for guests and signed-in users."""
    get_token(request._request)
    if is_active_authenticated_user(request.user):
        return Response(
            {
                "authenticated": True,
                "user": UserPublicSerializer(request.user).data,
            },
            status=status.HTTP_200_OK,
        )
    return Response(
        {
            "authenticated": False,
            "user": None,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticatedActive])
def me_view(request: Request) -> Response:
    """Return authenticated active user profile (strictly rejects unauthenticated callers)."""
    return Response(
        {
            "authenticated": True,
            "user": UserPublicSerializer(request.user).data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request: Request) -> Response:
    """Authenticate active user with mobile or email + password and issue DB-backed session."""
    serializer = LoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    identifier = serializer.validated_data["identifier"]
    limit = enforce_auth_rate_limit(
        action="login",
        ip_address=get_client_ip(request),
        subject=identifier,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    user = authenticate(
        request._request,
        identifier=identifier,
        password=serializer.validated_data["password"],
    )
    if user is None:
        return Response(
            {
                "detail": "شماره موبایل/ایمیل یا رمز عبور نادرست است.",
                "code": "invalid_credentials",
            },
            status=status.HTTP_401_UNAUTHORIZED,
        )

    clear_auth_subject_limit(action="login", subject=identifier)
    _bind_session_metadata(request)
    login(request._request, user)
    return Response(
        {
            "detail": "ورود با موفقیت انجام شد.",
            "user": UserPublicSerializer(user).data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def logout_view(request: Request) -> Response:
    """Revoke current `user_sessions` record and clear HttpOnly session cookie."""
    logout(request._request)
    return Response(
        {
            "detail": "خروج از حساب کاربری با موفقیت انجام شد.",
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def register_view(request: Request) -> Response:
    """Register a new user after server-side OTP proof verification and create session."""
    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    limit = enforce_auth_rate_limit(
        action="register",
        ip_address=get_client_ip(request),
        subject=data["mobile"],
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        user = register_user_with_otp(
            first_name=data["first_name"],
            last_name=data["last_name"],
            email=data.get("email"),
            mobile=data["mobile"],
            password=data["password"],
            city_id=data.get("city_id"),
            verification_token=data["verification_token"],
        )
    except (OtpError, AuthServiceError) as exc:
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    _bind_session_metadata(request)
    login(request._request, user)
    return Response(
        {
            "detail": "ثبت‌نام با موفقیت انجام شد.",
            "user": UserPublicSerializer(user).data,
        },
        status=status.HTTP_201_CREATED,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def otp_request_view(request: Request) -> Response:
    """Generate and dispatch a 6-digit OTP stored hashed in `otp_verifications`."""
    serializer = OtpRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    limit = enforce_auth_rate_limit(
        action="otp_request",
        ip_address=get_client_ip(request),
        subject=data["mobile"],
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        outcome = request_otp(raw_mobile=data["mobile"], purpose=data["purpose"])
    except OtpError as exc:
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    detail = (
        "در صورت معتبر بودن اطلاعات، کد تأیید ۶ رقمی ارسال خواهد شد."
        if data["purpose"] in {OtpPurpose.RESET_PASSWORD, OtpPurpose.LOGIN}
        else "کد تأیید ۶ رقمی به شماره موبایل شما ارسال شد."
    )
    return Response(
        {
            "detail": detail,
            "mobile": outcome.mobile,
            "purpose": outcome.purpose,
            "expires_in_seconds": outcome.expires_in_seconds,
            "resend_after_seconds": outcome.resend_after_seconds,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def otp_verify_view(request: Request) -> Response:
    """Verify a 6-digit OTP code and return an HMAC-signed short-lived proof token."""
    serializer = OtpVerifySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    limit = enforce_auth_rate_limit(
        action="otp_verify",
        ip_address=get_client_ip(request),
        subject=data["mobile"],
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        outcome = verify_otp_and_issue_token(
            raw_mobile=data["mobile"],
            purpose=data["purpose"],
            raw_code=data["code"],
        )
    except OtpError as exc:
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    return Response(
        {
            "verified": True,
            "purpose": outcome.purpose,
            "mobile": outcome.mobile,
            "verification_token": outcome.verification_token,
            "expires_in_seconds": outcome.expires_in_seconds,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def otp_login_view(request: Request) -> Response:
    """Verify and consume a `login` OTP code and authenticate active user."""
    serializer = OtpLoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    limit = enforce_auth_rate_limit(
        action="otp_login",
        ip_address=get_client_ip(request),
        subject=data["mobile"],
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        verify_outcome = verify_otp_and_issue_token(
            raw_mobile=data["mobile"],
            purpose=OtpPurpose.LOGIN,
            raw_code=data["code"],
        )
        with transaction.atomic():
            consume_verified_otp_token(
                verification_token=verify_outcome.verification_token,
                mobile=verify_outcome.mobile,
                purpose=OtpPurpose.LOGIN,
            )
            user = (
                User.objects.select_related("city")
                .filter(
                    mobile=verify_outcome.mobile,
                    deleted_at__isnull=True,
                    is_active=True,
                )
                .first()
            )
            if user is None:
                return Response(
                    {
                        "detail": "حساب کاربری فعال با این مشخصات یافت نشد.",
                        "code": "invalid_credentials",
                    },
                    status=status.HTTP_401_UNAUTHORIZED,
                )
    except OtpError as exc:
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    _bind_session_metadata(request)
    login(request._request, user)
    return Response(
        {
            "detail": "ورود با کد تأیید با موفقیت انجام شد.",
            "user": UserPublicSerializer(user).data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsAuthenticatedActive])
def password_change_view(request: Request) -> Response:
    """Change current user's password, revoke all prior sessions, and rotate active session."""
    serializer = PasswordChangeSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    limit = enforce_auth_rate_limit(
        action="password_change",
        ip_address=get_client_ip(request),
        subject=str(request.user.id),
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        revoked_count = change_user_password(
            user=request.user,
            current_password=data["current_password"],
            new_password=data["new_password"],
        )
    except AuthServiceError as exc:
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    # All prior sessions were revoked; issue a fresh rotated session for the active caller.
    _bind_session_metadata(request)
    login(request._request, request.user)
    return Response(
        {
            "detail": "رمز عبور با موفقیت تغییر یافت و نشست‌های قبلی باطل شدند.",
            "revoked_sessions_count": revoked_count,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def password_reset_view(request: Request) -> Response:
    """Reset forgotten password using verified `reset_password` OTP proof and revoke all sessions."""
    serializer = PasswordResetSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    limit = enforce_auth_rate_limit(
        action="password_reset",
        ip_address=get_client_ip(request),
        subject=data["mobile"],
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        revoked_count = reset_user_password_with_otp(
            mobile=data["mobile"],
            verification_token=data["verification_token"],
            new_password=data["new_password"],
        )
    except (OtpError, AuthServiceError) as exc:
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    logout(request._request)
    return Response(
        {
            "detail": "رمز عبور با موفقیت بازیابی شد و تمام نشست‌های قبلی باطل شدند.",
            "revoked_sessions_count": revoked_count,
        },
        status=status.HTTP_200_OK,
    )
