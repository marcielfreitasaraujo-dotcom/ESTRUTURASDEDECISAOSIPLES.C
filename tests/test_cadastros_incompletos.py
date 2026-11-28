from datetime import timedelta

from app.extensions import db
from app.models import CadastroInfo, Usuario
from app.models.usuario import agora
from app.services.cadastro import avaliar_email
from app.services.email import OUTBOX, limpar_outbox


def criar(app, username, nome="Pessoa", verificado=False, ativo=True, dias=10, telefone=None, enviado=None):
    with app.app_context():
        u = Usuario(nome=nome, username=username, perfil="usuario", ativo=ativo, email_verificado=verificado)
        u.definir_senha("segredo1")
        u.criado_em = agora() - timedelta(days=dias)
        db.session.add(u)
        db.session.flush()
        if telefone or enviado:
            db.session.add(CadastroInfo(usuario_id=u.id, telefone=telefone, lembrete_enviado_em=enviado))
        db.session.commit()
        return u.id


def test_avaliar_email():
    assert avaliar_email("maria.silva@gmail.com") is None
    assert avaliar_email("joao@empresa.com.br") is None
    assert "seria gmail.com" in avaliar_email("ana@gmial.com")
    assert "seria hotmail.com" in avaliar_email("ana@hotmail.con")
    assert avaliar_email("sem-arroba") == "endereço inválido"
    assert avaliar_email("a@b") == "endereço inválido"
    assert avaliar_email("a..b@gmail.com") == "endereço inválido"
    assert avaliar_email("x@exemplo.com") == "endereço de teste"


def test_pagina_so_para_admin(app, admin_client):
    assert app.test_client().get("/assinatura/cadastros-incompletos").status_code == 302
    criar(app, "comum@gmail.com", verificado=True)
    c = app.test_client()
    r = c.post("/login", data={"username": "comum@gmail.com", "senha": "segredo1"})
    c.get(r.headers["Location"])
    assert c.get("/assinatura/cadastros-incompletos").status_code in (302, 403)
    assert c.post("/assinatura/cadastros-incompletos/enviar", data={"usuario_id": "1"}).status_code in (302, 403)
    assert "Ver cadastros incompletos" in admin_client.get("/assinatura").get_data(as_text=True)


def test_lista_e_envio(app, admin_client):
    a = criar(app, "antiga@gmail.com", nome="Ana Antiga", dias=40)  # antes do celular obrigatório
    b = criar(app, "bruno@hotmail.com", nome="Bruno", telefone="99991670000")
    ruim = criar(app, "carla@gmial.com", nome="Carla")
    ja = criar(app, "davi@gmail.com", nome="Davi", telefone="99991670001", enviado=agora() - timedelta(days=1))
    ok = criar(app, "ok@gmail.com", nome="Confirmado", verificado=True)
    inativo = criar(app, "inativo@gmail.com", nome="Inativo", ativo=False)

    html = admin_client.get("/assinatura/cadastros-incompletos").get_data(as_text=True)
    assert "antiga@gmail.com" in html and "bruno@hotmail.com" in html and "(99) 99167-0000" in html
    assert "seria gmail.com" in html and "Já recebeu" in html
    assert "ok@gmail.com" not in html and "inativo@gmail.com" not in html
    assert f'value="{a}" aria-label="Enviar para Ana Antiga"\n                     checked' in html
    assert f'value="{ruim}" aria-label="Enviar para Carla"\n                     disabled' in html

    limpar_outbox()
    # mesmo que o formulário seja forjado, só sai para quem ainda pode receber
    resp = admin_client.post("/assinatura/cadastros-incompletos/enviar",
                             data={"usuario_id": [a, b, ruim, ok, inativo, "xyz"]}, follow_redirects=True)
    assert sorted(m["para"] for m in OUTBOX) == ["antiga@gmail.com", "bruno@hotmail.com"]
    assert "Seu cadastro no FinUP ficou incompleto" in OUTBOX[0]["assunto"]
    assert "/verificar-email/" in OUTBOX[0]["html"]
    assert "enviado para 2 pessoa" in resp.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(CadastroInfo, a).lembrete_enviado_em is not None
        assert db.session.get(CadastroInfo, b).telefone == "99991670000"
        assert db.session.get(Usuario, a).email_verificado is False
        assert db.session.get(CadastroInfo, ja).lembrete_enviado_em < agora() - timedelta(hours=1)

    # código do e-mail conclui o cadastro
    codigo = OUTBOX[[m["para"] for m in OUTBOX].index("antiga@gmail.com")]["texto"].split("digite este código: ")[1].split()[0]
    c = app.test_client()
    r = c.post("/login", data={"username": "antiga@gmail.com", "senha": "segredo1"})
    c.get(r.headers["Location"])
    c.post("/aguardando-verificacao", data={"acao": "codigo", "codigo": codigo})
    with app.app_context():
        assert db.session.get(Usuario, a).email_verificado is True


def test_envio_em_partes(app, admin_client, monkeypatch):
    import app.services.cadastro as cad

    monkeypatch.setattr(cad, "LIMITE_ENVIO_MANUAL", 2)
    ids = [criar(app, f"p{i}@gmail.com", nome=f"P{i}") for i in range(3)]
    limpar_outbox()
    html = admin_client.post("/assinatura/cadastros-incompletos/enviar", data={"usuario_id": ids},
                             follow_redirects=True).get_data(as_text=True)
    assert len(OUTBOX) == 2 and "Faltam 1" in html


def test_sem_nada_marcado(admin_client):
    html = admin_client.post("/assinatura/cadastros-incompletos/enviar", follow_redirects=True).get_data(as_text=True)
    assert "Marque pelo menos uma pessoa" in html


# ------------------------------------------------------------- robôs


def test_padrao_de_robo():
    from app.services.cadastro import _nome_aleatorio

    for n in ("jtqnhjnhsq", "qnyqpiiujn", "sffoozevjf", "frdppgtkff", "uvofihzkuq"):
        assert _nome_aleatorio(n), n
    for n in ("fernanda", "alessandra", "francisco", "guilherme", "Carlos Berlin", "maria silva", "Katharina", "ana"):
        assert not _nome_aleatorio(n), n


def test_remover_robos(app, admin_client):
    robo = criar(app, "alex@wardleconsulting.com", nome="jtqnhjnhsq")
    gente = criar(app, "carllos86@gmail.com", nome="Carlos Berlin")
    robo_com_cel = criar(app, "x@gmail.com", nome="qnyqpiiujn", telefone="99991670000")  # com celular: não é marcado
    html = admin_client.get("/assinatura/cadastros-incompletos").get_data(as_text=True)
    assert "Provável robô" in html and "Remover os 1 cadastros de robô" in html
    assert f'value="{robo}" aria-label="Enviar para jtqnhjnhsq"\n                     disabled' in html

    limpar_outbox()
    admin_client.post("/assinatura/cadastros-incompletos/enviar", data={"usuario_id": [robo]})
    assert OUTBOX == []  # robô nunca recebe, mesmo com formulário forjado

    html = admin_client.post("/assinatura/cadastros-incompletos/remover-robos", data={"senha_confirmacao": "errada"},
                             follow_redirects=True).get_data(as_text=True)
    assert "Senha incorreta" in html
    with app.app_context():
        assert db.session.get(Usuario, robo) is not None

    html = admin_client.post("/assinatura/cadastros-incompletos/remover-robos", data={"senha_confirmacao": "admin123"},
                             follow_redirects=True).get_data(as_text=True)
    assert "1 cadastro(s) de robô removido(s)" in html and "wardleconsulting" not in html
    with app.app_context():
        assert db.session.get(Usuario, robo) is None
        assert db.session.get(Usuario, gente) is not None
        assert db.session.get(Usuario, robo_com_cel) is not None
        assert db.session.get(CadastroInfo, robo_com_cel) is not None


def test_remover_robos_so_admin(app):
    c = app.test_client()
    assert c.post("/assinatura/cadastros-incompletos/remover-robos").status_code == 302
