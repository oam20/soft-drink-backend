from apps.authorization.views import CapabilitiesView
from shared.urls import flex_path

urlpatterns = [
    flex_path("capabilities", CapabilitiesView.as_view(), name="authz-capabilities"),
]
