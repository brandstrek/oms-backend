import uuid

from .logging import request_id
from .tenancy import use_brand, valid_brand


class RequestIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.id = uuid.uuid4().hex
        token = request_id.set(request.id)
        try:
            response = self.get_response(request)
        finally:
            request_id.reset(token)
        response["X-Request-ID"] = request.id
        return response


class BrandMiddleware:
    """Resolve the brand from the signed-in user's memberships, never from request input."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.accounts.services import membership_for

        request.actor = None
        if not request.user.is_authenticated:
            return self.get_response(request)
        brand = request.session.get("brand")
        actor = membership_for(request.user, brand) if valid_brand(brand) else None
        if actor is None:
            return self.get_response(request)
        request.actor = actor
        with use_brand(brand):
            response = self.get_response(request)
            if hasattr(response, "render") and not response.is_rendered:
                response.render()
        if not response.has_header("Cache-Control"):
            response["Cache-Control"] = "private, no-store"
        return response
