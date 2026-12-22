from apps.customers.views import AddressDetailView, AddressesView, MeView
from shared.urls import flex_path

urlpatterns = [
    flex_path("", MeView.as_view(), name="account-me"),
    flex_path("addresses", AddressesView.as_view(), name="account-addresses"),
    flex_path("addresses/<uuid:address_id>", AddressDetailView.as_view(), name="account-address-detail"),
]
