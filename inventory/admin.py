from django.contrib import admin

from .models import Resource


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("provider", "type", "region", "identifier", "captured_at")
    list_filter = ("provider", "type", "region")
    search_fields = ("identifier",)
