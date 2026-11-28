from datetime import timedelta

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models import CadastroInfo, Usuario
from app.models.usuario import agora
from app.services import cadastro as svc
from app.services.email import OUTBOX, limpar_outbox


def cadastrar(client, email="nova@exemplo.com", telefone="(99) 99167-0000", **extra):
    dados = {"nome": "Ana Souza", "username": email, "senha": "senha123", "senha2": "senha123"}
    if telefone is not None:
        dados["telefone"] = telefone
    dados.update(extra)
    return client.post("/cadastro", data=dados, follow_redirects=False)


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("(99) 99167-7463", "99991677463"),
        ("+55 99 99167-7463", "99991677463"),
        ("11 3333-4444", "1133334444"),
        ("5511987654321", "11987654321"),
    ],
)
def test_normaliza_telefone(entrada, esperado):
    assert svc.normalizar_telefone(entrada) == esperado


@pytest.mark.parametrize("entrada", ["", "123", "(00) 99999-9999", "(11) 89999-9999", "abc", "119999999999999"])
def test_rejeita_telefone_invalido(entrada):
    with pytest.raises(ValueError):
        svc.normalizar_telefone(entrada)


def test_formulario_tem_campo_obrigatorio(client):
    html = client.get("/cadastro").get_data(as_text=True)
    assert 'name="telefone"' in html and 'type="tel"' in html


def test_cadastro_sem_telefone_nao_cria_conta_e_mantem_dados(client, app):
    for tel in (None, "123"):
        resp = cadastrar(client, telefone=tel)
        html = resp.get_data(as_text=True)
        assert resp.status_code == 200
        assert "celular válido" in html
        assert 'value="nova@exemplo.com"' in html and 'value="Ana Souza"' in html
    with app.app_context():
        assert Usuario.query.filter_by(username="nova@exemplo.com").count() == 0


def test_cadastro_salva_telefone_e_admin_ve(client, app, admin_client):
    assert cadastrar(app.test_client()).status_code == 302
    with app.app_context():
        u = Usuario.query.filter_by(username="nova@exemplo.com").one()
        assert db.session.get(CadastroInfo, u.id).telefone == "99991670000"
    html = admin_client.get("/assinatura").get_data(as_text=True)
    assert "(99) 99167-0000" in html


def test_cadastro_funciona_mesmo_se_tabela_falhar(client, app):
    with app.app_context():
        db.session.execute(text("DROP TABLE cadastros_info"))
        db.session.commit()
    assert cadastrar(client).status_code == 302
    with app.app_context():
        assert Usuario.query.filter_by(username="nova@exemplo.com").count() == 1


def _envelhecer(app, email, horas):
    with app.app_context():
        u = Usuario.query.filter_by(username=email).one()
        u.criado_em = agora() - timedelta(hours=horas)
        db.session.commit()
        return u.id


def test_lembrete_so_depois_de_2h_e_uma_vez(client, app):
    cadastrar(client)
    with app.app_context():
        limpar_outbox()
        assert svc.processar_lembretes() == 0  # ainda não passou 2h
    _envelhecer(app, "nova@exemplo.com", 3)
    with app.app_context():
        assert svc.processar_lembretes() == 1
        assert svc.processar_lembretes() == 0  # nunca repete
    assert len(OUTBOX) == 1
    msg = OUTBOX[0]
    assert msg["para"] == "nova@exemplo.com"
    assert msg["assunto"] == "Seu cadastro no FinUP ficou incompleto. Podemos ajudar?"
    assert "Olá, Ana!" in msg["texto"] and "/verificar-email/" in msg["texto"]
    assert "(99) 99167-7463" in msg["texto"]
    assert "pagamento" not in msg["texto"].lower()


def test_codigo_do_lembrete_confirma_o_email(client, app):
    cadastrar(client)
    _envelhecer(app, "nova@exemplo.com", 3)
    with app.app_context():
        limpar_outbox()
        svc.processar_lembretes()
    codigo = OUTBOX[0]["texto"].split("digite este código: ")[1].split()[0]
    client.post("/aguardando-verificacao", data={"acao": "codigo", "codigo": codigo})
    with app.app_context():
        assert Usuario.query.filter_by(username="nova@exemplo.com").one().email_verificado


def test_lembrete_nao_vai_para_quem_ja_usa(client, app):
    cadastrar(client, email="ok@exemplo.com")
    cadastrar(app.test_client(), email="velho@exemplo.com")
    cadastrar(app.test_client(), email="inativo@exemplo.com")
    for email in ("ok@exemplo.com", "velho@exemplo.com", "inativo@exemplo.com"):
        _envelhecer(app, email, 3)
    with app.app_context():
        Usuario.query.filter_by(username="ok@exemplo.com").one().email_verificado = True
        Usuario.query.filter_by(username="velho@exemplo.com").one().criado_em = agora() - timedelta(days=10)
        Usuario.query.filter_by(username="inativo@exemplo.com").one().ativo = False
        # conta antiga, de antes desta atualização (sem linha de cadastro)
        antigo = Usuario(nome="Antigo", username="antigo@exemplo.com", senha_hash="x", ativo=True,
                         email_verificado=False, criado_em=agora() - timedelta(hours=5))
        db.session.add(antigo)
        db.session.commit()
        limpar_outbox()
        assert svc.processar_lembretes() == 0
    assert OUTBOX == []


def test_falha_no_envio_nao_quebra_e_nao_repete(client, app, monkeypatch):
    cadastrar(client)
    _envelhecer(app, "nova@exemplo.com", 3)

    def falha(**_kw):
        raise RuntimeError("Resend fora do ar")

    monkeypatch.setattr("app.services.email.enviar_email", falha)
    with app.app_context():
        assert svc.processar_lembretes() == 0
        assert svc.processar_lembretes() == 0
        u = Usuario.query.filter_by(username="nova@exemplo.com").one()
        assert db.session.get(CadastroInfo, u.id).lembrete_enviado_em is not None


def test_varredura_nao_roda_em_teste_e_site_segue(client, app):
    with app.app_context():
        db.session.execute(text("DROP TABLE cadastros_info"))
        db.session.commit()
    for rota in ("/login", "/cadastro", "/api/saude"):
        assert client.get(rota).status_code == 200


def test_link_do_lembrete_nunca_e_local_em_producao(app):
    with app.test_request_context():
        app.testing = False
        app.config["SERVER_URL"] = "http://127.0.0.1:5000"
        try:
            assert svc._url("/login") == "https://finup.araujooficial.com.br/login"
            app.config["SERVER_URL"] = "https://finup.araujooficial.com.br/"
            assert svc._url("/x") == "https://finup.araujooficial.com.br/x"
        finally:
            app.testing = True
