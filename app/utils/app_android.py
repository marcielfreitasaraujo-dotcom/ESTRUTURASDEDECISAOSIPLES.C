"""Detecta quando a página está aberta dentro do app Android (Google Play).

Dentro do app não mostramos compra da assinatura (regra de pagamentos da Play).
A marca é um cookie gravado por static/js/app-android.js na primeira abertura.
"""

from flask import has_request_context, request

COOKIE = "finup_app"
VALOR = "android"


def em_app_android() -> bool:
    if not has_request_context():
        return False
    return request.cookies.get(COOKIE) == VALOR
