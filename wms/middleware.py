class NoStoreApiMiddleware:
    """Stop browsers/proxies caching API responses (the UI polls for fresh state)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/") or request.path == "/health/":
            response["Cache-Control"] = "no-store"
        return response
