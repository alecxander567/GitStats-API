from django.http import JsonResponse


def health(request):
    """Public health check. Used by the frontend to wake a sleeping server."""
    response = JsonResponse({"status": "ok"})
    response["Cache-Control"] = "no-store"
    return response
