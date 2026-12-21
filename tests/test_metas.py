from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.models import Conta, MetaEconomia, Movimentacao, Usuario
from app.models.meta import MetaEconomia as M
from app.services.metas import _meses_ate, progresso


def _uid(app):
    with app.app_context():
        return Usuario.query.filter_by(username="admin").one().id


def test_calculo_do_progresso(app):
    hoje = date(2026, 12, 20)
    assert _meses_ate(hoje, date(2027, 6, 20)) == 7 and _meses_ate(hoje, date(2026, 12, 25)) == 1
    m = M(nome="Viagem", valor_alvo=Decimal("7000"), guardado=Decimal("1000"), prazo=date(2027, 6, 19))
    p = progresso(m, hoje)
    assert p["pct"] == 14 and p["falta"] == Decimal("6000.00") and p["por_mes"] == Decimal("1000.00")
    m.guardado = Decimal("9000")
    p = progresso(m, hoje)
    assert p["concluida"] and p["pct"] == 100 and p["falta"] == 0 and p["por_mes"] is None
    m.guardado, m.prazo = Decimal("10"), date(2026, 1, 1)
    assert progresso(m, hoje)["atrasada"]


def test_criar_guardar_retirar_editar_excluir(app, admin_client):
    uid = _uid(app)
    assert "Metas de economia" in admin_client.get("/metas").get_data(as_text=True)
    prazo = (date.today() + timedelta(days=200)).isoformat()
    r = admin_client.post("/metas/nova", data={"nome": "Reserva", "valor_alvo": "10.000,00", "prazo": prazo, "guardado": "500,00"},
                          follow_redirects=True)
    assert "Meta criada" in r.get_data(as_text=True)
    with app.app_context():
        meta = MetaEconomia.query.one()
        assert meta.usuario_id == uid and meta.valor_alvo == Decimal("10000.00") and meta.guardado == Decimal("500.00")
        mid = meta.id
    admin_client.post(f"/metas/{mid}/guardar", data={"valor": "1.500,00", "acao": "guardar"})
    admin_client.post(f"/metas/{mid}/guardar", data={"valor": "300", "acao": "retirar"})
    admin_client.post(f"/metas/{mid}/guardar", data={"valor": "99999", "acao": "retirar"})  # não fica negativo
    with app.app_context():
        assert db.session.get(MetaEconomia, mid).guardado == Decimal("0.00")
    admin_client.post(f"/metas/{mid}/guardar", data={"valor": "2500", "acao": "guardar"})
    html = admin_client.get("/metas").get_data(as_text=True)
    assert "25%" in html and "/mês" in html
    assert "Metas de economia" in admin_client.get("/").get_data(as_text=True)  # card no Início

    r = admin_client.post(f"/metas/{mid}/editar", data={"nome": "Reserva de emergência", "valor_alvo": "2.000,00", "prazo": ""},
                          follow_redirects=True)
    assert "Meta alcançada" in r.get_data(as_text=True)
    for ruim in ({"nome": "", "valor_alvo": "10"}, {"nome": "x", "valor_alvo": "0"}, {"nome": "x", "valor_alvo": "10", "prazo": "31/02/2027"}):
        admin_client.post(f"/metas/{mid}/editar", data=ruim)
    with app.app_context():
        m = db.session.get(MetaEconomia, mid)
        assert m.nome == "Reserva de emergência" and m.valor_alvo == Decimal("2000.00") and m.prazo is None
    admin_client.post(f"/metas/{mid}/excluir")
    with app.app_context():
        assert not db.session.get(MetaEconomia, mid).ativo
    assert admin_client.post(f"/metas/{mid}/guardar", data={"valor": "1"}).status_code == 404


def test_meta_pela_conta(app, admin_client):
    uid = _uid(app)
    with app.app_context():
        c = Conta(usuario_id=uid, nome="Poupança", tipo="poupanca", saldo_inicial=Decimal("1000.00"))
        db.session.add(c)
        db.session.commit()
        cid = c.id
    admin_client.post("/metas/nova", data={"nome": "Carro", "valor_alvo": "4000", "conta_id": str(cid), "guardado": "999"})
    with app.app_context():
        db.session.add(Movimentacao(usuario_id=uid, conta_id=cid, tipo="receita", descricao="Depósito",
                                    valor=Decimal("1000.00"), data=date.today(), ativo=True))
        db.session.commit()
        meta = MetaEconomia.query.one()
        p = progresso(meta)
        assert p["vinculada"] and p["guardado"] == Decimal("2000.00") and p["pct"] == 50 and meta.guardado == 0
        mid = meta.id
    r = admin_client.post(f"/metas/{mid}/guardar", data={"valor": "10"}, follow_redirects=True)
    assert "conta vinculada" in r.get_data(as_text=True)
    assert "Poupança" in admin_client.get("/metas").get_data(as_text=True)


def test_meta_de_outra_casa_e_inicio_sem_tabela(app, admin_client):
    with app.app_context():
        outro = Usuario(nome="Outra Pessoa", username="outra@gmail.com", perfil="usuario", ativo=True)
        outro.definir_senha("segredo1")
        db.session.add(outro)
        db.session.flush()
        db.session.add(MetaEconomia(usuario_id=outro.id, nome="Dela", valor_alvo=Decimal("100"), guardado=0, ativo=True))
        db.session.commit()
        mid = MetaEconomia.query.one().id
    assert admin_client.post(f"/metas/{mid}/excluir").status_code == 404
    assert "Dela" not in admin_client.get("/metas").get_data(as_text=True)
    with app.app_context():
        db.session.execute(text("DROP TABLE metas_economia"))
        db.session.commit()
    assert admin_client.get("/").status_code == 200  # Início não cai se a tabela faltar
