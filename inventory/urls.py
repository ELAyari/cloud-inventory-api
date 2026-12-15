from django.urls import path
from rest_framework.routers import DefaultRouter

from .rag_views import AskView, DocumentView, ReindexResourcesView
from .views import ResourceViewSet, SnapshotView

router = DefaultRouter()
router.register("resources", ResourceViewSet, basename="resource")

urlpatterns = [
    path("snapshots/", SnapshotView.as_view(), name="snapshot-list"),
    path("documents/", DocumentView.as_view(), name="document-list"),
    path("reindex-resources/", ReindexResourcesView.as_view(), name="reindex-resources"),
    path("ask/", AskView.as_view(), name="ask"),
] + router.urls
