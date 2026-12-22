import uuid


class RequestIdMiddleware:
    """Attach X-Request-ID header across every HTTP request and response."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.request_id = req_id
        response = self.get_response(request)
        response["X-Request-ID"] = req_id
        return response
