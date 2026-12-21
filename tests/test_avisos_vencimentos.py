from datetime import datetime, timedelta
from decimal import Decimal

from app.extensions import db
from app.models import ContaPagar, Usuario
from app.services import avisos
from app.services.email import OUTBOX, limpar_outbox

# 10h em Brasília = 13h UTC
MANHA = datetime(2026, 12, 21, 13, 0)
MADRUGADA = datetime(2026, 12, 21, 8, 0)  # 5h em Brasília
HOJE = MANHA.date()


def pessoa(app, username="joana@gmail.com", **kw):
    with app.app_context():
        dados = dict(nome="Joana Lima", username=username, perfil="usuario", ativo=True, email_verificado=True,
                     assinatura_ativa=True, eh_familia=True)
        dados.update(kw)
        u = Usuario(**dados)
        u.definir_senha("segredo1")
        db.session.add(u)
        db.session.commit()
        return u.id


def titulo(app, uid, descricao, dias, valor="100.00", tipo="pagar", pago=False):
    with app.app_context():
        t = ContaPagar(usuario_id=uid, descricao=descricao, valor=Decimal(valor), tipo=tipo,
                       vencimento=HOJE + timedelta(days=dias), status="pago" if pago else "pendente")
        if pago:
            t.data_pagamento = HOJE
        db.session.add(t)
        db.session.commit()


def rodar(app, momento=MANHA):
    with app.app_context():
        return avisos.processar_avisos_vencimentos(momento)


def test_email_do_dia(app):
    uid = pessoa(app)
    titulo(app, uid, "Conta de luz", 0, "180.00")
    titulo(app, uid, "Internet", 1, "99.90")
    titulo(app, uid, "Aluguel do quarto", 0, "500.00", tipo="receber")
    titulo(app, uid, "Água", -5, "60.00")
    titulo(app, uid, "Já paga", 0, pago=True)
    titulo(app, uid, "Mês que vem", 30)
    limpar_outbox()
    assert rodar(app, MADRUGADA) == 0  # antes das 7h não manda
    assert rodar(app) == 1
    m = OUTBOX[-1]
    assert m["assunto"] == "FinUP: 2 conta(s) vence(m) hoje"
    assert "Conta de luz (pagar): R$ 180,00" in m["texto"] and "Internet (pagar): R$ 99,90" in m["texto"]
    assert "Aluguel do quarto (receber)" in m["texto"]
    assert "1 conta(s) a pagar em atraso" in m["texto"]
    assert "Já paga" not in m["texto"] and "Mês que vem" not in m["texto"]
    assert "/avisos/desligar/" in m["html"]
    assert rodar(app) == 0  # um por dia
    assert rodar(app, MANHA + timedelta(days=1)) == 1  # no dia seguinte, a Internet vence hoje


def test_sem_nada_perto_nao_manda(app):
    uid = pessoa(app)
    titulo(app, uid, "Longe", 10)
    titulo(app, uid, "Atrasada", -3)
    limpar_outbox()
    assert rodar(app) == 0 and OUTBOX == []


def test_quem_nao_recebe(app):
    for nome, kw in (("bloq@gmail.com", {"eh_familia": False, "assinatura_ativa": False}),
                     ("naoconf@gmail.com", {"email_verificado": False}),
                     ("inativo@gmail.com", {"ativo": False})):
        titulo(app, pessoa(app, nome, **kw), "Luz", 0)
    limpar_outbox()
    assert rodar(app) == 0 and OUTBOX == []


def test_desligar_pelo_link_e_religar_nas_configuracoes(app):
    uid = pessoa(app)
    titulo(app, uid, "Luz", 0)
    limpar_outbox()
    rodar(app)
    link = OUTBOX[-1]["texto"].split("Não quer mais receber este lembrete? ")[1].strip()
    caminho = link[link.index("/avisos/desligar/"):]
    c = app.test_client()
    assert "Desligar os e-mails de vencimento" in c.get(caminho).get_data(as_text=True)  # GET não desliga
    with app.app_context():
        assert avisos.recebe_vencimentos(uid) is True
    assert "Pronto" in c.post(caminho).get_data(as_text=True)
    with app.app_context():
        assert avisos.recebe_vencimentos(uid) is False
    assert rodar(app, MANHA + timedelta(days=1)) == 0
    assert c.get("/avisos/desligar/forjado").status_code == 404

    r = c.post("/login", data={"username": "joana@gmail.com", "senha": "segredo1"})
    c.get(r.headers["Location"])
    html = c.get("/configuracoes").get_data(as_text=True)
    assert "Ligar e-mail de vencimentos" in html
    c.post("/configuracoes/avisos", data={"vencimentos_email": "1"})
    with app.app_context():
        assert avisos.recebe_vencimentos(uid) is True
