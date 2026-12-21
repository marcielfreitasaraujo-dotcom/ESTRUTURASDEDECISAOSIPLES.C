"""Funil de clientes do cadastro até a assinatura paga (tela do administrador).

Só lê dados que já existem; não grava nada. Robôs (padrão de nome aleatório
sem celular), administrador e família ficam de fora.
"""

from __future__ import annotations

from datetime import timedelta

from app.models import CadastroInfo, Usuario
from app.models.usuario import agora

PERIODOS = {"30": ("Últimos 30 dias", 30), "90": ("Últimos 90 dias", 90), "tudo": ("Desde o início", None)}


def _pct(parte: int, todo: int) -> int | None:
    return round(parte * 100 / todo) if todo else None


def calcular_funil(periodo: str = "30") -> dict:
    from app.extensions import db
    from app.services.cadastro import provavel_robo
    from app.utils.assinatura import status_assinatura_usuario

    if periodo not in PERIODOS:
        periodo = "30"
    rotulo, dias = PERIODOS[periodo]
    consulta = Usuario.query.filter(Usuario.perfil != "admin", Usuario.eh_familia.is_(False))
    if dias:
        consulta = consulta.filter(Usuario.criado_em >= agora() - timedelta(days=dias))
    try:
        with db.session.begin_nested():
            telefones = dict(db.session.query(CadastroInfo.usuario_id, CadastroInfo.telefone).all())
    except Exception:
        telefones = {}
    pessoas = [u for u in consulta.all() if not provavel_robo(u, telefones.get(u.id))]

    cadastros = len(pessoas)
    confirmaram = [u for u in pessoas if u.email_verificado]
    testaram = [u for u in confirmaram if u.teste_gratis_usado]
    status = {u.id: status_assinatura_usuario(u) for u in pessoas}
    assinam = [u for u in pessoas if status[u.id] == "ativa"]
    em_teste = sum(1 for u in pessoas if status[u.id] == "teste")
    sem_assinar = sum(1 for u in testaram if status[u.id] in ("bloqueada", "vencida"))

    etapas = [
        {"nome": "Criaram conta", "qtd": cadastros, "pct": 100 if cadastros else None, "dica": ""},
        {"nome": "Confirmaram o e-mail", "qtd": len(confirmaram), "pct": _pct(len(confirmaram), cadastros),
         "dica": "Quem para aqui recebe o e-mail de cadastro incompleto."},
        {"nome": "Começaram o teste grátis", "qtd": len(testaram), "pct": _pct(len(testaram), cadastros), "dica": ""},
        {"nome": "Assinam hoje (pagando)", "qtd": len(assinam), "pct": _pct(len(assinam), cadastros), "dica": ""},
    ]
    return {
        "periodo": periodo,
        "rotulo": rotulo,
        "periodos": [(k, v[0]) for k, v in PERIODOS.items()],
        "etapas": etapas,
        "em_teste": em_teste,
        "teste_sem_assinar": sem_assinar,
        "conversao_teste": _pct(len(assinam), len(testaram)),
    }
