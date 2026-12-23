from django.db import connection
from rest_framework.response import Response
from rest_framework.views import APIView

from shared.exceptions import DomainError


class HealthzView(APIView):
    authentication_classes = []

    def get(self, request):
        return Response({"status": "ok"})


class ReadyzView(APIView):
    authentication_classes = []

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as exc:
            raise DomainError(
                status_code=503,
                code="DB_UNAVAILABLE",
                message="Unable to execute readiness check against database.",
            ) from exc
        return Response({"status": "ready"})
