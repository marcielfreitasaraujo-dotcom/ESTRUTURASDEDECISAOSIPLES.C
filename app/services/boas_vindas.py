"""Primeiro acesso (passo a passo) e pedido de celular para quem já tinha conta.

Qualquer falha aqui vira "não mostrar nada": as telas seguem normais.
"""

from __future__ import annotations

import logging

from flask import session
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import CadastroInfo, TourInicial
from app.models.usuario import agora

logger = logging.getLogger("finup.boas_vindas")

CHAVE_ADIADO = "telefone_adiado"


def marcar_tour_pendente(usuario_id: int) -> None:
    try:
        with db.session.begin_nested():
            db.session.add(TourInicial(usuario_id=usuario_id))
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Falha ao marcar passo a passo usuario_id=%s", usuario_id)


def concluir_tour(usuario_id: int) -> None:
    TourInicial.query.filter(
        TourInicial.usuario_id == usuario_id, TourInicial.concluido_em.is_(None)
    ).update({"concluido_em": agora()})
    db.session.commit()


def telefone_atual(usuario_id: int) -> str | None:
    try:
        with db.session.begin_nested():
            return (
                db.session.query(CadastroInfo.telefone)
                .filter(CadastroInfo.usuario_id == usuario_id)
                .scalar()
            )
    except SQLAlchemyError:
        logger.exception("Falha ao ler telefone")
        return None


def salvar_telefone(usuario_id: int, digitos: str) -> None:
    info = db.session.get(CadastroInfo, usuario_id)
    if info is None:
        db.session.add(CadastroInfo(usuario_id=usuario_id, telefone=digitos))
    else:
        info.telefone = digitos
    db.session.commit()
    session.pop(CHAVE_ADIADO, None)


def estado(usuario) -> dict:
    """O que mostrar para este usuário agora. Nunca levanta erro."""
    vazio = {"tour": False, "pedir_telefone": False}
    if usuario is None or not getattr(usuario, "is_authenticated", False):
        return vazio
    try:
        with db.session.begin_nested():
            tour = (
                db.session.query(TourInicial.usuario_id)
                .filter(TourInicial.usuario_id == usuario.id, TourInicial.concluido_em.is_(None))
                .first()
                is not None
            )
            tem_telefone = (
                db.session.query(CadastroInfo.usuario_id)
                .filter(CadastroInfo.usuario_id == usuario.id, CadastroInfo.telefone.isnot(None))
                .first()
                is not None
            )
    except SQLAlchemyError:
        logger.exception("Falha ao consultar boas-vindas")
        return vazio
    pedir = not usuario.eh_admin and not tem_telefone and not session.get(CHAVE_ADIADO)
    return {"tour": tour, "pedir_telefone": pedir}
