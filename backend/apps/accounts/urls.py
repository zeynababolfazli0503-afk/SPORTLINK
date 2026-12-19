"""URL routes for `/api/auth/` (Phase 1 — Step 1.2)."""

from django.urls import path

from apps.accounts.views import (
    csrf_cookie_view,
    login_view,
    logout_view,
    me_view,
    otp_login_view,
    otp_request_view,
    otp_verify_view,
    password_change_view,
    password_reset_view,
    register_view,
    session_status_view,
)

urlpatterns = [
    path("csrf/", csrf_cookie_view, name="auth-csrf"),
    path("session/", session_status_view, name="auth-session"),
    path("me/", me_view, name="auth-me"),
    path("register/", register_view, name="auth-register"),
    path("login/", login_view, name="auth-login"),
    path("logout/", logout_view, name="auth-logout"),
    path("otp/request/", otp_request_view, name="auth-otp-request"),
    path("otp/verify/", otp_verify_view, name="auth-otp-verify"),
    path("otp/login/", otp_login_view, name="auth-otp-login"),
    path("password/change/", password_change_view, name="auth-password-change"),
    path("password/reset/", password_reset_view, name="auth-password-reset"),
]
