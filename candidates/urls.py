from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    CandidateMeView,
    PasswordLoginView,
    RequestOTPView,
    SetPasswordView,
    VerifyOTPView,
)

urlpatterns = [
    path("auth/otp/request", RequestOTPView.as_view(), name="candidate-otp-request"),
    path("auth/otp/verify", VerifyOTPView.as_view(), name="candidate-otp-verify"),
    path("auth/login", PasswordLoginView.as_view(), name="candidate-login"),
    path("auth/refresh", TokenRefreshView.as_view(), name="candidate-token-refresh"),
    path("me", CandidateMeView.as_view(), name="candidate-me"),
    path("me/password", SetPasswordView.as_view(), name="candidate-set-password"),
]
