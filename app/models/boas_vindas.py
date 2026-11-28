from app.extensions import db
from app.models.usuario import agora


class TourInicial(db.Model):
    """Passo a passo do primeiro acesso, em tabela própria.

    Só ganha linha quem se cadastra a partir desta versão; quem já usava o
    sistema nunca vê o passo a passo. `concluido_em` preenchido = já viu ou pulou.
    """

    __tablename__ = "tour_inicial"

    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True
    )
    criado_em = db.Column(db.DateTime, nullable=False, default=agora)
    concluido_em = db.Column(db.DateTime, nullable=True)
