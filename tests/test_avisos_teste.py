from datetime import timedelta

from sqlalchemy import text

from app.extensions import db
from app.models import AvisoEnviado, Usuario
from app.models.usuario import agora
from app.services import avisos
from app.services.email import OUTBOX, limpar_outbox


def cliente(app, username, expira_em_dias, **kw):
    with app.app_context():
        dados = dict(nome="Maria Souza", username=username, perfil="usuario", ativo=True, email_verificado=True,
                     teste_gratis_usado=True, assinatura_ativa=True, eh_familia=False)
        dados.update(kw)
        u = Usuario(**dados)
        u.definir_senha("segredo1")
        if expira_em_dias is not None:
            u.assinatura_expira_em = agora() + timedelta(days=expira_em_dias)
            u.assinatura_vence_em = u.assinatura_expira_em.date()
        db.session.add(u)
        db.session.commit()
        return u.id


def rodar(app, momento=None):
    with app.app_context():
        return avisos.processar_avisos_teste(momento)


def test_sequencia_de_avisos_do_teste(app):
    uid = cliente(app, "maria@gmail.com", 2.5)
    limpar_outbox()
    assert rodar(app) == 1
    assert OUTBOX[-1]["assunto"] == "Seu teste grátis do FinUP termina em 3 dias"
    assert "maria@gmail.com" in OUTBOX[-1]["texto"] and "Olá, Maria!" in OUTBOX[-1]["texto"]
    assert "mesmo e-mail da sua conta" in OUTBOX[-1]["html"]
    assert rodar(app) == 0  # nunca repete

    with app.app_context():
        expira = db.session.get(Usuario, uid).assinatura_expira_em
    assert rodar(app, expira - timedelta(hours=10)) == 1
    assert OUTBOX[-1]["assunto"] == "Último dia do seu teste grátis no FinUP"
    assert rodar(app, expira - timedelta(hours=2)) == 0

    with app.app_context():  # acabou e não pagou: o sistema bloqueia
        db.session.get(Usuario, uid).assinatura_ativa = False
        db.session.commit()
    assert rodar(app, expira + timedelta(hours=1)) == 1
    assert "terminou" in OUTBOX[-1]["assunto"] and "continua guardado" in OUTBOX[-1]["texto"]
    assert rodar(app, expira + timedelta(hours=5)) == 0
    assert len(OUTBOX) == 3


def test_ultimo_dia_sem_ter_recebido_o_de_3_dias_manda_so_um(app):
    cliente(app, "ana@gmail.com", 0.5)
    limpar_outbox()
    assert rodar(app) == 1
    assert OUTBOX[-1]["assunto"] == "Último dia do seu teste grátis no FinUP"
    assert rodar(app) == 0


def test_quem_nao_recebe(app):
    cliente(app, "longe@gmail.com", 20)  # falta muito
    cliente(app, "pago@gmail.com", None, teste_gratis_usado=True)  # assinou: sem data de fim de teste
    cliente(app, "familia@gmail.com", 1, eh_familia=True)
    cliente(app, "naoconfirmou@gmail.com", 1, email_verificado=False)
    cliente(app, "inativo@gmail.com", 1, ativo=False)
    cliente(app, "velho@gmail.com", -10, assinatura_ativa=False)  # acabou há muito tempo
    limpar_outbox()
    assert rodar(app) == 0 and OUTBOX == []


def test_teste_acabou_mas_pagou_nao_recebe(app):
    uid = cliente(app, "pagou@gmail.com", -0.1)
    with app.app_context():  # pagamento renovou o acesso
        u = db.session.get(Usuario, uid)
        u.assinatura_expira_em = agora() + timedelta(days=30)
        db.session.commit()
    limpar_outbox()
    rodar(app)
    assert all("terminou" not in m["assunto"] for m in OUTBOX)


def test_falha_no_envio_tenta_de_novo_depois(app, monkeypatch):
    cliente(app, "falha@gmail.com", 2)
    monkeypatch.setattr("app.services.email.enviar_email", lambda **kw: (_ for _ in ()).throw(RuntimeError("smtp")))
    assert rodar(app) == 0
    with app.app_context():
        assert AvisoEnviado.query.count() == 0
    monkeypatch.undo()
    assert rodar(app) == 1


def test_sem_a_tabela_nova_o_app_segue(app, client):
    with app.app_context():
        db.session.execute(text("DROP TABLE avisos_enviados"))
        db.session.commit()
    assert client.get("/login").status_code == 200
