import logging

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.services import merge_guest_cart_to_user
from apps.customauth.serializers import (
    ForgotPasswordSerializer,
    LoginSerializer,
    OtpRequestSerializer,
    OtpVerifySerializer,
    RegisterSerializer,
    ResetPasswordSerializer,
    UserOutSerializer,
)
from apps.customauth.services import (
    authenticate_user,
    create_otp_code,
    create_password_reset_token,
    create_session,
    register_user,
    reset_password_with_token,
    revoke_session_by_raw_token,
    serialize_user,
    verify_otp_code,
)
from shared.authentication import CsrfProtectedMixin
from shared.rate_limit import rate_limiter
from shared.security import (
    clear_session_cookie,
    generate_opaque_token,
    get_client_ip,
    set_csrf_cookie,
    set_session_cookie,
)

logger = logging.getLogger("solara.auth")


class CsrfTokenView(APIView):
    authentication_classes = []

    @extend_schema(responses={200: dict})
    def get(self, request):
        token = generate_opaque_token(24)
        resp = Response({"csrf_token": token})
        set_csrf_cookie(resp, csrf_token=token)
        return resp


class RegisterView(CsrfProtectedMixin, APIView):
    @extend_schema(request=RegisterSerializer, responses={201: UserOutSerializer})
    def post(self, request):
        ip = get_client_ip(request)
        rate_limiter.check(f"register:{ip}", limit=10, window_seconds=300)
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = register_user(
            email=data["email"],
            password=data["password"],
            full_name=data["full_name"],
            phone=data.get("phone"),
        )
        raw_sid, max_age = create_session(
            user=user, ip=ip, user_agent=request.headers.get("User-Agent")
        )
        merge_guest_cart_to_user(
            user=user, raw_cart_token=request.COOKIES.get(settings.CART_COOKIE_NAME)
        )
        resp = Response(serialize_user(user), status=status.HTTP_201_CREATED)
        set_session_cookie(resp, raw_token=raw_sid, max_age_seconds=max_age)
        return resp


class LoginView(CsrfProtectedMixin, APIView):
    @extend_schema(request=LoginSerializer, responses={200: UserOutSerializer})
    def post(self, request):
        ip = get_client_ip(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email_key = data["email"].strip().lower()

        rate_limiter.check(f"login:ip:{ip}", limit=20, window_seconds=60)
        rate_limiter.check(f"login:acct:{email_key}", limit=10, window_seconds=300)

        user = authenticate_user(email=email_key, password=data["password"])
        raw_sid, max_age = create_session(
            user=user, ip=ip, user_agent=request.headers.get("User-Agent")
        )
        merge_guest_cart_to_user(
            user=user, raw_cart_token=request.COOKIES.get(settings.CART_COOKIE_NAME)
        )
        resp = Response(serialize_user(user))
        set_session_cookie(resp, raw_token=raw_sid, max_age_seconds=max_age)
        return resp


class LogoutView(CsrfProtectedMixin, APIView):
    def post(self, request):
        raw_sid = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
        revoke_session_by_raw_token(raw_sid)
        resp = Response(status=status.HTTP_204_NO_CONTENT)
        clear_session_cookie(resp)
        return resp


class OtpRequestView(CsrfProtectedMixin, APIView):
    @extend_schema(request=OtpRequestSerializer)
    def post(self, request):
        ip = get_client_ip(request)
        serializer = OtpRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email_key = serializer.validated_data["email"].strip().lower()

        rate_limiter.check(f"otp:ip:{ip}", limit=10, window_seconds=300)
        rate_limiter.check(f"otp:acct:{email_key}", limit=5, window_seconds=300)

        code = create_otp_code(email=email_key)
        if code and settings.APP_ENV != "production":
            logger.info("DEV OTP generated for %s: %s", email_key, code)
        return Response({"status": "accepted"}, status=status.HTTP_202_ACCEPTED)


class OtpVerifyView(CsrfProtectedMixin, APIView):
    @extend_schema(request=OtpVerifySerializer, responses={200: UserOutSerializer})
    def post(self, request):
        ip = get_client_ip(request)
        serializer = OtpVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email_key = data["email"].strip().lower()

        rate_limiter.check(f"otp_verify:{ip}:{email_key}", limit=10, window_seconds=300)
        user = verify_otp_code(email=email_key, code=data["code"])
        raw_sid, max_age = create_session(
            user=user, ip=ip, user_agent=request.headers.get("User-Agent")
        )
        merge_guest_cart_to_user(
            user=user, raw_cart_token=request.COOKIES.get(settings.CART_COOKIE_NAME)
        )
        resp = Response(serialize_user(user))
        set_session_cookie(resp, raw_token=raw_sid, max_age_seconds=max_age)
        return resp


class ForgotPasswordView(CsrfProtectedMixin, APIView):
    @extend_schema(request=ForgotPasswordSerializer)
    def post(self, request):
        ip = get_client_ip(request)
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email_key = serializer.validated_data["email"].strip().lower()

        rate_limiter.check(f"pw_forgot:{ip}", limit=10, window_seconds=300)
        token = create_password_reset_token(email=email_key)
        if token and settings.APP_ENV != "production":
            logger.info("DEV password reset token for %s: %s", email_key, token)
        return Response({"status": "accepted"}, status=status.HTTP_202_ACCEPTED)


class ResetPasswordView(CsrfProtectedMixin, APIView):
    @extend_schema(request=ResetPasswordSerializer)
    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        reset_password_with_token(
            raw_token=data["token"], new_password=data["new_password"]
        )
        resp = Response(status=status.HTTP_204_NO_CONTENT)
        clear_session_cookie(resp)
        return resp
