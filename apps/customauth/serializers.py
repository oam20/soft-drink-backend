from rest_framework import serializers

INDIAN_PHONE_REGEX = r"^[6-9][0-9]{9}$"


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(min_length=8, max_length=128)
    full_name = serializers.CharField(min_length=2, max_length=100)
    phone = serializers.RegexField(
        INDIAN_PHONE_REGEX, required=False, allow_null=True, allow_blank=True
    )


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(min_length=1, max_length=128)


class OtpRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class OtpVerifySerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.RegexField(r"^[0-9]{6}$")


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=10, max_length=200)
    new_password = serializers.CharField(min_length=8, max_length=128)


class UserOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()
    phone = serializers.CharField(allow_null=True)
    role = serializers.CharField()
    email_verified = serializers.BooleanField()


class AdminUserCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(min_length=8, max_length=128)
    full_name = serializers.CharField(min_length=2, max_length=160)
    phone = serializers.RegexField(
        INDIAN_PHONE_REGEX, required=False, allow_null=True, allow_blank=True
    )
    role = serializers.ChoiceField(
        choices=["consumer", "ops_staff", "admin"], default="consumer"
    )
    is_active = serializers.BooleanField(default=True)
    email_verified = serializers.BooleanField(default=True)


class AdminUserUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(min_length=2, max_length=160, required=False)
    phone = serializers.RegexField(
        INDIAN_PHONE_REGEX, required=False, allow_null=True, allow_blank=True
    )
    role = serializers.ChoiceField(
        choices=["consumer", "ops_staff", "admin"], required=False
    )
    is_active = serializers.BooleanField(required=False)
    email_verified = serializers.BooleanField(required=False)
    password = serializers.CharField(
        min_length=8, max_length=128, required=False, allow_blank=True
    )
