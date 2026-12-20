from app.extensions import db
from app.models.usuario import agora


class AvisoEnviado(db.Model):
    """Registro de cada aviso automático por e-mail (um por pessoa, tipo e referência).

    Tabela própria: se ela falhar, nada mais no sistema muda. A chave única
    garante que dois processos nunca mandem o mesmo aviso duas vezes.
    """

    __tablename__ = "avisos_enviados"
    __table_args__ = (db.UniqueConstraint("usuario_id", "tipo", "referencia", name="uq_aviso_usuario_tipo_ref"),)

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = db.Column(db.String(40), nullable=False)
    referencia = db.Column(db.String(40), nullable=False)
    enviado_em = db.Column(db.DateTime, nullable=False, default=agora)
