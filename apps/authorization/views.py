from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import get_capabilities, require_permission
from apps.authorization.selectors import list_audit_logs
from apps.catalog.models import Pincode, Product, ProductVariant
from apps.customauth.models import User
from apps.inventory.selectors import get_available_qty, get_reserved_qty_map


class CapabilitiesView(APIView):
    def get(self, request):
        return Response(get_capabilities(request.user))


class AdminDashboardSummaryView(APIView):
    def get(self, request):
        require_permission(request.user, "orders:read")
        active_products = Product.objects.filter(status=Product.STATUS_ACTIVE).count()
        variants = list(ProductVariant.objects.all())
        reserved_map = get_reserved_qty_map([v.id for v in variants])
        low_stock = 0
        out_of_stock = 0
        for v in variants:
            avail = get_available_qty(v, reserved_qty=reserved_map.get(v.id, 0))
            if avail <= 0:
                out_of_stock += 1
            elif avail <= v.low_stock_threshold:
                low_stock += 1

        return Response(
            {
                "active_products": active_products,
                "total_variants": len(variants),
                "low_stock_variants": low_stock,
                "out_of_stock_variants": out_of_stock,
                "registered_users": User.objects.count(),
                "serviceable_pincodes": Pincode.objects.filter(is_serviceable=True).count(),
            }
        )


class AdminAuditListView(APIView):
    def get(self, request):
        require_permission(request.user, "audit:read")
        try:
            limit = min(100, max(1, int(request.query_params.get("limit", "30"))))
        except ValueError:
            limit = 30
        return Response(list_audit_logs(limit=limit))
