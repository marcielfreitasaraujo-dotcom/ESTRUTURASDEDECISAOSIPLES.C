from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models import (CadastroInfo, Conta, FotoPerfil, KiwifyPedido, MetaEconomia, Movimentacao, Usuario)


def _cliente(app, username="cliente@gmail.com"):
    with app.app_context():
        u = Usuario(nome="Cliente Teste", username=username, perfil="usuario", ativo=True, email_verificado=True,
                    eh_familia=True, assinatura_ativa=True)
        u.definir_senha("segredo1")
        db.session.add(u)
        db.session.flush()
        c = Conta(usuario_id=u.id, nome="Banco", tipo="banco", saldo_inicial=Decimal("10"))
        db.session.add(c)
        db.session.flush()
        db.session.add_all([
            Movimentacao(usuario_id=u.id, conta_id=c.id, tipo="despesa", descricao="x", valor=Decimal("5"), data=date.today(), ativo=True),
            CadastroInfo(usuario_id=u.id, telefone="(11) 99999-0000"),
            FotoPerfil(usuario_id=u.id, versao="v1", dados=b"img"),
            MetaEconomia(usuario_id=u.id, nome="Meta", valor_alvo=Decimal("100"), guardado=0, conta_id=c.id, ativo=True),
            KiwifyPedido(pedido_id=f"P-{u.id}", email=username, evento="order_approved", status="aprovado", usuario_id=u.id),
        ])
        db.session.commit()
        uid = u.id
    cli = app.test_client()
    r = cli.post("/login", data={"username": username, "senha": "segredo1"})
    cli.get(r.headers["Location"])
    return cli, uid


def test_pagina_publica_sem_login(app):
    html = app.test_client().get("/excluir-conta").get_data(as_text=True)
    assert "Como excluir sua conta" in html and "Configurações" in html and "wa.me" in html


def test_cliente_exclui_a_propria_conta(app):
    cli, uid = _cliente(app)
    outro, oid = _cliente(app, "outra@gmail.com")
    assert "Excluir minha conta" in cli.get("/configuracoes").get_data(as_text=True)
    assert "Não dá para desfazer" in cli.get("/configuracoes/excluir-conta").get_data(as_text=True)

    r = cli.post("/configuracoes/excluir-conta", data={"senha": "errada", "confirmacao": "EXCLUIR"}, follow_redirects=True)
    assert "Senha incorreta" in r.get_data(as_text=True)
    r = cli.post("/configuracoes/excluir-conta", data={"senha": "segredo1", "confirmacao": "sim"}, follow_redirects=True)
    assert "Digite EXCLUIR" in r.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Usuario, uid) is not None

    r = cli.post("/configuracoes/excluir-conta", data={"senha": "segredo1", "confirmacao": "excluir"}, follow_redirects=True)
    assert "foram excluídos" in r.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Usuario, uid) is None
        assert Movimentacao.query.filter_by(usuario_id=uid).count() == 0
        assert Conta.query.filter_by(usuario_id=uid).count() == 0
        for modelo in (CadastroInfo, FotoPerfil, MetaEconomia):
            assert modelo.query.filter_by(usuario_id=uid).count() == 0
        pedido = KiwifyPedido.query.filter_by(pedido_id=f"P-{uid}").one()
        assert pedido.usuario_id is None  # registro do pagamento fica, sem vínculo
        # a outra pessoa continua intacta
        assert db.session.get(Usuario, oid) is not None and Movimentacao.query.filter_by(usuario_id=oid).count() == 1
    assert cli.get("/configuracoes").status_code == 302  # saiu da sessão
    r = app.test_client().post("/login", data={"username": "cliente@gmail.com", "senha": "segredo1"}, follow_redirects=True)
    assert "Configurações" not in r.get_data(as_text=True) or r.request.path == "/login"


def test_senha_errada_tem_limite(app):
    cli, uid = _cliente(app)
    for _ in range(5):
        cli.post("/configuracoes/excluir-conta", data={"senha": "errada", "confirmacao": "EXCLUIR"})
    r = cli.post("/configuracoes/excluir-conta", data={"senha": "segredo1", "confirmacao": "EXCLUIR"}, follow_redirects=True)
    assert "Muitas tentativas" in r.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Usuario, uid) is not None


def test_admin_nao_exclui_por_aqui(app, admin_client):
    assert "Excluir minha conta" not in admin_client.get("/configuracoes").get_data(as_text=True)
    r = admin_client.post("/configuracoes/excluir-conta", data={"senha": "admin123", "confirmacao": "EXCLUIR"}, follow_redirects=True)
    assert "administrador não pode" in r.get_data(as_text=True)
    with app.app_context():
        assert Usuario.query.filter_by(username="admin").count() == 1


def test_bloqueado_tambem_consegue_excluir(app):
    cli, uid = _cliente(app)
    with app.app_context():
        u = db.session.get(Usuario, uid)
        u.eh_familia = False
        u.assinatura_ativa = False
        u.teste_gratis_usado = True
        db.session.commit()
    assert cli.get("/").status_code == 302
    assert cli.get("/configuracoes/excluir-conta").status_code == 200
    cli.post("/configuracoes/excluir-conta", data={"senha": "segredo1", "confirmacao": "EXCLUIR"})
    with app.app_context():
        assert db.session.get(Usuario, uid) is None
