import logging

from django.db import Error, connection
from django.http import JsonResponse
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)


@require_safe
def saude(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Error as erro:
        # O motivo fica só no log do servidor.
        logger.warning("Saúde: o banco não respondeu: %s", erro)
        return JsonResponse({"situacao": "erro"}, status=503)
    return JsonResponse({"situacao": "ok"})
