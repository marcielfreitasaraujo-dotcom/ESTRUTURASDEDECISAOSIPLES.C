import logging
import os
from pathlib import Path

from flask import Flask, jsonify, render_template, request, session
from flask_login import current_user
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from werkzeug.middleware.proxy_fix import ProxyFix

from config import VERSAO_SISTEMA, get_config, opcoes_engine
from app.extensions import csrf, db, login_manager
from app.models import Usuario
from app.utils.formatters import formatar_data, formatar_moeda, nome_mes, parse_moeda

logger = logging.getLogger("finup")


def _configurar_log(app: Flask) -> None:
    if app.testing:
        return
    nivel = logging.DEBUG if app.debug else logging.INFO
    logging.basicConfig(
        level=nivel,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    uri = str(app.config.get("SQLALCHEMY_DATABASE_URI") or "")
    tipo_banco = "sqlite" if uri.startswith("sqlite") else "postgres" if "postgres" in uri else "outro"
    logger.info(
        "FinUP iniciado ambiente=%s debug=%s banco=%s",
        os.environ.get("FLASK_ENV")
        or os.environ.get("FINUP_ENV")
        or os.environ.get("FINCASA_ENV")
        or "development",
        app.debug,
        tipo_banco,
    )


def create_app(config_class=None) -> Flask:
    if config_class is None:
        config_class = get_config()

    app = Flask(
        __name__,
        instance_relative_config=True,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(config_class)
    app.config["UPLOAD_FOLDER"] = Path(app.config["UPLOAD_FOLDER"])
    app.config["BACKUP_FOLDER"] = Path(app.config["BACKUP_FOLDER"])
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = opcoes_engine(app.config["SQLALCHEMY_DATABASE_URI"])
    if hasattr(config_class, "init_app"):
        config_class.init_app(app)

    app.config["UPLOAD_FOLDER"].mkdir(parents=True, exist_ok=True)
    app.config["BACKUP_FOLDER"].mkdir(parents=True, exist_ok=True)

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    _configurar_log(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(Usuario, int(user_id))

    _versoes_estaticos: dict[str, int] = {}

    @app.url_defaults
    def versao_estaticos(endpoint, values):
        """Acrescenta ?v=<data do arquivo> aos estáticos.

        Assim, depois de cada deploy, navegador e PWA baixam o CSS/JS novo
        em vez de continuar com a versão antiga do cache.
        """
        if endpoint != "static" or "filename" not in values or "v" in values:
            return
        nome = values["filename"]
        if nome not in _versoes_estaticos or app.debug:
            try:
                _versoes_estaticos[nome] = int((Path(app.static_folder) / nome).stat().st_mtime)
            except OSError:
                _versoes_estaticos[nome] = 0
        if _versoes_estaticos[nome]:
            values["v"] = _versoes_estaticos[nome]

    app.jinja_env.filters["moeda"] = formatar_moeda
    app.jinja_env.filters["data_br"] = formatar_data
    app.jinja_env.globals["nome_mes"] = nome_mes
    app.jinja_env.globals["versao_sistema"] = VERSAO_SISTEMA
    app.jinja_env.globals["parse_moeda"] = parse_moeda

    from app.routes.auth import auth_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.movimentacoes import movimentacoes_bp
    from app.routes.comprovantes import comprovantes_bp
    from app.routes.contas import contas_bp
    from app.routes.categorias import categorias_bp
    from app.routes.configuracoes import configuracoes_bp
    from app.routes.pesquisa import pesquisa_bp
    from app.routes.vencimentos import vencimentos_bp
    from app.routes.recorrencias import recorrencias_bp
    from app.routes.relatorios import relatorios_bp
    from app.routes.cartoes import cartoes_bp
    from app.routes.orcamentos import orcamentos_bp
    from app.routes.metas import metas_bp
    from app.routes.assinatura import assinatura_bp
    from app.routes.design import design_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(movimentacoes_bp)
    app.register_blueprint(comprovantes_bp)
    app.register_blueprint(contas_bp)
    app.register_blueprint(categorias_bp)
    app.register_blueprint(configuracoes_bp)
    app.register_blueprint(pesquisa_bp)
    app.register_blueprint(vencimentos_bp)
    app.register_blueprint(recorrencias_bp)
    app.register_blueprint(relatorios_bp)
    app.register_blueprint(cartoes_bp)
    app.register_blueprint(orcamentos_bp)
    app.register_blueprint(metas_bp)
    app.register_blueprint(assinatura_bp)
    app.register_blueprint(design_bp)

    @app.after_request
    def registrar_requisicao(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        session.permanent = False
        nome_lembrar = app.config.get("REMEMBER_COOKIE_NAME", "remember_token")
        if request.cookies.get(nome_lembrar):
            response.delete_cookie(
                nome_lembrar,
                path=app.config.get("REMEMBER_COOKIE_PATH", "/"),
                secure=bool(app.config.get("REMEMBER_COOKIE_SECURE")),
                httponly=True,
                samesite=app.config.get("SESSION_COOKIE_SAMESITE", "Lax"),
            )
        if app.testing or request.endpoint in (None, "static"):
            return response
        logger.info("%s %s -> %s", request.method, request.path, response.status_code)
        return response

    @app.get("/api/saude")
    def saude():
        return jsonify(
            {
                "ok": True,
                "app": "finup",
                "sistema": "Sistema AraujoIA",
                "versao": VERSAO_SISTEMA,
                "ambiente": os.environ.get("FLASK_ENV")
                or os.environ.get("FINUP_ENV")
                or os.environ.get("FINCASA_ENV")
                or "development",
                "hotmart": True,
                "kiwify": True,
            }
        )

    @app.get("/api/checkout-hotmart")
    def checkout_hotmart():
        from app.services.hotmart import checkout_url

        url = checkout_url()
        resp = jsonify({"ok": True, "url": url or None, "habilitado": bool(url)})
        origem = (request.headers.get("Origin") or "").rstrip("/")
        permitidas = {
            "https://www.araujooficial.com.br",
            "https://araujooficial.com.br",
            "http://127.0.0.1:5000",
            "http://localhost:5000",
        }
        if origem in permitidas:
            resp.headers["Access-Control-Allow-Origin"] = origem
            resp.headers["Vary"] = "Origin"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/manifest.webmanifest")
    def web_manifest():
        from flask import send_from_directory

        resp = send_from_directory(
            app.static_folder,
            "manifest.webmanifest",
            mimetype="application/manifest+json",
        )
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.get("/sw.js")
    def service_worker():
        from flask import send_from_directory

        resp = send_from_directory(
            Path(app.static_folder) / "js",
            "sw.js",
            mimetype="application/javascript",
        )
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp

    @app.get("/.well-known/assetlinks.json")
    def assetlinks():
        """Liga o app da Play Store ao site (tela cheia, sem barra de endereço).

        Fica desligado (404) enquanto ANDROID_APP_PACKAGE e
        ANDROID_SHA256_FINGERPRINTS não estiverem definidos no servidor.
        """
        pacote = (os.environ.get("ANDROID_APP_PACKAGE") or "").strip()
        digitais = [
            d.strip().upper()
            for d in (os.environ.get("ANDROID_SHA256_FINGERPRINTS") or "").split(",")
            if d.strip()
        ]
        if not pacote or not digitais:
            return jsonify([]), 404
        resp = jsonify(
            [
                {
                    "relation": ["delegate_permission/common.handle_all_urls"],
                    "target": {
                        "namespace": "android_app",
                        "package_name": pacote,
                        "sha256_cert_fingerprints": digitais,
                    },
                }
            ]
        )
        resp.headers["Cache-Control"] = "public, max-age=3600"
        return resp

    @app.before_request
    def lembrete_cadastro_incompleto():
        if request.endpoint in (None, "static", "saude"):
            return
        try:
            from app.services.cadastro import agendar_varredura

            agendar_varredura()
        except Exception:
            logger.exception("Falha ao agendar lembretes de cadastro")
        try:
            from app.services.avisos import agendar_avisos

            agendar_avisos()
        except Exception:
            logger.exception("Falha ao agendar avisos por e-mail")

    @app.before_request
    def gerar_recorrentes_do_usuario():
        if not current_user.is_authenticated:
            return
        if request.endpoint in (
            None,
            "static",
            "auth.login",
            "auth.logout",
            "auth.cadastro",
            "auth.verificar_email",
            "auth.aguardando_verificacao",
            "auth.esqueci_senha",
            "auth.redefinir_senha",
            "auth.sessao_iniciar",
            "auth.sessao_verificar",
            "auth.sessao_fechar",
            "saude",
            "web_manifest",
            "service_worker",
            "assetlinks",
            "configuracoes.desligar_avisos",
            "configuracoes.excluir_conta",
            "configuracoes.excluir_conta_info",
        ):
            return
        from datetime import date

        from app.services.recorrencias import gerar_titulos_recorrentes
        from app.utils.casa import id_casa

        # Basta conferir uma vez por dia por usuário (as telas de recorrência
        # já geram na hora quando algo muda).
        uid = id_casa()
        marca = f"{uid}:{date.today().isoformat()}"
        if session.get("recorrentes_ok") == marca:
            return
        if gerar_titulos_recorrentes(uid):
            db.session.commit()
        session["recorrentes_ok"] = marca

    @app.before_request
    def exigir_email_verificado():
        from flask import redirect, url_for

        from app.services.auth_email import usuario_precisa_verificar_email
        from app.utils.assinatura import endpoints_livres_assinatura

        if not current_user.is_authenticated:
            return
        if request.endpoint in endpoints_livres_assinatura():
            return
        if not usuario_precisa_verificar_email(current_user):
            return
        return redirect(url_for("auth.aguardando_verificacao"))

    @app.before_request
    def exigir_assinatura_ou_familia():
        from flask import redirect, url_for

        from app.utils.assinatura import (
            bloqueio_assinatura_ativo,
            endpoints_livres_assinatura,
            usuario_tem_acesso,
        )

        if not current_user.is_authenticated:
            return
        if request.endpoint in endpoints_livres_assinatura():
            return
        if not bloqueio_assinatura_ativo():
            return
        if usuario_tem_acesso(current_user):
            return
        return redirect(url_for("assinatura.bloqueado"))

    @app.context_processor
    def inject_app_android():
        from app.utils.app_android import em_app_android

        return {"em_app_android": em_app_android()}

    @app.context_processor
    def inject_globals():
        from app.models import Categoria, Conta, FORMAS_PAGAMENTO
        from datetime import date

        contas = []
        categorias = []
        qtd_atrasadas = 0
        titulos_atrasados = []
        foto_perfil_versao = None
        boas_vindas = None
        if current_user.is_authenticated:
            from app.services.vencimentos import query_atrasadas
            from app.services.foto_perfil import versao_foto
            from app.utils.casa import id_casa

            foto_perfil_versao = versao_foto(current_user.id)
            from app.services.boas_vindas import estado as estado_boas_vindas

            boas_vindas = estado_boas_vindas(current_user)
            uid = id_casa()
            contas = (
                Conta.query.filter_by(usuario_id=uid, ativo=True)
                .order_by(Conta.nome)
                .all()
            )
            categorias = Categoria.visiveis(uid).order_by(Categoria.nome).all()
            atrasadas = query_atrasadas(uid)
            qtd_atrasadas = atrasadas.count()
            titulos_atrasados = atrasadas.limit(6).all() if qtd_atrasadas else []
        return {
            "contas_menu": contas,
            "categorias_menu": categorias,
            "formas_pagamento": FORMAS_PAGAMENTO,
            "hoje": date.today(),
            "foto_perfil_versao": foto_perfil_versao,
            "boas_vindas": boas_vindas,
            "qtd_atrasadas": qtd_atrasadas,
            "titulos_atrasados": titulos_atrasados,
        }

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("erros/403.html"), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("erros/404.html"), 404

    with app.app_context():
        from app import models  # noqa: F401
        from app.services.seed import inicializar_sistema

        try:
            db.create_all()
        except (IntegrityError, OperationalError, ProgrammingError):
            # Dois workers podem criar a mesma tabela nova no boot: o segundo
            # tenta de novo e já a encontra pronta.
            db.session.rollback()
            db.create_all()
        from app.services.esquema import garantir_esquema

        garantir_esquema()
        inicializar_sistema(app)

    return app
