"""URLs served by the forum app, mounted under ``/forum/``."""

from django.urls import path

from forum.views.category import CategoryView
from forum.views.edit import PostEditView, PostHistoryView
from forum.views.index import ForumIndexView
from forum.views.moderate import PostModerateView, ThreadModerateView
from forum.views.report import PostReportView, ReportDismissView, ReportQueueView
from forum.views.search import ForumSearchView
from forum.views.thread_detail import ThreadDetailView
from forum.views.thread_new import ThreadCreateView

app_name = "forum"

urlpatterns = [
    path("", ForumIndexView.as_view(), name="index"),
    path("search/", ForumSearchView.as_view(), name="search"),
    path("reports/", ReportQueueView.as_view(), name="reports"),
    path(
        "reports/<int:pk>/dismiss/", ReportDismissView.as_view(), name="report_dismiss"
    ),
    path("c/<slug:slug>/", CategoryView.as_view(), name="category"),
    path("c/<slug:slug>/new/", ThreadCreateView.as_view(), name="new_thread"),
    path("t/<slug:slug>/", ThreadDetailView.as_view(), name="thread"),
    path(
        "t/<slug:slug>/<str:action>/",
        ThreadModerateView.as_view(),
        name="thread_moderate",
    ),
    # The report page comes first so "report" is never read as a moderation action.
    path("p/<int:pk>/report/", PostReportView.as_view(), name="report_post"),
    path("p/<int:pk>/edit/", PostEditView.as_view(), name="edit_post"),
    path("p/<int:pk>/history/", PostHistoryView.as_view(), name="post_history"),
    path("p/<int:pk>/<str:action>/", PostModerateView.as_view(), name="post_moderate"),
]
