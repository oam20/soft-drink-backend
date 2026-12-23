from apps.customauth.views import (
    CsrfTokenView,
    ForgotPasswordView,
    LoginView,
    LogoutView,
    OtpRequestView,
    OtpVerifyView,
    RegisterView,
    ResetPasswordView,
)
from shared.urls import flex_path

urlpatterns = [
    flex_path("csrf", CsrfTokenView.as_view(), name="auth-csrf"),
    flex_path("register", RegisterView.as_view(), name="auth-register"),
    flex_path("login", LoginView.as_view(), name="auth-login"),
    flex_path("logout", LogoutView.as_view(), name="auth-logout"),
    flex_path("otp/request", OtpRequestView.as_view(), name="auth-otp-request"),
    flex_path("otp/verify", OtpVerifyView.as_view(), name="auth-otp-verify"),
    flex_path("password/forgot", ForgotPasswordView.as_view(), name="auth-password-forgot"),
    flex_path("password/reset", ResetPasswordView.as_view(), name="auth-password-reset"),
]
