import time

from app.models import Usuario


def _dados(**extra):
    d = {"nome": "Maria Silva", "username": "maria@gmail.com", "telefone": "(99) 99167-0000",
         "senha": "senha123", "senha2": "senha123"}
    d.update(extra)
    return d


def _selo(client):
    html = client.get("/cadastro").get_data(as_text=True)
    return html.split('name="inicio_form" value="')[1].split('"')[0]


def test_formulario_tem_armadilha_invisivel(client):
    html = client.get("/cadastro").get_data(as_text=True)
    assert 'name="site_empresa"' in html and 'tabindex="-1"' in html and 'class="entrada-extra"' in html


def test_armadilha_preenchida_nao_cria_conta(app, client):
    resp = client.post("/cadastro", data=_dados(site_empresa="http://spam.example"))
    assert resp.status_code == 400
    with app.app_context():
        assert Usuario.query.filter_by(username="maria@gmail.com").count() == 0


def test_envio_rapido_ou_sem_selo_e_recusado(app, client, monkeypatch):
    monkeypatch.setitem(app.config, "CADASTRO_TEMPO_MINIMO_S", 3)
    assert client.post("/cadastro", data=_dados()).status_code == 400  # robô que posta direto
    selo = _selo(client)
    assert client.post("/cadastro", data=_dados(inicio_form=selo)).status_code == 400  # rápido demais
    assert client.post("/cadastro", data=_dados(inicio_form="forjado")).status_code == 400
    with app.app_context():
        assert Usuario.query.filter_by(username="maria@gmail.com").count() == 0


def test_pessoa_de_verdade_cria_conta(app, client, monkeypatch):
    monkeypatch.setitem(app.config, "CADASTRO_TEMPO_MINIMO_S", 3)
    selo = _selo(client)
    agora = time.time()
    monkeypatch.setattr("app.services.antirrobo.time.time", lambda: agora + 8)
    resp = client.post("/cadastro", data=_dados(inicio_form=selo))
    assert resp.status_code == 302
    with app.app_context():
        assert Usuario.query.filter_by(username="maria@gmail.com").count() == 1


def test_limite_de_cadastros_por_endereco(app):
    for i in range(5):
        c = app.test_client()
        assert c.post("/cadastro", data=_dados(username=f"p{i}@gmail.com")).status_code == 302
    c = app.test_client()
    resp = c.post("/cadastro", data=_dados(username="p9@gmail.com"))
    assert resp.status_code == 429 and "Muitos cadastros seguidos" in resp.get_data(as_text=True)
