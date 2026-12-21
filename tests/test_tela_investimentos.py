from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models import Categoria, Conta, Movimentacao, Usuario
from app.services.investimentos import painel


def _dados(app):
    with app.app_context():
        uid = Usuario.query.filter_by(username="admin").one().id
        banco = Conta(usuario_id=uid, nome="Banco X", tipo="banco", saldo_inicial=Decimal("5000"))
        corretora = Conta(usuario_id=uid, nome="Corretora", tipo="investimentos", saldo_inicial=Decimal("2000"))
        db.session.add_all([banco, corretora])
        db.session.flush()
        cat = Categoria.visiveis(uid).filter(Categoria.eh_investimento.is_(True)).first()
        if cat is None:
            cat = Categoria(usuario_id=uid, nome="Tesouro", tipo="investimento", eh_investimento=True)
            db.session.add(cat)
            db.session.flush()
        for data, valor in ((date(2026, 12, 5), "300"), (date(2026, 11, 3), "200"), (date(2026, 2, 1), "100"), (date(2025, 6, 1), "1000")):
            db.session.add(Movimentacao(usuario_id=uid, conta_id=banco.id, categoria_id=cat.id, tipo="investimento",
                                        descricao="Aporte", valor=Decimal(valor), data=data, ativo=True))
        db.session.add(Movimentacao(usuario_id=uid, conta_id=banco.id, tipo="investimento", descricao="Excluído",
                                    valor=Decimal("999"), data=date(2026, 12, 6), ativo=False))
        db.session.add(Movimentacao(usuario_id=uid, conta_id=banco.id, tipo="despesa", descricao="Mercado",
                                    valor=Decimal("50"), data=date(2026, 12, 6), ativo=True))
        db.session.commit()
        return uid, cat.nome


def test_painel_soma_so_investimentos_ativos(app):
    uid, nome_cat = _dados(app)
    with app.app_context():
        p = painel(uid, hoje=date(2026, 12, 20))
    assert p["no_mes"] == Decimal("300.00") and p["no_ano"] == Decimal("600.00") and p["total"] == Decimal("1600.00")
    assert p["media_12"] == Decimal("50.00") and p["meses_com_aporte"] == 3
    assert [m["rotulo"] for m in p["meses"]][0] == "Jan" and p["meses"][-1]["rotulo"] == "Dez"
    assert p["meses"][-1]["pct"] == 100 and p["meses"][-2]["pct"] == 66
    assert p["categorias"][0]["nome"] == nome_cat and p["categorias"][0]["pct"] == 100
    assert "Corretora" in [c["conta"].nome for c in p["contas"]] and "Banco X" not in [c["conta"].nome for c in p["contas"]] and p["saldo_contas"] == Decimal("2000.00")
    assert len(p["ultimos"]) == 4 and p["ultimos"][0].valor == Decimal("300.00")


def test_tela_e_links_antigos(app, admin_client):
    vazio = admin_client.get("/investimentos")
    assert vazio.status_code == 200 and "Nenhum aporte nos últimos 12 meses" in vazio.get_data(as_text=True)
    _dados(app)
    html = admin_client.get("/investimentos").get_data(as_text=True)
    assert "Aportes nos últimos 12 meses" in html and "Corretora" in html and "Registrar aporte" in html
    antigo = admin_client.get("/investimentos?periodo=mes_atual")
    assert antigo.status_code == 302 and "tipo=investimento" in antigo.headers["Location"]
