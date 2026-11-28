from app.extensions import db
from app.models.usuario import agora


class CadastroInfo(db.Model):
    """Dados do cadastro público (telefone e lembrete), em tabela própria.

    Fica fora de `usuarios` para não alterar a tabela usada no login:
    se esta tabela falhar, cadastro e login continuam funcionando.
    """

    __tablename__ = "cadastros_info"

    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True
    )
    telefone = db.Column(db.String(20), nullable=True)
    # Quando o e-mail "cadastro incompleto" saiu (só um por pessoa).
    lembrete_enviado_em = db.Column(db.DateTime, nullable=True)
    criado_em = db.Column(db.DateTime, nullable=False, default=agora)
