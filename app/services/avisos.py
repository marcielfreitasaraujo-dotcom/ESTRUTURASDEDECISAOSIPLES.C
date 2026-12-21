"""Avisos automáticos por e-mail: fim do teste grátis e vencimentos do dia.

Roda em segundo plano, no máximo a cada 10 minutos por processo, puxado pelas
requisições (mesmo padrão do lembrete de cadastro). Cada aviso é registrado em
`avisos_enviados` antes de sair; a chave única impede envio duplicado.
Nada aqui pode derrubar uma página: toda falha vai para o log.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta
from html import escape

from flask import current_app
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import AvisoEnviado, Usuario
from app.models.usuario import agora

logger = logging.getLogger("finup.avisos")

INTERVALO_S = 10 * 60
LOTE = 30
WHATSAPP = "(99) 99167-7463"
WHATSAPP_LINK = "https://wa.me/5599991677463"

_ultima = 0.0
_trava = threading.Lock()


# ------------------------------------------------------------ infraestrutura


def reservar(usuario_id: int, tipo: str, referencia: str) -> bool:
    """Marca o aviso como enviado. False se ele já tinha sido enviado (por este ou outro processo)."""
    try:
        with db.session.begin_nested():
            db.session.add(AvisoEnviado(usuario_id=usuario_id, tipo=tipo, referencia=referencia))
        db.session.commit()
        return True
    except IntegrityError:
        db.session.rollback()
        return False


def desfazer_reserva(usuario_id: int, tipo: str, referencia: str) -> None:
    """Se o e-mail não saiu, libera para tentar de novo na próxima varredura."""
    try:
        AvisoEnviado.query.filter_by(usuario_id=usuario_id, tipo=tipo, referencia=referencia).delete()
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Falha ao liberar aviso %s/%s usuario_id=%s", tipo, referencia, usuario_id)


def _enviar(usuario: Usuario, tipo: str, referencia: str, assunto: str, texto: str, html: str) -> bool:
    from app.services.email import enviar_email

    if not reservar(usuario.id, tipo, referencia):
        return False
    try:
        if enviar_email(para=usuario.username, assunto=assunto, texto=texto, html=html):
            logger.info("Aviso %s enviado usuario_id=%s", tipo, usuario.id)
            return True
    except Exception:
        logger.exception("Falha ao enviar aviso %s usuario_id=%s", tipo, usuario.id)
    desfazer_reserva(usuario.id, tipo, referencia)
    return False


def _primeiro_nome(usuario: Usuario) -> str:
    nome = (usuario.nome or "").strip().split(" ")[0]
    return f"Olá, {nome}!" if nome else "Olá!"


def _html(paragrafos: list[str], botao: tuple[str, str] | None = None, depois: list[str] | None = None) -> str:
    """Corpo HTML simples. Os parágrafos já vêm escapados (podem ter <strong>)."""
    partes = "".join(f"<p>{p}</p>" for p in paragrafos)
    if botao:
        rotulo, link = botao
        partes += (
            f'<p><a href="{escape(link)}" style="display:inline-block;background:#0f766e;color:#ffffff;'
            f'text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:bold">{escape(rotulo)}</a></p>'
        )
    partes += "".join(f"<p>{p}</p>" for p in depois or [])
    return f'<div style="font-family:Arial,Helvetica,sans-serif;color:#1f2937;line-height:1.55;max-width:560px">{partes}</div>'


# ------------------------------------------------------ fim do teste grátis

TESTE_3_DIAS = "teste_3dias"
TESTE_ULTIMO_DIA = "teste_ultimo_dia"
TESTE_ACABOU = "teste_acabou"


def _clientes_base():
    return Usuario.query.filter(
        Usuario.ativo.is_(True),
        Usuario.perfil != "admin",
        Usuario.eh_familia.is_(False),
        Usuario.email_verificado.is_(True),
        Usuario.teste_gratis_usado.is_(True),
        Usuario.assinatura_expira_em.isnot(None),
    )


def _link_assinar() -> str:
    from app.services.cadastro import _url
    from app.services.kiwify import checkout_url

    return checkout_url() or _url("/login")


def montar_aviso_teste(usuario: Usuario, tipo: str) -> tuple[str, str, str]:
    from app.services.cadastro import _url
    from app.utils.assinatura import obter_plano_assinatura
    from app.utils.formatters import formatar_moeda

    plano = obter_plano_assinatura()
    preco = f"{formatar_moeda(plano['valor'])} a cada {plano['dias']} dias"
    link = _link_assinar()
    email = usuario.username
    saudacao = _primeiro_nome(usuario)
    if tipo == TESTE_3_DIAS:
        assunto = "Seu teste grátis do FinUP termina em 3 dias"
        abertura = "Faltam 3 dias para terminar o seu teste grátis do FinUP."
    elif tipo == TESTE_ULTIMO_DIA:
        assunto = "Último dia do seu teste grátis no FinUP"
        abertura = "Hoje é o último dia do seu teste grátis do FinUP."
    else:
        assunto = "Seu teste grátis do FinUP terminou. Seus dados continuam guardados"
        abertura = ("O seu teste grátis do FinUP terminou. Fique tranquilo: tudo o que você cadastrou "
                    "continua guardado e volta a aparecer assim que a assinatura for ativada.")
    linhas = [
        saudacao,
        "",
        abertura,
        "",
        f"Para continuar organizando suas finanças sem interrupção, assine o FinUP por {preco}.",
        f"Assinar: {link}",
        "",
        f"Importante: no pagamento, use o mesmo e-mail da sua conta ({email}). É assim que o acesso é liberado automaticamente.",
        "",
        f"Dúvidas? Fale com a gente pelo WhatsApp {WHATSAPP} ({WHATSAPP_LINK}).",
        "",
        "Atenciosamente,",
        "Equipe FinUP",
        f"Entrar no FinUP: {_url('/login')}",
    ]
    html = _html(
        [
            escape(saudacao),
            escape(abertura),
            f"Para continuar organizando suas finanças sem interrupção, assine o FinUP por <strong>{escape(preco)}</strong>.",
        ],
        ("Assinar o FinUP", link),
        [
            f"Importante: no pagamento, use o mesmo e-mail da sua conta (<strong>{escape(email)}</strong>). "
            "É assim que o acesso é liberado automaticamente.",
            f'Dúvidas? Fale com a gente pelo <a href="{WHATSAPP_LINK}">WhatsApp {WHATSAPP}</a>.',
            "Atenciosamente,<br><strong>Equipe FinUP</strong>",
        ],
    )
    return assunto, "\n".join(linhas), html


def processar_avisos_teste(momento=None) -> int:
    """Até 3 avisos por teste: 3 dias antes, no último dia e logo depois de acabar (se não assinou)."""
    from app.utils.assinatura import usuario_tem_acesso

    momento = momento or agora()
    enviados = 0
    candidatos = (
        _clientes_base()
        .filter(
            Usuario.assinatura_expira_em > momento - timedelta(days=3),
            Usuario.assinatura_expira_em <= momento + timedelta(days=3),
        )
        .order_by(Usuario.assinatura_expira_em)
        .limit(LOTE)
        .all()
    )
    for u in candidatos:
        restante = u.assinatura_expira_em - momento
        referencia = u.assinatura_expira_em.strftime("%Y%m%d%H%M")
        if restante <= timedelta(0):
            # Terminou: só avisa quem ainda não tem acesso (não pagou).
            if usuario_tem_acesso(u):
                continue
            tipo = TESTE_ACABOU
        elif restante <= timedelta(days=1):
            tipo = TESTE_ULTIMO_DIA
        else:
            tipo = TESTE_3_DIAS
        if tipo == TESTE_ULTIMO_DIA:
            # Se o aviso de 3 dias não saiu a tempo, não manda os dois juntos.
            reservar(u.id, TESTE_3_DIAS, referencia)
        assunto, texto, html = montar_aviso_teste(u, tipo)
        if _enviar(u, tipo, referencia, assunto, texto, html):
            enviados += 1
    return enviados


# --------------------------------------------------------------- agendador

TAREFAS = [processar_avisos_teste]


def _varrer(app) -> None:
    with app.app_context():
        for tarefa in TAREFAS:
            try:
                tarefa()
            except Exception:
                db.session.rollback()
                logger.exception("Falha na varredura de avisos (%s)", tarefa.__name__)
        db.session.remove()


def agendar_avisos() -> None:
    """Chamado nas requisições: no máximo uma varredura a cada 10 min por processo, em segundo plano."""
    global _ultima
    app = current_app._get_current_object()
    if app.testing or not app.config.get("AVISOS_EMAIL_ATIVOS", True):
        return
    agora_s = time.monotonic()
    if agora_s - _ultima < INTERVALO_S:
        return
    with _trava:
        if agora_s - _ultima < INTERVALO_S:
            return
        _ultima = agora_s
    threading.Thread(target=_varrer, args=(app,), daemon=True, name="avisos-email").start()


# ------------------------------------------------------- vencimentos do dia

VENCIMENTOS_DIA = "vencimentos_dia"
FUSO_BRASILIA = timedelta(hours=-3)  # sem horário de verão desde 2019
HORA_ENVIO = 7  # a partir das 7h (Brasília)


def hoje_brasilia(momento=None):
    return ((momento or agora()) + FUSO_BRASILIA).date()


def recebe_vencimentos(usuario_id: int) -> bool:
    from app.models import PreferenciaAviso

    try:
        with db.session.begin_nested():
            pref = db.session.get(PreferenciaAviso, usuario_id)
        return pref is None or bool(pref.vencimentos_email)
    except Exception:
        logger.exception("Falha ao ler preferência de aviso usuario_id=%s", usuario_id)
        return True


def definir_recebe_vencimentos(usuario_id: int, recebe: bool) -> None:
    from app.models import PreferenciaAviso

    pref = db.session.get(PreferenciaAviso, usuario_id)
    if pref is None:
        db.session.add(PreferenciaAviso(usuario_id=usuario_id, vencimentos_email=recebe))
    else:
        pref.vencimentos_email = recebe
    db.session.commit()


def _token_desligar(usuario_id: int) -> str:
    from itsdangerous import URLSafeSerializer

    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="finup-avisos-desligar").dumps(int(usuario_id))


def ler_token_desligar(token: str) -> int | None:
    from itsdangerous import BadSignature, URLSafeSerializer

    try:
        return int(URLSafeSerializer(current_app.config["SECRET_KEY"], salt="finup-avisos-desligar").loads(token))
    except (BadSignature, TypeError, ValueError):
        return None


def _titulos_em_aberto(usuario_id: int):
    from app.models import ContaPagar

    return ContaPagar.query.filter(
        ContaPagar.usuario_id == usuario_id,
        ContaPagar.ativo.is_(True),
        ContaPagar.data_pagamento.is_(None),
        ContaPagar.status.notin_(("pago", "recebido")),
    )


def montar_aviso_vencimentos(usuario: Usuario, hoje) -> tuple[str, str, str] | None:
    """E-mail do dia. None quando não há nada vencendo hoje ou amanhã."""
    from app.models import ContaPagar
    from app.services.cadastro import _url
    from app.utils.formatters import formatar_moeda

    amanha = hoje + timedelta(days=1)
    proximos = (
        _titulos_em_aberto(usuario.id)
        .filter(ContaPagar.vencimento.in_((hoje, amanha)))
        .order_by(ContaPagar.vencimento, ContaPagar.tipo, ContaPagar.descricao)
        .all()
    )
    if not proximos:
        return None
    atrasados = _titulos_em_aberto(usuario.id).filter(
        ContaPagar.vencimento < hoje, ContaPagar.tipo == "pagar"
    ).all()

    def linha(t):
        acao = "receber" if t.tipo == "receber" else "pagar"
        return f"{t.descricao} ({acao}): {formatar_moeda(t.valor)}"

    grupos = [
        ("Vence hoje", [t for t in proximos if t.vencimento == hoje]),
        ("Vence amanhã", [t for t in proximos if t.vencimento == amanha]),
    ]
    qtd_hoje = len(grupos[0][1])
    if qtd_hoje:
        assunto = f"FinUP: {qtd_hoje} conta(s) vence(m) hoje"
    else:
        assunto = f"FinUP: {len(grupos[1][1])} conta(s) vence(m) amanhã"
    link = _url("/vencimentos")
    desligar = _url(f"/avisos/desligar/{_token_desligar(usuario.id)}")
    saudacao = _primeiro_nome(usuario)

    texto = [saudacao, "", "Este é o seu lembrete de vencimentos do FinUP.", ""]
    html_grupos = []
    for titulo, itens in grupos:
        if not itens:
            continue
        texto += [f"{titulo}:", *[f"- {linha(t)}" for t in itens], ""]
        lis = "".join(f"<li>{escape(linha(t))}</li>" for t in itens)
        html_grupos.append(f"<strong>{titulo}:</strong><ul style='margin:6px 0 0'>{lis}</ul>")
    if atrasados:
        total = sum((t.valor for t in atrasados), start=type(atrasados[0].valor)(0))
        aviso_atraso = f"Você também tem {len(atrasados)} conta(s) a pagar em atraso, somando {formatar_moeda(total)}."
        texto += [aviso_atraso, ""]
        html_grupos.append(escape(aviso_atraso))
    texto += [
        f"Ver e marcar como pago: {link}",
        "",
        "Equipe FinUP",
        "",
        f"Não quer mais receber este lembrete? {desligar}",
    ]
    html = _html(
        [escape(saudacao), "Este é o seu lembrete de vencimentos do FinUP.", *html_grupos],
        ("Ver meus vencimentos", link),
        [
            "Equipe FinUP",
            f'<span style="color:#6b7280;font-size:12px">Não quer mais receber este lembrete? '
            f'<a href="{escape(desligar)}" style="color:#6b7280">Desligar os e-mails de vencimento</a>. '
            "Você também pode religar em Configurações.</span>",
        ],
    )
    return assunto, "\n".join(texto), html


def processar_avisos_vencimentos(momento=None) -> int:
    """Um e-mail por dia por pessoa, a partir das 7h (Brasília), se algo vence hoje ou amanhã."""
    from app.models import ContaPagar
    from app.utils.assinatura import usuario_tem_acesso

    momento = momento or agora()
    if (momento + FUSO_BRASILIA).hour < HORA_ENVIO:
        return 0
    hoje = hoje_brasilia(momento)
    referencia = hoje.isoformat()
    ja = db.session.query(AvisoEnviado.usuario_id).filter(
        AvisoEnviado.tipo == VENCIMENTOS_DIA, AvisoEnviado.referencia == referencia
    )
    ids = [
        uid
        for (uid,) in db.session.query(ContaPagar.usuario_id)
        .filter(
            ContaPagar.ativo.is_(True),
            ContaPagar.data_pagamento.is_(None),
            ContaPagar.status.notin_(("pago", "recebido")),
            ContaPagar.vencimento.in_((hoje, hoje + timedelta(days=1))),
            ContaPagar.usuario_id.notin_(ja),
        )
        .distinct()
        .limit(LOTE)
        .all()
    ]
    enviados = 0
    for uid in ids:
        u = db.session.get(Usuario, uid)
        if not u or not u.ativo or not u.email_verificado or not u.eh_email:
            continue
        if not usuario_tem_acesso(u) or not recebe_vencimentos(uid):
            continue
        conteudo = montar_aviso_vencimentos(u, hoje)
        if conteudo and _enviar(u, VENCIMENTOS_DIA, referencia, *conteudo):
            enviados += 1
    return enviados


TAREFAS.append(processar_avisos_vencimentos)
