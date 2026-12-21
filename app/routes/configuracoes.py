import logging

from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import FotoPerfil, Usuario
from app.services.backup import criar_backup
from app.services.boas_vindas import CHAVE_ADIADO, concluir_tour, salvar_telefone, telefone_atual
from app.services.cadastro import formatar_telefone, normalizar_telefone
from app.services.foto_perfil import remover_foto, salvar_foto
from app.services.seed import criar_membro_familia, inserir_dados_demo, zerar_dados_financeiros
from app.utils.decorators import admin_obrigatorio

logger = logging.getLogger("finup.configuracoes")

configuracoes_bp = Blueprint("configuracoes", __name__)


@configuracoes_bp.route("/configuracoes")
@login_required
def index():
    membros = []
    if current_user.eh_admin:
        membros = Usuario.query.order_by(Usuario.perfil.desc(), Usuario.nome).all()
    from app.services.avisos import recebe_vencimentos

    telefone = formatar_telefone(telefone_atual(current_user.id))
    return render_template("configuracoes/index.html", membros=membros, telefone=telefone,
                           recebe_vencimentos=recebe_vencimentos(current_user.id))


@configuracoes_bp.route("/configuracoes/perfil", methods=["POST"])
@login_required
def perfil():
    nome = (request.form.get("nome") or "").strip()
    if not nome:
        flash("Informe seu nome.", "erro")
        return redirect(url_for("configuracoes.index"))
    current_user.nome = nome[:120]
    db.session.commit()
    flash("Perfil atualizado.", "sucesso")
    return redirect(url_for("configuracoes.index"))


def _voltar():
    destino = request.form.get("next") or ""
    if not destino.startswith("/") or destino.startswith("//") or "\\" in destino:
        destino = url_for("configuracoes.index")
    return redirect(destino)


@configuracoes_bp.route("/configuracoes/telefone", methods=["POST"])
@login_required
def telefone():
    try:
        digitos = normalizar_telefone(request.form.get("telefone"))
    except ValueError as exc:
        flash(str(exc), "erro")
        return _voltar()
    try:
        salvar_telefone(current_user.id, digitos)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Falha ao salvar telefone")
        flash("Não foi possível salvar o celular agora. Tente de novo.", "erro")
        return _voltar()
    flash("Celular salvo. Obrigado!", "sucesso")
    return _voltar()


@configuracoes_bp.route("/configuracoes/telefone/adiar", methods=["POST"])
@login_required
def telefone_adiar():
    session[CHAVE_ADIADO] = True
    return _voltar()


@configuracoes_bp.route("/boas-vindas/concluir", methods=["POST"])
@login_required
def tour_concluir():
    try:
        concluir_tour(current_user.id)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Falha ao concluir passo a passo")
    return "", 204


@configuracoes_bp.route("/configuracoes/foto", methods=["POST"])
@login_required
def foto():
    arquivo = request.files.get("foto")
    if not arquivo or not arquivo.filename:
        flash("Escolha uma foto.", "erro")
        return redirect(url_for("configuracoes.index"))
    try:
        salvar_foto(current_user.id, arquivo)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Falha ao salvar foto de perfil")
        flash("Não foi possível salvar a foto agora. Tente de novo.", "erro")
    else:
        flash("Foto de perfil atualizada.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/foto/remover", methods=["POST"])
@login_required
def foto_remover():
    remover_foto(current_user.id)
    db.session.commit()
    flash("Foto de perfil removida.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/foto/imagem")
@login_required
def foto_imagem():
    """Só a foto de quem está logado: não há como pedir a de outra pessoa."""
    registro = db.session.get(FotoPerfil, current_user.id)
    if registro is None:
        abort(404)
    resp = make_response(registro.dados)
    resp.headers["Content-Type"] = "image/jpeg"
    resp.headers["Cache-Control"] = "private, no-cache"
    resp.set_etag(registro.versao)
    return resp.make_conditional(request)


@configuracoes_bp.route("/configuracoes/senha", methods=["POST"])
@login_required
def senha():
    atual = request.form.get("senha_atual") or ""
    nova = request.form.get("senha_nova") or ""
    confirma = request.form.get("senha_confirma") or ""
    if not current_user.verificar_senha(atual):
        flash("Senha atual incorreta.", "erro")
        return redirect(url_for("configuracoes.index"))
    if len(nova) < 6:
        flash("A nova senha deve ter pelo menos 6 caracteres.", "erro")
        return redirect(url_for("configuracoes.index"))
    if nova != confirma:
        flash("A confirmação não confere.", "erro")
        return redirect(url_for("configuracoes.index"))
    current_user.definir_senha(nova)
    db.session.commit()
    flash("Senha alterada.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/tema", methods=["POST"])
@login_required
def tema():
    escolhido = request.form.get("tema")
    if escolhido not in ("claro", "escuro"):
        escolhido = "claro"
    current_user.tema = escolhido
    db.session.commit()
    flash("Tema atualizado.", "sucesso")
    return redirect(request.form.get("next") or url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/demo", methods=["POST"])
@login_required
def demo():
    if not current_user.eh_admin:
        flash("Apenas o administrador pode carregar dados de demonstração.", "erro")
        return redirect(url_for("configuracoes.index"))
    ok = inserir_dados_demo(current_user)
    if ok:
        flash("Dados de demonstração inseridos. Confira o dashboard.", "sucesso")
    else:
        flash("Os dados de demonstração já haviam sido carregados.", "info")
    return redirect(url_for("dashboard.index"))


@configuracoes_bp.route("/configuracoes/backup", methods=["POST"])
@login_required
@admin_obrigatorio
def backup():
    pasta = criar_backup()
    flash(f"Backup criado em {pasta}. O banco atual não foi apagado.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/familia", methods=["POST"])
@login_required
@admin_obrigatorio
def familia_nova():
    try:
        membro = criar_membro_familia(
            nome=request.form.get("nome") or "",
            username=request.form.get("username") or "",
            senha=request.form.get("senha") or "",
            perfil=request.form.get("perfil") or "usuario",
            ver_familia=False,
            eh_familia=(request.form.get("eh_familia") or "") in {"1", "true", "on", "sim"},
            assinatura_ativa=(request.form.get("assinatura_ativa") or "") in {"1", "true", "on", "sim"},
        )
        db.session.commit()
        flash(f"Conta de {membro.nome} criada. Já pode entrar com o usuário {membro.username}.", "sucesso")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "erro")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/familia/<int:usuario_id>/senha", methods=["POST"])
@login_required
@admin_obrigatorio
def familia_senha(usuario_id):
    membro = db.get_or_404(Usuario, usuario_id)
    nova = request.form.get("senha_nova") or ""
    if len(nova) < 6:
        flash("A senha deve ter pelo menos 6 caracteres.", "erro")
        return redirect(url_for("configuracoes.index"))
    membro.definir_senha(nova)
    db.session.commit()
    flash(f"Senha de {membro.nome} atualizada.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/familia/<int:usuario_id>/ativo", methods=["POST"])
@login_required
@admin_obrigatorio
def familia_ativo(usuario_id):
    membro = db.get_or_404(Usuario, usuario_id)
    if membro.id == current_user.id:
        flash("Você não pode desativar a própria conta.", "erro")
        return redirect(url_for("configuracoes.index"))
    if membro.eh_admin and membro.ativo:
        outros = Usuario.query.filter(
            Usuario.perfil == "admin",
            Usuario.ativo.is_(True),
            Usuario.id != membro.id,
        ).count()
        if outros == 0:
            flash("Precisa ficar pelo menos um administrador ativo.", "erro")
            return redirect(url_for("configuracoes.index"))
    membro.ativo = not membro.ativo
    db.session.commit()
    estado = "ativada" if membro.ativo else "desativada"
    flash(f"Conta de {membro.nome} {estado}.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/configuracoes/zerar", methods=["POST"])
@login_required
@admin_obrigatorio
def zerar():
    if (request.form.get("confirmacao") or "").strip().upper() != "ZERAR":
        flash("Para começar do zero, digite ZERAR no campo de confirmação.", "erro")
        return redirect(url_for("configuracoes.index"))
    zerar_dados_financeiros()
    db.session.commit()
    flash("Tudo zerado. Contas em R$ 0,00, sem lançamentos. Os logins da família foram mantidos.", "sucesso")
    return redirect(url_for("dashboard.index"))


@configuracoes_bp.route("/configuracoes/avisos", methods=["POST"])
@login_required
def avisos():
    from app.services.avisos import definir_recebe_vencimentos

    recebe = request.form.get("vencimentos_email") == "1"
    try:
        definir_recebe_vencimentos(current_user.id, recebe)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Falha ao salvar preferência de avisos")
        flash("Não foi possível salvar agora. Tente de novo.", "erro")
        return redirect(url_for("configuracoes.index"))
    flash("E-mail de vencimentos ligado." if recebe else "E-mail de vencimentos desligado.", "sucesso")
    return redirect(url_for("configuracoes.index"))


@configuracoes_bp.route("/avisos/desligar/<token>", methods=["GET", "POST"])
def desligar_avisos(token):
    """Link do rodapé do e-mail. GET só mostra a página (leitores de e-mail abrem links sozinhos)."""
    from app.services.avisos import definir_recebe_vencimentos, ler_token_desligar

    uid = ler_token_desligar(token)
    usuario = db.session.get(Usuario, uid) if uid else None
    if usuario is None:
        return render_template("configuracoes/desligar_avisos.html", invalido=True, feito=False), 404
    feito = False
    if request.method == "POST":
        try:
            definir_recebe_vencimentos(usuario.id, False)
            feito = True
        except SQLAlchemyError:
            db.session.rollback()
            logger.exception("Falha ao desligar avisos pelo link")
    return render_template("configuracoes/desligar_avisos.html", invalido=False, feito=feito)


# ------------------------------------------------------- excluir a conta

CONFIRMACAO_EXCLUIR = "EXCLUIR"


@configuracoes_bp.route("/excluir-conta")
def excluir_conta_info():
    """Página pública (exigida pela Google Play) explicando como excluir a conta."""
    return render_template("configuracoes/excluir_conta_info.html")


@configuracoes_bp.route("/configuracoes/excluir-conta", methods=["GET", "POST"])
@login_required
def excluir_conta():
    from flask_login import logout_user

    from app.services.email import enviar_email
    from app.services.usuarios import remover_usuario_completo
    from app.utils import limite

    if current_user.eh_admin:
        flash("A conta de administrador não pode ser excluída por aqui.", "erro")
        return redirect(url_for("configuracoes.index"))
    if request.method == "GET":
        return render_template("configuracoes/excluir_conta.html", confirmacao=CONFIRMACAO_EXCLUIR)

    chave = str(current_user.id)
    if limite.bloqueado("excluir-conta", chave):
        flash("Muitas tentativas. Espere alguns minutos e tente de novo.", "erro")
        return redirect(url_for("configuracoes.excluir_conta"))
    if (request.form.get("confirmacao") or "").strip().upper() != CONFIRMACAO_EXCLUIR:
        flash(f"Digite {CONFIRMACAO_EXCLUIR} para confirmar.", "erro")
        return redirect(url_for("configuracoes.excluir_conta"))
    if not current_user.verificar_senha(request.form.get("senha") or ""):
        limite.registrar_falha("excluir-conta", chave)
        flash("Senha incorreta.", "erro")
        return redirect(url_for("configuracoes.excluir_conta"))

    usuario = db.session.get(Usuario, current_user.id)
    email = usuario.username if "@" in (usuario.username or "") else None
    nome = (usuario.nome or "").split(" ")[0]
    uid = usuario.id
    try:
        remover_usuario_completo(usuario)
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Falha ao excluir a conta %s a pedido do próprio usuário", uid)
        flash("Não foi possível excluir agora. Tente de novo ou fale com a gente pelo WhatsApp (99) 99167-7463.", "erro")
        return redirect(url_for("configuracoes.excluir_conta"))
    logger.info("Conta %s excluída a pedido do próprio usuário", uid)
    logout_user()
    session.clear()
    if email:
        try:
            enviar_email(
                para=email,
                assunto="Sua conta no FinUP foi excluída",
                texto=(f"Olá{', ' + nome if nome else ''}.\n\nSua conta no FinUP e os dados dela foram excluídos, "
                       "como você pediu. Se você tinha assinatura, a exclusão da conta não cancela cobranças: "
                       "fale com a gente pelo WhatsApp (99) 99167-7463 se precisar de ajuda.\n\nEquipe FinUP"),
            )
        except Exception:
            logger.exception("Falha ao enviar o e-mail de conta excluída")
    flash("Sua conta e os dados dela foram excluídos.", "sucesso")
    return redirect(url_for("auth.login"))
