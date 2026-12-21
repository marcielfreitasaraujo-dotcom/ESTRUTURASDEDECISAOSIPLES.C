from decimal import Decimal

from app.extensions import db
from app.models.usuario import agora


class MetaEconomia(db.Model):
    """Meta de economia da casa (ex.: reserva de emergência, viagem).

    O valor guardado vem do saldo de uma conta vinculada ou é anotado à mão.
    Tabela própria: não altera nenhuma tabela existente.
    """

    __tablename__ = "metas_economia"

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True)
    nome = db.Column(db.String(80), nullable=False)
    valor_alvo = db.Column(db.Numeric(14, 2), nullable=False)
    guardado = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    conta_id = db.Column(db.Integer, db.ForeignKey("contas.id", ondelete="SET NULL"), nullable=True)
    prazo = db.Column(db.Date, nullable=True)
    ativo = db.Column(db.Boolean, nullable=False, default=True)
    criado_em = db.Column(db.DateTime, nullable=False, default=agora)
    atualizado_em = db.Column(db.DateTime, nullable=False, default=agora, onupdate=agora)

    conta = db.relationship("Conta")
