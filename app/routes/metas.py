from datetime import date
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.extensions import db
from app.models import Conta
from app.models.meta import MetaEconomia
from app.services.auditoria import registrar
from app.services.metas import metas_da_casa
from app.utils.casa import id_casa
from app.utils.formatters import parse_data, parse_moeda

metas_bp = Blueprint("metas", __name__)

LIMITE_METAS = 30


def _contas():
    return Conta.query.filter_by(usuario_id=id_casa(), ativo=True).order_by(Conta.nome).all()


def _obter(meta_id: int) -> MetaEconomia:
    meta = db.session.get(MetaEconomia, meta_id)
    if meta is None or meta.usuario_id != id_casa() or not meta.ativo:
        abort(404)
    return meta


def _aplicar(meta: MetaEconomia, form) -> None:
    nome = (form.get("nome") or "").strip()[:80]
    if not nome:
        raise ValueError("Dê um nome para a meta.")
    alvo = parse_moeda(form.get("valor_alvo"))
    if alvo is None or alvo <= 0:
        raise ValueError("Informe quanto quer juntar (valor maior que zero).")
    if alvo >= Decimal("100000000000"):
        raise ValueError("Valor da meta grande demais.")
    meta.nome = nome
    meta.valor_alvo = alvo
    prazo = (form.get("prazo") or "").strip()
    meta.prazo = parse_data(prazo, padrao=date.min) if prazo else None
    if meta.prazo == date.min:
        raise ValueError("Data do prazo inválida.")
    conta_id = form.get("conta_id") or ""
    conta = next((c for c in _contas() if str(c.id) == conta_id), None)
    meta.conta_id = conta.id if conta else None


@metas_bp.route("/metas")
@login_required
def index():
    return render_template("metas/index.html", itens=metas_da_casa(id_casa()), contas=_contas())


@metas_bp.route("/metas/nova", methods=["POST"])
@login_required
def nova():
    if MetaEconomia.query.filter_by(usuario_id=id_casa(), ativo=True).count() >= LIMITE_METAS:
        flash(f"Limite de {LIMITE_METAS} metas atingido.", "erro")
        return redirect(url_for("metas.index"))
    meta = MetaEconomia(usuario_id=id_casa(), guardado=Decimal("0.00"), ativo=True)
    try:
        _aplicar(meta, request.form)
        inicial = parse_moeda(request.form.get("guardado")) if request.form.get("guardado") else None
        if inicial and inicial > 0 and not meta.conta_id:
            meta.guardado = inicial
        db.session.add(meta)
        db.session.flush()
        registrar("criar", "meta", meta.id, meta.nome)
        db.session.commit()
        flash("Meta criada.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    return redirect(url_for("metas.index"))


@metas_bp.route("/metas/<int:meta_id>/editar", methods=["POST"])
@login_required
def editar(meta_id):
    meta = _obter(meta_id)
    try:
        _aplicar(meta, request.form)
        registrar("editar", "meta", meta.id, meta.nome)
        db.session.commit()
        flash("Meta atualizada.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    return redirect(url_for("metas.index"))


@metas_bp.route("/metas/<int:meta_id>/guardar", methods=["POST"])
@login_required
def guardar(meta_id):
    meta = _obter(meta_id)
    if meta.conta_id:
        flash("Esta meta acompanha o saldo da conta vinculada; lance o valor na conta.", "erro")
        return redirect(url_for("metas.index"))
    valor = parse_moeda(request.form.get("valor"))
    if valor is None or valor <= 0 or valor >= Decimal("100000000000"):
        flash("Informe um valor maior que zero.", "erro")
        return redirect(url_for("metas.index"))
    if request.form.get("acao") == "retirar":
        meta.guardado = max((meta.guardado or 0) - valor, Decimal("0.00"))
        texto = "Valor retirado da meta."
    else:
        meta.guardado = (meta.guardado or 0) + valor
        texto = "Valor guardado na meta."
    registrar("guardar", "meta", meta.id, f"{request.form.get('acao') or 'guardar'} {valor}")
    db.session.commit()
    flash(texto, "sucesso")
    return redirect(url_for("metas.index"))


@metas_bp.route("/metas/<int:meta_id>/excluir", methods=["POST"])
@login_required
def excluir(meta_id):
    meta = _obter(meta_id)
    meta.ativo = False
    registrar("excluir", "meta", meta.id, meta.nome)
    db.session.commit()
    flash("Meta excluída. Seus lançamentos e contas não mudam.", "sucesso")
    return redirect(url_for("metas.index"))
