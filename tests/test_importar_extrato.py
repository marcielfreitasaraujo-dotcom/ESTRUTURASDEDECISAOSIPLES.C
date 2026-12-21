import io
import re
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.models import Categoria, Conta, Movimentacao, MovimentacaoImportada, Usuario
from app.services.extrato import ExtratoInvalido, ler_extrato
from app.services.saldo import saldo_conta

OFX = b"""OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201120000[-3:BRT]<TRNAMT>-180.50<FITID>A1<MEMO>CONTA DE LUZ
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261205<TRNAMT>3000,00<FITID>A2<NAME>SALARIO<MEMO>EMPRESA X
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261206<TRNAMT>-45.00<FITID>A3<MEMO>PADARIA
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""


def test_leitor_ofx_e_csv():
    r = ler_extrato("extrato.ofx", OFX)
    assert [(x["descricao"], x["valor"]) for x in r] == [
        ("CONTA DE LUZ", Decimal("-180.50")), ("SALARIO - EMPRESA X", Decimal("3000.00")), ("PADARIA", Decimal("-45.00"))]
    csv1 = "Extrato\nData;Lançamento;Valor\n01/12/2026;Saldo anterior;100,00\n02/12/2026;PIX recebido;1.250,75\n03/12/2026;Mercado;-89,90\n"
    r = ler_extrato("x.csv", csv1.encode("cp1252"))
    assert [x["valor"] for x in r] == [Decimal("1250.75"), Decimal("-89.90")]
    r = ler_extrato("c.csv", "Data;Histórico;Crédito;Débito\n05/12/2026;Tarifa;;12,50\n06/12/2026;Depósito;200,00;\n".encode())
    assert [x["valor"] for x in r] == [Decimal("-12.50"), Decimal("200.00")]
    r = ler_extrato("n.csv", b"date,description,amount\n2026-12-04,Uber,-23.40\n")
    assert r[0]["valor"] == Decimal("-23.40")
    for nome, dado in (("a.pdf", b"x"), ("a.csv", b"foo;bar\n1;2\n"), ("a.ofx", b"<OFX></OFX>"), ("g.csv", b"x" * (3 * 1024 * 1024))):
        try:
            ler_extrato(nome, dado)
            raise AssertionError(nome)
        except ExtratoInvalido:
            pass


def _conta(app):
    with app.app_context():
        admin = Usuario.query.filter_by(username="admin").one()
        c = Conta(usuario_id=admin.id, nome="Banco Teste", tipo="banco", saldo_inicial=Decimal("1000.00"))
        db.session.add(c)
        db.session.commit()
        return c.id, admin.id


def _revisar(admin_client, conta_id, conteudo=OFX, nome="extrato.ofx"):
    return admin_client.post("/movimentacoes/importar", data={"conta_id": str(conta_id), "arquivo": (io.BytesIO(conteudo), nome)},
                             content_type="multipart/form-data").get_data(as_text=True)


def _form(html, conta_id, desmarcar=()):
    dados = {"conta_id": str(conta_id), "incluir": []}
    for campo, valor in re.findall(r'name="((?:data|valor|desc|fitid)_\d+)" value="([^"]*)"', html):
        dados[campo] = valor.replace("&amp;", "&")
    for i in re.findall(r'name="incluir" value="(\d+)" checked', html):
        if int(i) not in desmarcar:
            dados["incluir"].append(i)
    return dados


def test_importar_confere_e_nao_repete(app, admin_client):
    conta_id, uid = _conta(app)
    assert "Importar extrato" in admin_client.get("/movimentacoes").get_data(as_text=True)
    assert "Conta do extrato" in admin_client.get("/movimentacoes/importar").get_data(as_text=True)

    html = _revisar(admin_client, conta_id)
    assert "Confira antes de salvar" in html and "3 novo(s)" in html
    with app.app_context():
        assert Movimentacao.query.count() == 0  # nada gravado só por ler

    with app.app_context():
        cat = Categoria.visiveis(uid).filter(Categoria.tipo == "despesa").first()
    dados = _form(html, conta_id, desmarcar=(2,))  # não traz a padaria
    dados["cat_0"] = str(cat.id)
    r = admin_client.post("/movimentacoes/importar/confirmar", data=dados, follow_redirects=True)
    assert "2 lançamento(s) importado(s)" in r.get_data(as_text=True)
    with app.app_context():
        movs = {m.descricao: m for m in Movimentacao.query.all()}
        assert movs["CONTA DE LUZ"].tipo == "despesa" and movs["CONTA DE LUZ"].valor == Decimal("180.50")
        assert movs["CONTA DE LUZ"].categoria_id == cat.id
        assert movs["SALARIO - EMPRESA X"].tipo == "receita"
        assert saldo_conta(db.session.get(Conta, conta_id)) == Decimal("1000.00") + Decimal("3000.00") - Decimal("180.50")
        assert MovimentacaoImportada.query.count() == 2

    # mesmo arquivo de novo: os 2 aparecem como já importados; só a padaria é nova
    html = _revisar(admin_client, conta_id)
    assert html.count("já importado antes") == 2 and "1 novo(s)" in html
    # mesmo forjando o formulário com tudo marcado, não duplica
    dados = _form(html, conta_id)
    dados["incluir"] = ["0", "1", "2"]
    admin_client.post("/movimentacoes/importar/confirmar", data=dados)
    with app.app_context():
        assert Movimentacao.query.filter_by(ativo=True).count() == 3


def test_lancamento_manual_parecido_vem_desmarcado(app, admin_client):
    conta_id, uid = _conta(app)
    from datetime import date
    with app.app_context():
        db.session.add(Movimentacao(usuario_id=uid, conta_id=conta_id, tipo="despesa", descricao="Luz",
                                    valor=Decimal("180.50"), data=date(2026, 12, 1), ativo=True))
        db.session.commit()
    html = _revisar(admin_client, conta_id)
    assert "parece já lançado" in html and "2 novo(s)" in html


def test_erros_e_conta_de_outro(app, admin_client, client):
    conta_id, _ = _conta(app)
    r = admin_client.post("/movimentacoes/importar", data={"conta_id": str(conta_id), "arquivo": (io.BytesIO(b"x"), "a.pdf")},
                          content_type="multipart/form-data", follow_redirects=True)
    assert "OFX ou CSV" in r.get_data(as_text=True)
    r = admin_client.post("/movimentacoes/importar", data={"conta_id": "99999"}, follow_redirects=True)
    assert "Escolha a conta" in r.get_data(as_text=True)
    outro = app.test_client()
    with app.app_context():
        u = Usuario(nome="Outra Pessoa", username="outra@gmail.com", perfil="usuario", ativo=True, email_verificado=True,
                    eh_familia=True, assinatura_ativa=True)
        u.definir_senha("segredo1")
        db.session.add(u)
        db.session.commit()
    rr = outro.post("/login", data={"username": "outra@gmail.com", "senha": "segredo1"})
    outro.get(rr.headers["Location"])
    outro.post("/movimentacoes/importar/confirmar", data={"conta_id": str(conta_id), "incluir": ["0"],
                                                          "data_0": "2026-12-01", "valor_0": "-10", "desc_0": "x"})
    with app.app_context():
        assert Movimentacao.query.count() == 0  # não grava na conta de outra pessoa


def test_sem_a_tabela_nova_importa_mesmo_assim(app, admin_client):
    conta_id, _ = _conta(app)
    with app.app_context():
        db.session.execute(text("DROP TABLE movimentacoes_importadas"))
        db.session.commit()
    html = _revisar(admin_client, conta_id)
    r = admin_client.post("/movimentacoes/importar/confirmar", data=_form(html, conta_id), follow_redirects=True)
    assert "3 lançamento(s) importado(s)" in r.get_data(as_text=True)
