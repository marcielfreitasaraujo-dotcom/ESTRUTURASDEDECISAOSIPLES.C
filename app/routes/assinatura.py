import json
import logging
from datetime import date

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import csrf, db
from app.models import Usuario
from app.services.pagamento_assinatura import (
    PagamentoAssinaturaErro,
    config_pagamento_frontend,
    consultar_status_cobranca,
    obter_cobranca_pix,
    pagamento_automatico_disponivel,
    processar_pagamento_cartao,
    processar_webhook_mercadopago,
    simular_pagamento_mock,
)
from app.utils.assinatura import (
    bloquear_assinatura,
    bloqueio_assinatura_ativo,
    definir_bloqueio_assinatura,
    liberar_assinatura,
    liberar_teste_gratis,
    obter_plano_assinatura,
    pode_iniciar_teste_gratis,
    resumo_financeiro_assinatura,
    salvar_plano_assinatura,
    sincronizar_vencimentos,
    status_assinatura_usuario,
    usuario_tem_acesso,
)
from app.utils.decorators import admin_obrigatorio

assinatura_bp = Blueprint("assinatura", __name__)


@assinatura_bp.route("/assinatura/bloqueado")
@login_required
def bloqueado():
    from app.services.hotmart import aplicar_pedidos_pendentes

    try:
        if aplicar_pedidos_pendentes(current_user):
            db.session.commit()
            flash("Pagamento da Hotmart confirmado. Acesso liberado.", "sucesso")
    except Exception:
        db.session.rollback()
    try:
        from app.services.kiwify import aplicar_pedidos_pendentes as aplicar_kiwify

        if aplicar_kiwify(current_user):
            db.session.commit()
            flash("Pagamento da Kiwify confirmado. Acesso liberado.", "sucesso")
    except Exception:
        db.session.rollback()
    if usuario_tem_acesso(current_user) or not bloqueio_assinatura_ativo():
        return redirect(url_for("dashboard.index"))
    plano = obter_plano_assinatura()
    pix = None
    pagamento_cfg = config_pagamento_frontend()
    from app.utils.app_android import em_app_android

    if pagamento_automatico_disponivel() and not em_app_android():
        try:
            pix = obter_cobranca_pix(current_user)
            db.session.commit()
        except PagamentoAssinaturaErro as exc:
            db.session.rollback()
            flash(str(exc), "erro")
        except Exception:
            db.session.rollback()
            pix = None
    return render_template(
        "assinatura/bloqueado.html",
        plano=plano,
        status=status_assinatura_usuario(current_user),
        pix=pix,
        pagamento_cfg=pagamento_cfg,
        pode_teste=pode_iniciar_teste_gratis(current_user),
    )


@assinatura_bp.route("/assinatura/api/status-cobranca")
@login_required
def status_cobranca():
    cobranca_id = request.args.get("cobranca_id", type=int)
    dados = consultar_status_cobranca(current_user, cobranca_id)
    return jsonify(dados)


@assinatura_bp.route("/assinatura/api/config-pagamento")
@login_required
def config_pagamento():
    return jsonify(config_pagamento_frontend())


@assinatura_bp.route("/assinatura/pagar-cartao", methods=["POST"])
@login_required
def pagar_cartao():
    if current_user.eh_admin or current_user.eh_familia:
        return jsonify({"erro": "Conta isenta."}), 400
    if usuario_tem_acesso(current_user):
        return jsonify({"redirect": url_for("dashboard.index")})
    dados = request.get_json(silent=True) or {}
    try:
        resultado = processar_pagamento_cartao(current_user, dados)
        db.session.commit()
        return jsonify(resultado)
    except PagamentoAssinaturaErro as exc:
        db.session.rollback()
        return jsonify({"erro": str(exc)}), 400
    except Exception:
        db.session.rollback()
        return jsonify({"erro": "Não foi possível processar o cartão."}), 500


@csrf.exempt
@assinatura_bp.route("/webhooks/mercadopago", methods=["POST", "GET"])
def webhook_mercadopago():
    from app.services import mercadopago as mp

    if request.method == "GET":
        return jsonify({"ok": True})

    if mp.pagamento_habilitado() and not mp.validar_assinatura_webhook(request):
        return jsonify({"erro": "assinatura inválida"}), 401

    payload = request.get_json(silent=True) or {}
    if not payload and request.args.get("topic") == "payment":
        payload = {
            "type": "payment",
            "data": {"id": request.args.get("id") or request.args.get("data.id")},
        }

    try:
        alterou = processar_webhook_mercadopago(payload)
        if alterou:
            db.session.commit()
        return jsonify({"ok": True})
    except Exception:
        db.session.rollback()
        return jsonify({"ok": False}), 500


@csrf.exempt
@assinatura_bp.route("/webhooks/hotmart", methods=["POST", "GET"])
def webhook_hotmart():
    from app.services import hotmart as ht

    if request.method == "GET":
        return jsonify({"ok": True, "provedor": "hotmart"})

    if not ht.hottok_configurado():
        return jsonify({"erro": "HOTMART_HOTTOK não configurado"}), 503
    if not ht.validar_hottok(request.headers.get("X-HOTMART-HOTTOK")):
        return jsonify({"erro": "hottok inválido"}), 401

    payload = request.get_json(silent=True) or {}
    try:
        resultado = ht.processar_webhook_hotmart(payload)
        db.session.commit()
        return jsonify({"ok": True, **resultado})
    except Exception:
        db.session.rollback()
        return jsonify({"ok": False}), 500


@csrf.exempt
@assinatura_bp.route("/webhooks/kiwify", methods=["POST", "GET"])
def webhook_kiwify():
    from app.services import kiwify as kw

    if request.method == "GET":
        return jsonify({"ok": True, "provedor": "kiwify"})

    if not kw.token_configurado():
        return jsonify({"erro": "token da Kiwify não configurado"}), 503
    corpo = request.get_data(cache=True)  # corpo cru: a assinatura é calculada sobre ele
    if not kw.assinatura_valida(corpo, request.args.get("signature")):
        return jsonify({"erro": "assinatura inválida"}), 401

    try:
        payload = json.loads(corpo.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return jsonify({"ok": False, "motivo": "json_invalido"}), 400
    try:
        resultado = kw.processar_webhook_kiwify(payload if isinstance(payload, dict) else {})
        db.session.commit()
        return jsonify({"ok": True, **resultado})
    except Exception:
        db.session.rollback()
        logging.getLogger("finup.kiwify").exception("Falha ao processar webhook da Kiwify")
        return jsonify({"ok": False}), 500


@assinatura_bp.route("/assinatura/hotmart-obrigado")
def hotmart_obrigado():
    return render_template("assinatura/hotmart_obrigado.html")


@assinatura_bp.route("/assinatura/retorno-pagamento")
@login_required
def retorno_pagamento():
    status = (request.args.get("status") or "").lower()
    if status in {"approved", "success"}:
        flash("Pagamento recebido! Liberando seu acesso…", "sucesso")
    elif status in {"pending", "in_process"}:
        flash("Pagamento em análise. O acesso será liberado assim que for confirmado.", "info")
    elif status:
        flash("Pagamento não concluído. Tente novamente ou use outra forma de pagamento.", "erro")
    return redirect(url_for("assinatura.bloqueado"))


@assinatura_bp.route("/assinatura/iniciar-teste-gratis", methods=["POST"])
@login_required
def iniciar_teste_gratis():
    """Libera acesso de teste (padrão 1 mês), uma vez por conta."""
    if current_user.eh_admin or current_user.eh_familia:
        return redirect(url_for("dashboard.index"))
    if not bloqueio_assinatura_ativo():
        return redirect(url_for("dashboard.index"))
    if usuario_tem_acesso(current_user):
        return redirect(url_for("dashboard.index"))
    try:
        liberar_teste_gratis(current_user)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
        return redirect(url_for("assinatura.bloqueado"))

    plano = obter_plano_assinatura()
    rotulo = plano["teste_rotulo"]
    expira = current_user.assinatura_expira_em
    expira_txt = expira.strftime("%d/%m/%Y às %H:%M") if expira else ""
    flash(
        f"Teste grátis de {rotulo} ativado! Acesso liberado até {expira_txt}.",
        "sucesso",
    )
    return redirect(url_for("dashboard.index"))


@assinatura_bp.route("/assinatura")
@login_required
@admin_obrigatorio
def index():
    from app.services.cadastro import telefones_por_usuario
    from app.services.hotmart import checkout_url, hottok_configurado, produto_id_configurado

    sincronizar_vencimentos()
    db.session.commit()
    membros = Usuario.query.order_by(Usuario.perfil.desc(), Usuario.nome).all()
    resumo = resumo_financeiro_assinatura(membros)
    try:
        from app.services.funil import calcular_funil

        funil = calcular_funil(request.args.get("periodo", "30"))
    except Exception:
        db.session.rollback()
        logging.getLogger(__name__).exception("Falha ao calcular o funil de clientes")
        funil = None
    return render_template(
        "assinatura/index.html",
        funil=funil,
        membros=membros,
        telefones=telefones_por_usuario(),
        bloqueio_ativo=bloqueio_assinatura_ativo(),
        resumo=resumo,
        plano=resumo["plano"],
        status_de=status_assinatura_usuario,
        hoje=date.today(),
        hotmart={
            "checkout_url": checkout_url(),
            "hottok_configurado": bool(hottok_configurado()),
            "produto_id": produto_id_configurado(),
            "webhook_url": url_for("assinatura.webhook_hotmart", _external=True),
            "obrigado_url": url_for("assinatura.hotmart_obrigado", _external=True),
        },
        kiwify=_dados_kiwify(),
    )


def _dados_kiwify() -> dict:
    from app.services import kiwify as kw

    return {
        "checkout_url": kw.checkout_url(),
        "token_configurado": bool(kw.token_configurado()),
        "produto_id": kw.produto_id_configurado(),
        "webhook_url": url_for("assinatura.webhook_kiwify", _external=True),
    }


@assinatura_bp.route("/assinatura/kiwify", methods=["POST"])
@login_required
@admin_obrigatorio
def salvar_kiwify():
    from app.services.kiwify import salvar_config_kiwify

    try:
        salvar_config_kiwify(
            checkout=request.form.get("kiwify_checkout") or "",
            token=request.form.get("kiwify_token") or "",
            produto_id=request.form.get("kiwify_produto") or "",
        )
        db.session.commit()
        flash("Kiwify atualizada. O cliente deve comprar com o mesmo e-mail da conta no FinUP.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/hotmart", methods=["POST"])
@login_required
@admin_obrigatorio
def salvar_hotmart():
    from app.services.hotmart import salvar_config_hotmart

    try:
        salvar_config_hotmart(
            checkout=request.form.get("hotmart_checkout") or "",
            hottok=request.form.get("hotmart_hottok") or "",
            produto_id=request.form.get("hotmart_produto") or "",
        )
        db.session.commit()
        flash("Hotmart atualizada. Use o mesmo e-mail da compra no FinUP.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/plano", methods=["POST"])
@login_required
@admin_obrigatorio
def salvar_plano():
    try:
        salvar_plano_assinatura(
            nome=request.form.get("plano_nome") or "",
            valor=request.form.get("plano_valor"),
            dias=request.form.get("plano_dias") or 30,
            instrucoes=request.form.get("plano_instrucoes") or "",
            pix_chave=request.form.get("pix_chave"),
            pix_nome=request.form.get("pix_nome"),
            pix_cidade=request.form.get("pix_cidade"),
            teste_ativo=(request.form.get("teste_ativo") or "") in {"1", "true", "on", "sim"},
            teste_dias=request.form.get("teste_dias") or request.form.get("teste_horas") or 30,
        )
        db.session.commit()
        flash("Valores, PIX e instruções da assinatura atualizados.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/bloqueio", methods=["POST"])
@login_required
@admin_obrigatorio
def alternar_bloqueio():
    ativo = (request.form.get("ativo") or "") in {"1", "true", "on", "sim"}
    definir_bloqueio_assinatura(ativo)
    db.session.commit()
    if ativo:
        flash("Bloqueio por assinatura ligado. Quem não for família e não tiver pago fica sem acesso.", "sucesso")
    else:
        flash("Bloqueio desligado. Todos os usuários ativos entram normalmente (emergência).", "info")
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/<int:usuario_id>/familia", methods=["POST"])
@login_required
@admin_obrigatorio
def alternar_familia(usuario_id):
    membro = db.get_or_404(Usuario, usuario_id)
    if membro.eh_admin:
        flash("O administrador não precisa ser marcado como família.", "info")
        return redirect(url_for("assinatura.index"))
    membro.eh_familia = not bool(membro.eh_familia)
    if membro.eh_familia:
        membro.assinatura_ativa = True
        membro.assinatura_vence_em = None
        flash(f"{membro.nome} marcado como família (não precisa pagar).", "sucesso")
    else:
        flash(f"{membro.nome} saiu da família. Precisa ter assinatura ativa para acessar.", "sucesso")
    db.session.commit()
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/<int:usuario_id>/pagamento", methods=["POST"])
@login_required
@admin_obrigatorio
def alternar_pagamento(usuario_id):
    membro = db.get_or_404(Usuario, usuario_id)
    if membro.eh_admin:
        flash("O administrador sempre tem acesso.", "info")
        return redirect(url_for("assinatura.index"))
    if membro.eh_familia:
        flash("Membro da família é isento — não precisa marcar pagamento.", "info")
        return redirect(url_for("assinatura.index"))

    acao = (request.form.get("acao") or "").strip()
    if acao == "bloquear" or (not acao and membro.assinatura_ativa and not membro.assinatura_vencida):
        bloquear_assinatura(membro)
        db.session.commit()
        flash(f"Assinatura de {membro.nome} bloqueada (falta de pagamento).", "sucesso")
        return redirect(url_for("assinatura.index"))

    vence_raw = (request.form.get("vence_em") or "").strip()
    vence_em = None
    if vence_raw:
        try:
            vence_em = date.fromisoformat(vence_raw)
        except ValueError:
            flash("Data de vencimento inválida.", "erro")
            return redirect(url_for("assinatura.index"))
    liberar_assinatura(membro, vence_em=vence_em)
    db.session.commit()
    flash(
        f"Assinatura de {membro.nome} liberada até {membro.assinatura_vence_em.strftime('%d/%m/%Y')}.",
        "sucesso",
    )
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/<int:usuario_id>/remover", methods=["POST"])
@login_required
@admin_obrigatorio
def remover_usuario(usuario_id):
    from app.services.usuarios import remover_usuario_completo

    membro = db.get_or_404(Usuario, usuario_id)
    if membro.id == current_user.id:
        flash("Você não pode remover a própria conta enquanto estiver logado.", "erro")
        return redirect(url_for("assinatura.index"))
    if membro.eh_admin:
        flash("Não é permitido remover administrador por aqui.", "erro")
        return redirect(url_for("assinatura.index"))

    confirmacao = (request.form.get("senha_confirmacao") or "").strip()
    if not confirmacao or not current_user.verificar_senha(confirmacao):
        flash("Senha incorreta. Remoção cancelada.", "erro")
        return redirect(url_for("assinatura.index"))

    try:
        rotulo = remover_usuario_completo(membro)
        db.session.commit()
        flash(f"Usuário {rotulo} removido permanentemente.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    except Exception:
        db.session.rollback()
        flash("Não foi possível remover o usuário. Tente novamente.", "erro")
    return redirect(url_for("assinatura.index"))


@assinatura_bp.route("/assinatura/<int:usuario_id>/confirmar-email", methods=["POST"])
@login_required
@admin_obrigatorio
def confirmar_email(usuario_id):
    membro = db.get_or_404(Usuario, usuario_id)
    if membro.eh_admin:
        flash("Admin não precisa confirmar e-mail.", "info")
        return redirect(url_for("assinatura.index"))
    membro.email_verificado = True
    membro.email_codigo_hash = None
    membro.email_codigo_expira = None
    db.session.commit()
    flash(f"E-mail de {membro.nome} confirmado manualmente.", "sucesso")
    return redirect(url_for("assinatura.index"))


# Rota interna para testes automatizados (mock PIX)
@assinatura_bp.route("/assinatura/test/simular-pagamento/<int:cobranca_id>", methods=["POST"])
@login_required
def simular_pagamento_teste(cobranca_id):
    from flask import current_app

    if not current_app.config.get("TESTING"):
        return jsonify({"erro": "indisponível"}), 404
    if simular_pagamento_mock(cobranca_id, current_user.id):
        db.session.commit()
        return jsonify({"ok": True, "status": "pago"})
    db.session.rollback()
    return jsonify({"erro": "cobrança inválida"}), 400


@assinatura_bp.route("/assinatura/cadastros-incompletos")
@login_required
@admin_obrigatorio
def cadastros_incompletos():
    from app.services.cadastro import cadastros_incompletos as listar

    linhas = listar()
    return render_template(
        "assinatura/cadastros_incompletos.html",
        linhas=linhas,
        corretos=sum(1 for x in linhas if not x["problema"] and not x["robo"]),
        sem_envio=sum(1 for x in linhas if not x["problema"] and not x["robo"] and not x["enviado_em"]),
        robos=sum(1 for x in linhas if x["robo"]),
    )


@assinatura_bp.route("/assinatura/cadastros-incompletos/remover-robos", methods=["POST"])
@login_required
@admin_obrigatorio
def remover_robos_cadastro():
    from app.services.cadastro import remover_robos

    confirmacao = (request.form.get("senha_confirmacao") or "").strip()
    if not confirmacao or not current_user.verificar_senha(confirmacao):
        flash("Senha incorreta. Remoção cancelada.", "erro")
        return redirect(url_for("assinatura.cadastros_incompletos"))
    try:
        total = remover_robos()
    except Exception:
        db.session.rollback()
        logging.getLogger(__name__).exception("Falha ao remover cadastros de robô")
        flash("Não foi possível remover agora. Tente de novo.", "erro")
        return redirect(url_for("assinatura.cadastros_incompletos"))
    flash(f"{total} cadastro(s) de robô removido(s) permanentemente.", "sucesso")
    return redirect(url_for("assinatura.cadastros_incompletos"))


@assinatura_bp.route("/assinatura/cadastros-incompletos/enviar", methods=["POST"])
@login_required
@admin_obrigatorio
def enviar_cadastros_incompletos():
    from app.services.cadastro import enviar_ajuda_cadastro

    ids = request.form.getlist("usuario_id")
    if not ids:
        flash("Marque pelo menos uma pessoa para enviar o e-mail.", "info")
        return redirect(url_for("assinatura.cadastros_incompletos"))
    enviados, restantes = enviar_ajuda_cadastro(ids)
    if enviados:
        flash(f"E-mail de ajuda enviado para {enviados} pessoa(s).", "sucesso")
    else:
        flash("Nenhum e-mail saiu. Confira a lista e o log do servidor.", "erro")
    if restantes:
        flash(f"Faltam {restantes}: para não travar a página, o envio vai em partes. Clique em enviar de novo.", "info")
    return redirect(url_for("assinatura.cadastros_incompletos"))
