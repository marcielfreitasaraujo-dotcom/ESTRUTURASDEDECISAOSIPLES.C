"""Proteção invisível contra robôs no cadastro público.

Quem se cadastra de verdade não vê nem preenche nada a mais:
- um campo escondido (armadilha) que só robôs preenchem;
- um selo com a hora em que o formulário foi aberto: envio rápido demais é robô.
"""

from __future__ import annotations

import time

from flask import current_app
from itsdangerous import BadSignature, URLSafeSerializer

CAMPO_ARMADILHA = "site_empresa"
CAMPO_INICIO = "inicio_form"


def _assinador() -> URLSafeSerializer:
    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="finup-cadastro-inicio")


def selo_inicio() -> str:
    return _assinador().dumps(int(time.time()))


def parece_robo(form) -> str | None:
    """Motivo para recusar o envio, ou None se parece uma pessoa."""
    if (form.get(CAMPO_ARMADILHA) or "").strip():
        return "campo armadilha preenchido"
    minimo = int(current_app.config.get("CADASTRO_TEMPO_MINIMO_S", 3) or 0)
    if minimo <= 0:
        return None
    try:
        aberto = int(_assinador().loads(form.get(CAMPO_INICIO) or ""))
    except (BadSignature, TypeError, ValueError):
        return "formulário sem selo"
    if time.time() - aberto < minimo:
        return "envio rápido demais"
    return None
