"""Painel de investimentos: só lê os lançamentos do tipo investimento e as contas.

Não calcula rendimento (o FinUP não tem cotação); mostra o que foi aplicado.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func

from app.extensions import db
from app.models import Categoria, Conta, Movimentacao
from app.utils.formatters import MESES_PT, somar_meses

ZERO = Decimal("0.00")


def _base(uid: int):
    return Movimentacao.query.filter(
        Movimentacao.usuario_id == uid, Movimentacao.ativo.is_(True), Movimentacao.tipo == "investimento"
    )


def _soma(q) -> Decimal:
    return Decimal(q.with_entities(func.coalesce(func.sum(Movimentacao.valor), 0)).scalar() or 0).quantize(Decimal("0.01"))


def painel(uid: int, hoje: date | None = None) -> dict:
    from app.services.saldo import saldo_conta

    hoje = hoje or date.today()
    inicio_mes = date(hoje.year, hoje.month, 1)
    inicio_12 = somar_meses(inicio_mes, -11)
    base = _base(uid)

    total = _soma(base)
    no_ano = _soma(base.filter(Movimentacao.data >= date(hoje.year, 1, 1), Movimentacao.data <= hoje))
    no_mes = _soma(base.filter(Movimentacao.data >= inicio_mes, Movimentacao.data <= hoje))

    por_mes = {}
    for data, valor in base.filter(Movimentacao.data >= inicio_12).with_entities(Movimentacao.data, Movimentacao.valor):
        chave = (data.year, data.month)
        por_mes[chave] = por_mes.get(chave, ZERO) + Decimal(valor)
    meses = []
    for i in range(12):
        d = somar_meses(inicio_12, i)
        meses.append({"rotulo": MESES_PT[d.month][:3], "titulo": f"{MESES_PT[d.month]} de {d.year}",
                      "valor": por_mes.get((d.year, d.month), ZERO)})
    maior = max((m["valor"] for m in meses), default=ZERO)
    for m in meses:
        m["pct"] = int(m["valor"] * 100 / maior) if maior > 0 else 0
    soma_12 = sum((m["valor"] for m in meses), ZERO)
    meses_com_aporte = sum(1 for m in meses if m["valor"] > 0)

    linhas = (
        db.session.query(Categoria.nome, func.sum(Movimentacao.valor))
        .select_from(Movimentacao)
        .outerjoin(Categoria, Categoria.id == Movimentacao.categoria_id)
        .filter(Movimentacao.usuario_id == uid, Movimentacao.ativo.is_(True), Movimentacao.tipo == "investimento")
        .group_by(Categoria.nome)
        .all()
    )
    categorias = sorted(
        ({"nome": nome or "Sem categoria", "valor": Decimal(v or 0),
          "pct": int(Decimal(v or 0) * 100 / total) if total > 0 else 0} for nome, v in linhas),
        key=lambda x: x["valor"], reverse=True,
    )

    contas = [
        {"conta": c, "saldo": saldo_conta(c)}
        for c in Conta.query.filter(Conta.usuario_id == uid, Conta.ativo.is_(True),
                                    Conta.tipo.in_(("investimentos", "poupanca"))).order_by(Conta.nome)
    ]
    ultimos = base.order_by(Movimentacao.data.desc(), Movimentacao.id.desc()).limit(8).all()
    return {
        "total": total,
        "no_ano": no_ano,
        "no_mes": no_mes,
        "media_12": (soma_12 / 12).quantize(Decimal("0.01")),
        "meses_com_aporte": meses_com_aporte,
        "meses": meses,
        "categorias": categorias,
        "contas": contas,
        "saldo_contas": sum((c["saldo"] for c in contas), ZERO),
        "ultimos": ultimos,
        "ano": hoje.year,
    }
