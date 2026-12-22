from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("requests/<int:pk>/withdraw/", views.withdraw, name="withdraw"),
    path("requests/<int:pk>/cancel/", views.cancel, name="cancel"),
    path("approvals/", views.approvals, name="approvals"),
    path("approvals/<int:pk>/decide/", views.decide, name="decide"),
    path("decide/<str:token>/<str:action>/", views.decide_by_email, name="decide_by_email"),
    path("manage/report/", views.report, name="report"),
    path("manage/holidays/import/", views.import_holidays, name="import_holidays"),
    path("manage/status/", views.system_status, name="system_status"),
    path("health/", views.health, name="health"),
]
