from sqlalchemy import text

from app.extensions import db
from app.models import CadastroInfo, TourInicial, Usuario
from app.services.email import OUTBOX, limpar_outbox


def entrar(app, username, senha):
    c = app.test_client()
    resp = c.post("/login", data={"username": username, "senha": senha})
    c.get(resp.headers["Location"])
    return c


def criar_usuario(app, username="cliente_antigo", **kw):
    with app.app_context():
        u = Usuario(nome="Cliente Antigo", username=username, perfil="usuario", ativo=True, eh_familia=True, **kw)
        u.definir_senha("segredo1")
        db.session.add(u)
        db.session.commit()
        return u.id


def novo_cadastro_confirmado(app, email="nova@exemplo.com"):
    c = app.test_client()
    limpar_outbox()
    c.post("/cadastro", data={"nome": "Nova Cliente", "username": email, "senha": "senha123",
                              "senha2": "senha123", "telefone": "(99) 99167-0000"})
    codigo = OUTBOX[-1]["texto"].split("é: ")[1].split()[0]
    c.post("/aguardando-verificacao", data={"acao": "codigo", "codigo": codigo})
    assert "bloqueado" in c.get("/").headers.get("Location", "")  # passo a passo só depois de liberar
    c.post("/assinatura/iniciar-teste-gratis")
    return c


def test_login_destaca_criar_conta(client):
    html = client.get("/login").get_data(as_text=True)
    assert 'class="btn btn-block btn-criar-conta"' in html
    assert "Criar conta grátis" in html


def test_cliente_antigo_sem_celular_ve_pedido_e_salva(app):
    criar_usuario(app)
    c = entrar(app, "cliente_antigo", "segredo1")
    html = c.get("/").get_data(as_text=True)
    assert "Conclua seu cadastro" in html
    assert "tour-inicial" not in html  # quem já usava não vê passo a passo
    assert "Conclua seu cadastro" not in c.get("/movimentacoes").get_data(as_text=True)  # só no início
    resp = c.post("/configuracoes/telefone", data={"telefone": "123", "next": "/"}, follow_redirects=True)
    assert "celular válido" in resp.get_data(as_text=True)
    resp = c.post("/configuracoes/telefone", data={"telefone": "(99) 99167-1234", "next": "/"}, follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert "Celular salvo" in html and "Conclua seu cadastro" not in html
    with app.app_context():
        u = Usuario.query.filter_by(username="cliente_antigo").one()
        assert db.session.get(CadastroInfo, u.id).telefone == "99991671234"
    assert 'value="(99) 99167-1234"' in c.get("/configuracoes").get_data(as_text=True)


def test_agora_nao_esconde_ate_o_proximo_login(app):
    criar_usuario(app)
    c = entrar(app, "cliente_antigo", "segredo1")
    c.post("/configuracoes/telefone/adiar", data={"next": "/"})
    assert "Conclua seu cadastro" not in c.get("/").get_data(as_text=True)
    c2 = entrar(app, "cliente_antigo", "segredo1")
    assert "Conclua seu cadastro" in c2.get("/").get_data(as_text=True)


def test_redirecionamento_externo_e_bloqueado(app):
    criar_usuario(app)
    c = entrar(app, "cliente_antigo", "segredo1")
    resp = c.post("/configuracoes/telefone/adiar", data={"next": "//site-ruim.com"})
    assert resp.headers["Location"].endswith("/configuracoes")


def test_admin_nao_ve_pedido_de_celular(admin_client):
    assert "Conclua seu cadastro" not in admin_client.get("/").get_data(as_text=True)


def test_novo_cliente_ve_passo_a_passo_uma_vez(app):
    c = novo_cadastro_confirmado(app)
    html = c.get("/").get_data(as_text=True)
    assert 'id="tour-inicial"' in html and "tour.js" in html
    assert "Conclua seu cadastro" not in html  # já informou o celular no cadastro
    assert c.post("/boas-vindas/concluir").status_code == 204
    assert 'id="tour-inicial"' not in c.get("/").get_data(as_text=True)
    c2 = entrar(app, "nova@exemplo.com", "senha123")
    assert 'id="tour-inicial"' not in c2.get("/").get_data(as_text=True)


def test_concluir_exige_login_e_nao_afeta_outros(app, client):
    resp = client.post("/boas-vindas/concluir")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    c = novo_cadastro_confirmado(app, "a@exemplo.com")
    novo_cadastro_confirmado(app, "b@exemplo.com")
    c.post("/boas-vindas/concluir")
    with app.app_context():
        pendentes = [t.usuario_id for t in TourInicial.query.filter(TourInicial.concluido_em.is_(None))]
        b = Usuario.query.filter_by(username="b@exemplo.com").one()
        assert pendentes == [b.id]


def test_sem_as_tabelas_novas_tudo_segue(app):
    criar_usuario(app)
    with app.app_context():
        db.session.execute(text("DROP TABLE tour_inicial"))
        db.session.execute(text("DROP TABLE cadastros_info"))
        db.session.commit()
    c = entrar(app, "cliente_antigo", "segredo1")
    for rota in ("/", "/configuracoes", "/movimentacoes", "/vencimentos"):
        assert c.get(rota).status_code == 200
    assert app.test_client().get("/login").status_code == 200
