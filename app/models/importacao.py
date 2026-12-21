from app.extensions import db
from app.models.usuario import agora


class MovimentacaoImportada(db.Model):
    """Lembra de onde veio cada lançamento importado de extrato, para não importar duas vezes.

    Tabela própria: se ela falhar, os lançamentos continuam normais.
    """

    __tablename__ = "movimentacoes_importadas"
    __table_args__ = (db.UniqueConstraint("conta_id", "chave", name="uq_importada_conta_chave"),)

    movimentacao_id = db.Column(
        db.Integer, db.ForeignKey("movimentacoes.id", ondelete="CASCADE"), primary_key=True
    )
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True)
    conta_id = db.Column(db.Integer, db.ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    chave = db.Column(db.String(40), nullable=False)
    criado_em = db.Column(db.DateTime, nullable=False, default=agora)
