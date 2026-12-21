import re

from app.extensions import db
from app.models import Usuario


def _bloqueado(app, teste_usado=True, android=False):
    with app.app_context():
        u = Usuario(nome="Cliente Teste", username="cli@gmail.com", perfil="usuario", ativo=True, email_verificado=True,
                    eh_familia=False, assinatura_ativa=False, teste_gratis_usado=teste_usado)
        u.definir_senha("segredo1")
        db.session.add(u)
        db.session.commit()
    cli = app.test_client()
    if android:
        cli.set_cookie("finup_app", "android")
    r = cli.post("/login", data={"username": "cli@gmail.com", "senha": "segredo1"})
    cli.get(r.headers["Location"])
    return cli


def _ligar_kiwify(app, monkeypatch):
    import app.routes.assinatura as rota

    original = rota.config_pagamento_frontend

    def cfg():
        c = dict(original())
        c.update(kiwify_habilitado=True, kiwify_checkout_url="https://pay.kiwify.com.br/TESTE")
        return c

    monkeypatch.setattr(rota, "config_pagamento_frontend", cfg)


def test_site_continua_mostrando_a_compra(app, monkeypatch):
    _ligar_kiwify(app, monkeypatch)
    cli = _bloqueado(app)
    html = cli.get("/assinatura/bloqueado").get_data(as_text=True)
    assert "Falta pagar a assinatura" in html and "pay.kiwify.com.br/TESTE" in html and "Assinar por" in html and "js/app-android.js" in html


def test_no_app_android_nao_mostra_compra(app, monkeypatch):
    _ligar_kiwify(app, monkeypatch)
    cli = _bloqueado(app, android=True)
    html = cli.get("/assinatura/bloqueado").get_data(as_text=True)
    assert "kiwify" not in html.lower() and "Assinar por" not in html and "R$" not in html
    visivel = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
    assert "PIX" not in visivel and "pagar" not in visivel.lower() and "Acesso ao FinUP" in visivel
    assert "Não é possível assinar pelo app" in html and "Excluir minha conta" in html


def test_no_app_teste_gratis_continua(app, monkeypatch):
    _ligar_kiwify(app, monkeypatch)
    cli = _bloqueado(app, teste_usado=False)
    cli.set_cookie("finup_app", "android")
    html = cli.get("/assinatura/bloqueado").get_data(as_text=True)
    assert "Iniciar teste grátis" in html and "kiwify" not in html.lower() and "ou pague agora" not in html
