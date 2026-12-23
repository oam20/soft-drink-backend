import uuid

from asgiref.sync import iscoroutinefunction
from django.utils.decorators import sync_and_async_middleware


@sync_and_async_middleware
def RequestIdMiddleware(get_response):
    """Attach X-Request-ID header cleanly in both ASGI async and WSGI sync pipelines."""
    if iscoroutinefunction(get_response):

        async def middleware(request):
            req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
            request.request_id = req_id
            response = await get_response(request)
            response["X-Request-ID"] = req_id
            return response

        return middleware

    def middleware(request):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.request_id = req_id
        response = get_response(request)
        response["X-Request-ID"] = req_id
        return response

    return middleware
