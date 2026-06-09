from __future__ import annotations

from django.urls import path

from . import views

urlpatterns = [
    path("", views.list_tools, name="mcp_list_tools"),
    path("tools/<str:tool_name>", views.invoke_tool, name="mcp_invoke_tool"),
]
