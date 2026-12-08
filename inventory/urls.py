from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import ResourceViewSet, SnapshotView

router = DefaultRouter()
router.register("resources", ResourceViewSet, basename="resource")

urlpatterns = [
    path("snapshots/", SnapshotView.as_view(), name="snapshot-list"),
] + router.urls
