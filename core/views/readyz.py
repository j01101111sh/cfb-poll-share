"""Readiness endpoint: can this instance serve real traffic?"""

from django.http import HttpRequest, JsonResponse
from django.utils.cache import add_never_cache_headers
from django.views import View

from core.services.readiness import run_readiness_checks

HTTP_SERVICE_UNAVAILABLE = 503


class ReadyzView(View):
    """Report PostgreSQL, Redis, migrations and worker heartbeat in one response.

    Returns 200 when every check passes and 503 otherwise. Either way the body
    names each check, and on failure ``reason`` says what is wrong.
    """

    def get(self, request: HttpRequest) -> JsonResponse:
        """Run the readiness checks and report them as JSON."""
        results = run_readiness_checks()
        failed = [result for result in results if not result.ok]
        body: dict[str, object] = {
            "status": "unavailable" if failed else "ok",
            "checks": {
                result.name: {"ok": result.ok, "reason": result.reason}
                if result.reason is not None
                else {"ok": result.ok}
                for result in results
            },
        }
        if failed:
            body["reason"] = "; ".join(f"{r.name}: {r.reason}" for r in failed)
        response = JsonResponse(
            body, status=HTTP_SERVICE_UNAVAILABLE if failed else 200
        )
        add_never_cache_headers(response)
        return response
