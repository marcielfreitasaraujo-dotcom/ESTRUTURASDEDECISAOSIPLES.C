from datetime import timedelta

from app.extensions import db
from app.models import Usuario
from app.models.usuario import agora
from app.services.funil import calcular_funil


def criar(app, username, nome="Pessoa Real", dias=5, **kw):
    with app.app_context():
        dados = dict(nome=nome, username=username, perfil="usuario", ativo=True, eh_familia=False,
                     email_verificado=False, assinatura_ativa=False, teste_gratis_usado=False)
        dados.update(kw)
        u = Usuario(**dados)
        u.definir_senha("segredo1")
        u.criado_em = agora() - timedelta(days=dias)
        db.session.add(u)
        db.session.commit()


def test_funil_conta_cada_etapa(app, admin_client):
    criar(app, "a@gmail.com")  # só criou
    criar(app, "b@gmail.com", email_verificado=True)  # confirmou
    criar(app, "c@gmail.com", email_verificado=True, teste_gratis_usado=True, assinatura_ativa=True,
          assinatura_expira_em=agora() + timedelta(days=10))  # em teste
    criar(app, "d@gmail.com", email_verificado=True, teste_gratis_usado=True, assinatura_ativa=False,
          assinatura_expira_em=agora() - timedelta(days=1))  # teste acabou sem assinar
    criar(app, "e@gmail.com", email_verificado=True, teste_gratis_usado=True, assinatura_ativa=True,
          assinatura_vence_em=(agora() + timedelta(days=20)).date())  # pagando
    criar(app, "robo@gmail.com", nome="jtqnhjnhsq")  # robô: fora
    criar(app, "fam@gmail.com", eh_familia=True)  # família: fora
    criar(app, "antigo@gmail.com", dias=60, email_verificado=True)  # fora dos 30 dias

    with app.app_context():
        f = calcular_funil("30")
        assert [e["qtd"] for e in f["etapas"]] == [5, 4, 3, 1]
        assert [e["pct"] for e in f["etapas"]] == [100, 80, 60, 20]
        assert f["em_teste"] == 1 and f["teste_sem_assinar"] == 1 and f["conversao_teste"] == 33
        assert calcular_funil("tudo")["etapas"][0]["qtd"] == 6
        assert calcular_funil("xyz")["periodo"] == "30"

    html = admin_client.get("/assinatura").get_data(as_text=True)
    assert "Funil de clientes" in html and "Começaram o teste grátis" in html
    assert "Desde o início" in admin_client.get("/assinatura?periodo=tudo").get_data(as_text=True)


def test_funil_vazio(app, admin_client):
    with app.app_context():
        f = calcular_funil()
    assert [e["qtd"] for e in f["etapas"]] == [0, 0, 0, 0] and f["conversao_teste"] is None
    assert admin_client.get("/assinatura").status_code == 200
