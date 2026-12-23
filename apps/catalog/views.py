from django.core.cache import cache
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.policies import (
    can_view_admin_catalog,
    require_catalog_write,
    require_contact_manage,
    require_pincodes_write,
)
from apps.catalog.selectors import (
    check_pincode,
    get_product_by_slug,
    list_contact_messages,
    list_pincodes,
    list_products,
    list_topic_routes,
)
from apps.catalog.serializers import (
    ContactMessageInputSerializer,
    ContactStatusUpdateSerializer,
    PincodeCreateSerializer,
    PincodeUpdateSerializer,
    ProductInputSerializer,
    TopicRouteInputSerializer,
    VariantInputSerializer,
    VariantUpdateSerializer,
)
from apps.catalog.services import (
    DEFAULT_TOPIC_ROUTES,
    archive_product,
    attach_product_image,
    create_contact_message,
    create_pincode,
    create_product,
    create_variant,
    delete_contact_message,
    delete_pincode,
    delete_product,
    delete_product_media,
    delete_variant,
    update_contact_status,
    update_pincode,
    update_product,
    update_variant,
    upsert_topic_route,
)
from shared.authentication import CsrfProtectedMixin
from shared.exceptions import DomainError
from shared.rate_limit import rate_limiter
from shared.security import get_client_ip


class PublicProductListView(APIView):
    def get(self, request):
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", "20"))))
        except ValueError:
            page_size = 20
        q = request.query_params.get("q")
        if not q:
            ver = cache.get("catalog:ver", 1)
            cache_key = f"catalog:list:{ver}:{page}:{page_size}"
            cached = cache.get(cache_key)
            if cached is not None:
                return Response(cached)
            items, total = list_products(page=page, page_size=page_size, q=q, active_only=True)
            payload = {"data": items, "meta": {"page": page, "page_size": page_size, "total": total}}
            cache.set(cache_key, payload, timeout=30)
            return Response(payload)

        items, total = list_products(page=page, page_size=page_size, q=q, active_only=True)
        return Response(
            {"data": items, "meta": {"page": page, "page_size": page_size, "total": total}}
        )


class PublicProductDetailView(APIView):
    def get(self, request, slug: str):
        include_inactive = can_view_admin_catalog(request.user)
        if not include_inactive:
            ver = cache.get("catalog:ver", 1)
            cache_key = f"catalog:slug:{ver}:{slug}"
            cached = cache.get(cache_key)
            if cached is not None:
                return Response(cached)
            payload = get_product_by_slug(slug=slug, include_inactive=False)
            cache.set(cache_key, payload, timeout=30)
            return Response(payload)
        return Response(get_product_by_slug(slug=slug, include_inactive=include_inactive))


class PincodeLookupView(APIView):
    authentication_classes = []

    def get(self, request, pincode: str):
        return Response(check_pincode(pincode=pincode))


class ContactSubmitView(CsrfProtectedMixin, APIView):
    authentication_classes = []

    def post(self, request):
        serializer = ContactMessageInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("website"):
            raise DomainError(status_code=400, code="SPAM_DETECTED", message="Unable to submit enquiry.")
        ip = get_client_ip(request)
        rate_limiter.check(f"contact:{ip}", limit=5, window_seconds=3600)
        return Response(create_contact_message(data=data, source_ip=ip), status=status.HTTP_201_CREATED)


class AdminContactListView(APIView):
    def get(self, request):
        require_contact_manage(request.user)
        status_filter = request.query_params.get("status") or None
        topic_filter = request.query_params.get("topic") or None
        q = request.query_params.get("q") or None
        return Response(
            list_contact_messages(status=status_filter, topic=topic_filter, q=q)
        )


class AdminContactDetailView(CsrfProtectedMixin, APIView):
    def patch(self, request, message_id):
        actor = require_contact_manage(request.user)
        serializer = ContactStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_contact_status(
                message_id=message_id,
                status=serializer.validated_data["status"],
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def delete(self, request, message_id):
        actor = require_contact_manage(request.user)
        delete_contact_message(
            message_id=message_id,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminTopicRoutesView(CsrfProtectedMixin, APIView):
    def get(self, request):
        require_contact_manage(request.user)
        return Response(list_topic_routes(default_routes=DEFAULT_TOPIC_ROUTES))

    def put(self, request):
        actor = require_contact_manage(request.user)
        serializer = TopicRouteInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            upsert_topic_route(
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )


class AdminPincodeListCreateView(CsrfProtectedMixin, APIView):
    def get(self, request):
        require_pincodes_write(request.user)
        q = request.query_params.get("q") or None
        svc_raw = request.query_params.get("is_serviceable")
        is_serviceable = None
        if svc_raw is not None and svc_raw != "":
            is_serviceable = svc_raw.strip().lower() in {"1", "true", "yes"}
        return Response(list_pincodes(q=q, is_serviceable=is_serviceable))

    def post(self, request):
        actor = require_pincodes_write(request.user)
        serializer = PincodeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            create_pincode(
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            ),
            status=status.HTTP_201_CREATED,
        )


class AdminPincodeDetailView(CsrfProtectedMixin, APIView):
    def patch(self, request, pincode: str):
        actor = require_pincodes_write(request.user)
        serializer = PincodeUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_pincode(
                pincode=pincode,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def delete(self, request, pincode: str):
        actor = require_pincodes_write(request.user)
        delete_pincode(
            pincode=pincode,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------- Admin Catalog Views ----------


class AdminProductListCreateView(CsrfProtectedMixin, APIView):
    def get(self, request):
        require_catalog_write(request.user)
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", "50"))))
        except ValueError:
            page_size = 50
        items, total = list_products(
            page=page,
            page_size=page_size,
            active_only=False,
            include_admin_stock=True,
        )
        return Response(
            {"data": items, "meta": {"page": page, "page_size": page_size, "total": total}}
        )

    def post(self, request):
        actor = require_catalog_write(request.user)
        serializer = ProductInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            create_product(
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            ),
            status=status.HTTP_201_CREATED,
        )


class AdminProductDetailView(CsrfProtectedMixin, APIView):
    def put(self, request, product_id):
        actor = require_catalog_write(request.user)
        serializer = ProductInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_product(
                product_id=product_id,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def patch(self, request, product_id):
        actor = require_catalog_write(request.user)
        serializer = ProductInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_product(
                product_id=product_id,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def delete(self, request, product_id):
        actor = require_catalog_write(request.user)
        permanent = str(request.query_params.get("permanent", "")).strip().lower() in {
            "1",
            "true",
            "yes",
        }
        if permanent:
            delete_product(product_id=product_id, actor=actor, ip=get_client_ip(request))
        else:
            archive_product(product_id=product_id, actor=actor, ip=get_client_ip(request))
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminProductMediaUploadView(CsrfProtectedMixin, APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request, product_id):
        actor = require_catalog_write(request.user)
        upload_file = request.FILES.get("file")
        if not upload_file:
            raise DomainError(
                status_code=400,
                code="MISSING_FILE",
                message="Image file field 'file' is required.",
            )
        replace_raw = str(request.data.get("replace_primary", "true")).strip().lower()
        replace_primary = replace_raw not in {"false", "0", "no"}
        alt = request.data.get("alt")
        file_bytes = upload_file.read()
        content_type = getattr(upload_file, "content_type", None) or "application/octet-stream"
        updated = attach_product_image(
            product_id=product_id,
            file_bytes=file_bytes,
            content_type=content_type,
            alt=alt,
            replace_primary=replace_primary,
            actor=actor,
            ip=get_client_ip(request),
        )
        return Response(updated, status=status.HTTP_201_CREATED)


class AdminProductMediaDeleteView(CsrfProtectedMixin, APIView):
    def delete(self, request, product_id, media_id):
        actor = require_catalog_write(request.user)
        return Response(
            delete_product_media(
                product_id=product_id,
                media_id=media_id,
                actor=actor,
                ip=get_client_ip(request),
            )
        )


class AdminVariantCreateView(CsrfProtectedMixin, APIView):
    def post(self, request, product_id):
        actor = require_catalog_write(request.user)
        serializer = VariantInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            create_variant(
                product_id=product_id,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            ),
            status=status.HTTP_201_CREATED,
        )


class AdminVariantUpdateView(CsrfProtectedMixin, APIView):
    def put(self, request, variant_id):
        actor = require_catalog_write(request.user)
        serializer = VariantInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_variant(
                variant_id=variant_id,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def patch(self, request, variant_id):
        actor = require_catalog_write(request.user)
        serializer = VariantUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_variant(
                variant_id=variant_id,
                data=serializer.validated_data,
                actor=actor,
                ip=get_client_ip(request),
            )
        )

    def delete(self, request, variant_id):
        actor = require_catalog_write(request.user)
        delete_variant(variant_id=variant_id, actor=actor, ip=get_client_ip(request))
        return Response(status=status.HTTP_204_NO_CONTENT)
