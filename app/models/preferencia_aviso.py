from app.extensions import db
from app.models.usuario import agora


class PreferenciaAviso(db.Model):
    """Escolhas da pessoa sobre e-mails de aviso. Sem linha aqui = recebe (padrão)."""

    __tablename__ = "preferencias_aviso"

    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True)
    vencimentos_email = db.Column(db.Boolean, nullable=False, default=True)
    atualizado_em = db.Column(db.DateTime, nullable=False, default=agora, onupdate=agora)
