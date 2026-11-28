"""Telefone do cadastro e lembrete automático para quem não confirmou o e-mail.

Nada aqui pode derrubar o cadastro ou o login: toda falha é registrada no log
e o fluxo principal segue.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import timedelta
from html import escape

from flask import current_app
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import CadastroInfo, Usuario
from app.models.usuario import agora

logger = logging.getLogger("finup.cadastro")

LEMBRETE_APOS = timedelta(hours=2)
LEMBRETE_JANELA = timedelta(days=7)  # cadastros mais antigos não recebem
VARREDURA_INTERVALO_S = 10 * 60
LOTE = 20
WHATSAPP = "(99) 99167-7463"
WHATSAPP_LINK = "https://wa.me/5599991677463"
MSG_TELEFONE = "Informe um celular válido com DDD, por exemplo (99) 99999-9999."

_ultima_varredura = 0.0
_trava = threading.Lock()


def normalizar_telefone(valor: str | None) -> str:
    """Devolve só os dígitos (DDD + número). ValueError se não for um telefone do Brasil."""
    digitos = re.sub(r"\D", "", valor or "")
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11) or digitos[0] == "0" or digitos[1] == "0":
        raise ValueError(MSG_TELEFONE)
    if len(digitos) == 11 and digitos[2] != "9":
        raise ValueError(MSG_TELEFONE)
    return digitos


def formatar_telefone(digitos: str | None) -> str:
    d = digitos or ""
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return d


def salvar_cadastro_info(usuario_id: int, telefone: str) -> bool:
    try:
        with db.session.begin_nested():
            db.session.add(CadastroInfo(usuario_id=usuario_id, telefone=telefone))
        db.session.commit()
        return True
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Falha ao salvar telefone do cadastro usuario_id=%s", usuario_id)
        return False


def telefones_por_usuario() -> dict[int, str]:
    try:
        with db.session.begin_nested():
            linhas = db.session.query(CadastroInfo.usuario_id, CadastroInfo.telefone).all()
        return {uid: formatar_telefone(tel) for uid, tel in linhas if tel}
    except SQLAlchemyError:
        logger.exception("Falha ao ler telefones")
        return {}


# ---------------------------------------------------------------- lembrete


SITE_PADRAO = "https://finup.araujooficial.com.br"


def _url(caminho: str) -> str:
    """Link absoluto. Roda fora de uma requisição, então nunca usa endereço local em produção."""
    base = (current_app.config.get("SERVER_URL") or "").rstrip("/")
    local = not base or "127.0.0.1" in base or "localhost" in base
    if local and not (current_app.debug or current_app.testing):
        base = SITE_PADRAO
    return f"{base}{caminho}"


def montar_lembrete(usuario: Usuario, codigo: str, link: str) -> tuple[str, str, str]:
    assunto = "Seu cadastro no FinUP ficou incompleto. Podemos ajudar?"
    nome = (usuario.nome or "").strip().split(" ")[0]
    saudacao = f"Olá, {nome}!" if nome else "Olá!"
    entrar = _url("/login")
    motivos = [
        "O código de confirmação enviado por e-mail pode ter ido para a caixa de spam ou lixo eletrônico.",
        "O processo de cadastro pode ter sido interrompido antes da conclusão.",
        "Alguma dificuldade pode ter impedido a confirmação do seu e-mail.",
    ]
    recursos = [
        "Organizar suas receitas e despesas.",
        "Acompanhar suas contas e movimentações.",
        "Controlar cartões, parcelas e faturas.",
        "Planejar seu orçamento.",
        "Acompanhar seus investimentos.",
        "Visualizar relatórios e acompanhar sua vida financeira.",
    ]
    texto = "\n".join(
        [
            saudacao,
            "",
            "Percebemos que você iniciou seu cadastro no FinUP, mas talvez não tenha conseguido "
            "concluir todas as etapas para acessar sua conta.",
            "",
            "Isso pode acontecer por alguns motivos, como:",
            *[f"- {m}" for m in motivos],
            "",
            "Mas não se preocupe! Estamos entrando em contato para ajudar você a concluir seu "
            "cadastro e começar a aproveitar todos os recursos do FinUP.",
            "",
            "O próximo passo é simples: confirme seu e-mail pelo link abaixo.",
            link,
            "",
            f"Se preferir, entre no FinUP e digite este código: {codigo}",
            "O botão vale por 48 horas e o código por 30 minutos. Se expirar, use Reenviar código e link no FinUP.",
            f"Entrar: {entrar}",
            "",
            "Com o FinUP, você pode:",
            *[f"- {r}" for r in recursos],
            "",
            f"Caso tenha dificuldades, fale com a gente pelo WhatsApp {WHATSAPP} ({WHATSAPP_LINK}).",
            "",
            "Será um prazer ter você com a gente!",
            "",
            "Atenciosamente,",
            "Equipe FinUP",
            "Sua vida financeira mais organizada.",
            "",
            "Se não foi você que iniciou este cadastro, ignore este e-mail.",
        ]
    )
    lista = lambda itens: "".join(f"<li>{escape(i)}</li>" for i in itens)  # noqa: E731
    html = f"""
<div style="font-family:Arial,Helvetica,sans-serif;color:#1f2937;line-height:1.55;max-width:560px">
  <p>{escape(saudacao)}</p>
  <p>Percebemos que você iniciou seu cadastro no <strong>FinUP</strong>, mas talvez não tenha
  conseguido concluir todas as etapas para acessar sua conta.</p>
  <p>Isso pode acontecer por alguns motivos, como:</p>
  <ul>{lista(motivos)}</ul>
  <p>Mas não se preocupe! Estamos entrando em contato para ajudar você a concluir seu cadastro
  e começar a aproveitar todos os recursos do FinUP.</p>
  <p><strong>O próximo passo é simples:</strong> confirme seu e-mail no botão abaixo.</p>
  <p><a href="{escape(link)}" style="display:inline-block;background:#0f766e;color:#ffffff;text-decoration:none;
     padding:12px 22px;border-radius:8px;font-weight:bold">Concluir meu cadastro</a></p>
  <p>Se preferir, <a href="{escape(entrar)}">entre no FinUP</a> e digite este código:</p>
  <p style="font-size:26px;letter-spacing:6px;font-weight:bold;margin:4px 0 4px">{escape(codigo)}</p>
  <p style="color:#6b7280;font-size:13px;margin:0 0 16px">O botão vale por 48 horas e o código por 30 minutos.
  Se expirar, use <em>Reenviar código e link</em> no FinUP.</p>
  <p><strong>Com o FinUP, você pode:</strong></p>
  <ul>{lista(recursos)}</ul>
  <p>Caso tenha dificuldades, fale com a gente pelo
  <a href="{WHATSAPP_LINK}">WhatsApp {WHATSAPP}</a>.</p>
  <p>Será um prazer ter você com a gente!</p>
  <p>Atenciosamente,<br><strong>Equipe FinUP</strong><br>Sua vida financeira mais organizada.</p>
  <p style="color:#6b7280;font-size:12px">Se não foi você que iniciou este cadastro, ignore este e-mail.</p>
</div>"""
    return assunto, texto, html


def _pendentes(momento):
    return (
        db.session.query(Usuario)
        .join(CadastroInfo, CadastroInfo.usuario_id == Usuario.id)
        .filter(
            CadastroInfo.lembrete_enviado_em.is_(None),
            Usuario.email_verificado.is_(False),
            Usuario.ativo.is_(True),
            Usuario.perfil != "admin",
            Usuario.criado_em <= momento - LEMBRETE_APOS,
            Usuario.criado_em >= momento - LEMBRETE_JANELA,
        )
        .order_by(Usuario.criado_em)
        .limit(LOTE)
        .all()
    )


def processar_lembretes(momento=None) -> int:
    """Envia o lembrete a quem ainda não confirmou. Devolve quantos saíram."""
    from app.services.auth_email import gerar_codigo_verificacao
    from app.services.email import enviar_email
    from app.utils.tokens import gerar_token_verificacao

    momento = momento or agora()
    enviados = 0
    for usuario in _pendentes(momento):
        if not usuario.eh_email:
            continue
        # Marca antes de enviar: dois processos nunca mandam o mesmo lembrete.
        marcado = db.session.execute(
            update(CadastroInfo)
            .where(CadastroInfo.usuario_id == usuario.id, CadastroInfo.lembrete_enviado_em.is_(None))
            .values(lembrete_enviado_em=momento)
        ).rowcount
        db.session.commit()
        if marcado != 1:
            continue
        try:
            codigo = gerar_codigo_verificacao(usuario)
            db.session.commit()
            link = _url(f"/verificar-email/{gerar_token_verificacao(usuario.id)}")
            assunto, texto, html = montar_lembrete(usuario, codigo, link)
            if enviar_email(para=usuario.username, assunto=assunto, texto=texto, html=html):
                enviados += 1
                logger.info("Lembrete de cadastro enviado usuario_id=%s", usuario.id)
        except Exception:
            db.session.rollback()
            logger.exception("Falha ao enviar lembrete de cadastro usuario_id=%s", usuario.id)
    return enviados


def _varrer(app) -> None:
    with app.app_context():
        try:
            processar_lembretes()
        except Exception:
            logger.exception("Falha na varredura de lembretes de cadastro")
        finally:
            db.session.remove()


def agendar_varredura() -> None:
    """Chamado nas requisições: no máximo uma varredura a cada 10 min por processo, em segundo plano."""
    global _ultima_varredura
    app = current_app._get_current_object()
    if app.testing or not app.config.get("LEMBRETE_CADASTRO_ATIVO", True):
        return
    agora_s = time.monotonic()
    if agora_s - _ultima_varredura < VARREDURA_INTERVALO_S:
        return
    with _trava:
        if agora_s - _ultima_varredura < VARREDURA_INTERVALO_S:
            return
        _ultima_varredura = agora_s
    threading.Thread(target=_varrer, args=(app,), daemon=True, name="lembrete-cadastro").start()


# ------------------------------------------- envio manual (administrador)

_EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9\-]+(\.[a-z0-9\-]+)*\.[a-z]{2,}$")
_DOMINIOS_ERRADOS = {
    "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gmail.cm": "gmail.com", "gmial.com": "gmail.com",
    "gmai.com": "gmail.com", "gamil.com": "gmail.com", "gmal.com": "gmail.com", "gnail.com": "gmail.com",
    "gmail.com.br": "gmail.com", "hotmail.co": "hotmail.com", "hotmail.con": "hotmail.com",
    "hotmial.com": "hotmail.com", "hotmal.com": "hotmail.com", "hotmai.com": "hotmail.com",
    "outlok.com": "outlook.com", "outlook.con": "outlook.com", "yahoo.con": "yahoo.com",
    "yaho.com": "yahoo.com", "yahoo.com.b": "yahoo.com.br", "icloud.con": "icloud.com",
}


def avaliar_email(endereco: str | None) -> str | None:
    """None se o e-mail parece correto; senão, o motivo para não enviar."""
    e = (endereco or "").strip().lower()
    if not _EMAIL_RE.match(e) or ".." in e:
        return "endereço inválido"
    dominio = e.rsplit("@", 1)[1]
    if dominio in _DOMINIOS_ERRADOS:
        return f"provável erro de digitação (seria {_DOMINIOS_ERRADOS[dominio]}?)"
    if dominio.endswith(("exemplo.com", "example.com", "teste.com", "test.com")):
        return "endereço de teste"
    return None


_NOME_ROBO = re.compile(r"^[a-z]{8,}$")


def _nome_aleatorio(nome: str) -> bool:
    """Letras sorteadas: muitas consoantes seguidas, poucas vogais ou letras raras demais."""
    if not _NOME_ROBO.match(nome):
        return False
    consoantes = max((len(t) for t in re.findall(r"[^aeiou]+", nome)), default=0)
    vogais = sum(c in "aeiou" for c in nome) / len(nome)
    raras = sum(c in "kwyxzjq" for c in nome)
    return consoantes >= 4 or vogais < 0.3 or (len(nome) == 10 and raras >= 2)


def provavel_robo(usuario: Usuario, telefone: str | None) -> bool:
    """Padrão dos cadastros automáticos: nome de letras aleatórias, sem espaço, sem celular."""
    return not telefone and _nome_aleatorio((usuario.nome or "").strip())


def _filtro_incompletos(consulta):
    return consulta.filter(
        Usuario.email_verificado.is_(False),
        Usuario.ativo.is_(True),
        Usuario.perfil != "admin",
    )


def cadastros_incompletos() -> list[dict]:
    """Quem criou conta e não confirmou o e-mail, do mais recente ao mais antigo. Nunca quebra a página."""
    try:
        with db.session.begin_nested():
            linhas = (
                _filtro_incompletos(
                    db.session.query(Usuario, CadastroInfo).outerjoin(
                        CadastroInfo, CadastroInfo.usuario_id == Usuario.id
                    )
                )
                .order_by(Usuario.criado_em.desc())
                .all()
            )
    except SQLAlchemyError:
        logger.exception("Falha ao listar cadastros incompletos")
        return []
    return [
        {
            "usuario": u,
            "telefone": formatar_telefone(info.telefone) if info else "",
            "enviado_em": info.lembrete_enviado_em if info else None,
            "problema": avaliar_email(u.username),
            "robo": provavel_robo(u, info.telefone if info else None),
        }
        for u, info in linhas
    ]


def _marcar_enviado(usuario_id: int, momento) -> None:
    with db.session.begin_nested():
        info = db.session.get(CadastroInfo, usuario_id)
        if info is None:
            db.session.add(CadastroInfo(usuario_id=usuario_id, lembrete_enviado_em=momento))
        else:
            info.lembrete_enviado_em = momento


def remover_robos() -> int:
    """Remove de vez os cadastros incompletos com padrão de robô (nunca confirmaram e-mail). Devolve quantos."""
    from app.services.usuarios import remover_usuario_completo

    removidos = []
    for x in cadastros_incompletos():
        u = x["usuario"]
        if not x["robo"] or u.eh_admin or u.email_verificado:
            continue
        uid = u.id
        remover_usuario_completo(u)
        db.session.commit()
        removidos.append(uid)
    if removidos:
        logger.warning("Cadastros de robô removidos: %s", removidos)
    return len(removidos)


LIMITE_ENVIO_MANUAL = 25  # por clique, para a página responder rápido


def enviar_ajuda_cadastro(ids) -> tuple[int, int]:
    """Envia o e-mail de ajuda aos escolhidos pelo administrador.

    Confere de novo cada pessoa no banco: só sai para quem ainda não confirmou
    e tem e-mail correto. Devolve (enviados, que ficaram para o próximo clique).
    """
    from app.services.auth_email import gerar_codigo_verificacao
    from app.services.email import enviar_email
    from app.utils.tokens import gerar_token_verificacao

    ids = {int(i) for i in ids or [] if str(i).strip().isdigit()}
    if not ids:
        return 0, 0
    escolhidos = _filtro_incompletos(Usuario.query.filter(Usuario.id.in_(ids))).order_by(Usuario.id).all()
    enviados = 0
    for usuario in escolhidos[:LIMITE_ENVIO_MANUAL]:
        if avaliar_email(usuario.username):
            continue
        info = db.session.get(CadastroInfo, usuario.id)
        if provavel_robo(usuario, info.telefone if info else None):
            continue
        try:
            codigo = gerar_codigo_verificacao(usuario)
            db.session.commit()
            link = _url(f"/verificar-email/{gerar_token_verificacao(usuario.id)}")
            assunto, texto, html = montar_lembrete(usuario, codigo, link)
            if enviar_email(para=usuario.username, assunto=assunto, texto=texto, html=html):
                _marcar_enviado(usuario.id, agora())
                db.session.commit()
                enviados += 1
                logger.info("E-mail de ajuda ao cadastro enviado usuario_id=%s", usuario.id)
        except Exception:
            db.session.rollback()
            logger.exception("Falha no e-mail de ajuda ao cadastro usuario_id=%s", usuario.id)
    return enviados, max(0, len(escolhidos) - LIMITE_ENVIO_MANUAL)
