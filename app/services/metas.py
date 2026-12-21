"""Metas de economia: progresso, quanto falta e quanto guardar por mês."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_UP

from app.models.meta import MetaEconomia

ZERO = Decimal("0.00")


def _meses_ate(hoje: date, prazo: date) -> int:
    meses = (prazo.year - hoje.year) * 12 + (prazo.month - hoje.month)
    if prazo.day >= hoje.day:
        meses += 1
    return max(meses, 1)


def progresso(meta: MetaEconomia, hoje: date | None = None) -> dict:
    from app.services.saldo import saldo_conta

    hoje = hoje or date.today()
    vinculada = meta.conta is not None and meta.conta.ativo
    guardado = saldo_conta(meta.conta) if vinculada else (meta.guardado or ZERO)
    guardado = max(Decimal(guardado), ZERO)
    alvo = Decimal(meta.valor_alvo or 0)
    falta = max(alvo - guardado, ZERO)
    pct = min(int(guardado * 100 / alvo), 100) if alvo > 0 else 0
    por_mes = None
    atrasada = False
    if meta.prazo and falta > 0:
        if meta.prazo < hoje:
            atrasada = True
        else:
            por_mes = (falta / _meses_ate(hoje, meta.prazo)).quantize(Decimal("0.01"), rounding=ROUND_UP)
    return {
        "meta": meta,
        "guardado": guardado.quantize(Decimal("0.01")),
        "falta": falta.quantize(Decimal("0.01")),
        "pct": pct,
        "concluida": alvo > 0 and falta == 0,
        "por_mes": por_mes,
        "atrasada": atrasada,
        "vinculada": vinculada,
    }


def metas_da_casa(uid: int) -> list[dict]:
    metas = MetaEconomia.query.filter_by(usuario_id=uid, ativo=True).order_by(MetaEconomia.prazo.is_(None), MetaEconomia.prazo, MetaEconomia.id).all()
    return [progresso(m) for m in metas]


def resumo_inicio(uid: int) -> list[dict]:
    """Para o card do Início. Nunca derruba a página: em erro, devolve []."""
    from app.extensions import db

    try:
        with db.session.begin_nested():
            itens = metas_da_casa(uid)
    except Exception:
        return []
    abertas = [i for i in itens if not i["concluida"]]
    return (abertas + [i for i in itens if i["concluida"]])[:3]
