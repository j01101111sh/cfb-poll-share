"""URLs served by the accounts app."""

from django.urls import path

from accounts.views.delete_account import DeleteAccountView
from accounts.views.invite import InviteView
from accounts.views.invite_manage import InviteManageView
from accounts.views.invite_revoke import InviteRevokeView
from accounts.views.login import LoginView
from accounts.views.logout import LogoutView
from accounts.views.password_change import PasswordChangeView
from accounts.views.password_reset_request import PasswordResetRequestView
from accounts.views.password_reset_sent import PasswordResetSentView
from accounts.views.profile import ProfileView
from accounts.views.reset_confirm import ResetConfirmView
from accounts.views.signup import SignupView

app_name = "accounts"

urlpatterns = [
    path("login/", LoginView.as_view(), name="login"),
    path("signup/", SignupView.as_view(), name="signup"),
    path("invite/<str:token>/", InviteView.as_view(), name="invite"),
    path("invites/", InviteManageView.as_view(), name="invites"),
    path(
        "invites/<int:pk>/revoke/",
        InviteRevokeView.as_view(),
        name="invite-revoke",
    ),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("profile/", ProfileView.as_view(), name="profile"),
    path("profile/delete/", DeleteAccountView.as_view(), name="delete-account"),
    path("password/change/", PasswordChangeView.as_view(), name="password-change"),
    path(
        "password/reset/",
        PasswordResetRequestView.as_view(),
        name="password-reset",
    ),
    path(
        "password/reset/sent/",
        PasswordResetSentView.as_view(),
        name="password-reset-sent",
    ),
    path("reset/<str:token>/", ResetConfirmView.as_view(), name="reset-confirm"),
]
