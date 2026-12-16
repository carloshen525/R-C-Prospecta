from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.config import settings
from app.database import engine, Base, SessionLocal
from app.api.v1.api import api_router
from app.core.exceptions import ProspectAIException
from app.core.logging import logger
from app.models.user import User
from app.models.lead_source import LeadSource
from app.core.security import get_password_hash, decode_access_token
from app.core.tenant import set_current_tenant, reset_current_tenant
from app.core.tenant_migration import ensure_multitenant_schema

import app.models
from sqlalchemy import text

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Inicialização: cria tabelas no banco de dados
    logger.info("Inicializando Prospect AI - Criando schema no banco se necessário...")
    Base.metadata.create_all(bind=engine)

    # IMPORTANTE: prepara o schema multi-tenant ANTES de qualquer consulta ORM,
    # pois os models novos já referenciam as colunas adicionadas pela migração.
    try:
        ensure_multitenant_schema(engine)
    except Exception as mt_err:
        logger.error(f"Erro na preparação multi-tenant: {mt_err}")

    # Garante colunas que possam faltar em bancos PostgreSQL já inicializados
    try:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE extraction_jobs ADD COLUMN IF NOT EXISTS source VARCHAR(50) DEFAULT 'google_scraper'"))
            conn.execute(text("ALTER TABLE extraction_jobs ADD COLUMN IF NOT EXISTS auto_import BOOLEAN DEFAULT FALSE"))
            conn.execute(text("ALTER TABLE extraction_jobs ADD COLUMN IF NOT EXISTS extracted_items JSONB"))
            conn.commit()
    except Exception as col_err:
        logger.debug(f"Verificação de colunas extraction_jobs: {col_err}")

    # Popula usuário admin padrão e fontes iniciais caso o banco esteja novo
    MAIN_ADMIN_EMAIL = "caliocarloshenrique3@gmail.com"
    MAIN_ADMIN_PASSWORD = "12277891"
    LEGACY_ADMIN_EMAIL = "admin@prospectai.com"

    db = SessionLocal()
    try:
        new_admin = db.query(User).filter(User.email == MAIN_ADMIN_EMAIL).first()
        legacy_admin = db.query(User).filter(User.email == LEGACY_ADMIN_EMAIL).first()

        if legacy_admin and not new_admin:
            # Atualiza o login do usuário principal mantendo o mesmo ID (preserva os dados legados)
            legacy_admin.email = MAIN_ADMIN_EMAIL
            legacy_admin.hashed_password = get_password_hash(MAIN_ADMIN_PASSWORD)
            legacy_admin.is_superuser = True
            legacy_admin.is_active = True
            db.commit()
            logger.info(f"Login principal atualizado para {MAIN_ADMIN_EMAIL} (dados legados preservados).")
        elif legacy_admin and new_admin and legacy_admin.id != new_admin.id:
            new_admin.is_superuser = True
            new_admin.is_active = True
            db.commit()
            logger.warning(f"Login principal {MAIN_ADMIN_EMAIL} já existia; usuário legado mantido separado.")
        elif new_admin:
            if not new_admin.is_superuser or not new_admin.is_active:
                new_admin.is_superuser = True
                new_admin.is_active = True
                db.commit()
            logger.info(f"Login principal {MAIN_ADMIN_EMAIL} já configurado.")
        elif db.query(User).count() == 0:
            default_admin = User(
                email=MAIN_ADMIN_EMAIL,
                hashed_password=get_password_hash(MAIN_ADMIN_PASSWORD),
                full_name="Carlos Administrador",
                is_active=True,
                is_superuser=True
            )
            db.add(default_admin)
            db.commit()
            logger.info(f"Usuário inicial criado: {MAIN_ADMIN_EMAIL}")
        else:
            # Existem usuários, mas nenhum dos logins conhecidos: atualiza o primeiro superusuário
            first_super = db.query(User).filter(User.is_superuser == True).order_by(User.id.asc()).first()
            if first_super:
                first_super.email = MAIN_ADMIN_EMAIL
                first_super.hashed_password = get_password_hash(MAIN_ADMIN_PASSWORD)
                first_super.is_active = True
                db.commit()
                logger.info(f"Login do superusuário atualizado para {MAIN_ADMIN_EMAIL}.")
            else:
                default_admin = User(
                    email=MAIN_ADMIN_EMAIL,
                    hashed_password=get_password_hash(MAIN_ADMIN_PASSWORD),
                    full_name="Carlos Administrador",
                    is_active=True,
                    is_superuser=True
                )
                db.add(default_admin)
                db.commit()
                logger.info(f"Usuário administrador criado: {MAIN_ADMIN_EMAIL}")

        # Garante fontes padrão
        if db.query(LeadSource).count() == 0:
            db.add(LeadSource(name="Google Maps", slug="google_maps", is_active=True))
            db.add(LeadSource(name="OpenStreetMap / Nominatim", slug="osm", is_active=True))
            db.commit()

    except Exception as e:
        logger.error(f"Erro no bootstrap inicial: {e}")
    finally:
        db.close()

    yield

    logger.info("Desligando Prospect AI...")

app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Plataforma autônoma de prospecção comercial B2B com IA e WhatsApp",
    lifespan=lifespan
)

# Configuração de CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # Permite acesso para desenvolvimento e produção
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Middleware multi-tenant: define o tenant ativo a partir do token JWT.
# Admin, autenticação e webhooks rodam sem filtro automático de tenant.
@app.middleware("http")
async def tenant_context_middleware(request: Request, call_next):
    path = request.url.path or ""
    is_unscoped = (
        path.startswith("/api/v1/admin")
        or path.startswith("/api/v1/auth")
        or path.startswith("/api/v1/webhooks")
    )
    token = set_current_tenant(None)
    try:
        if not is_unscoped:
            auth_header = request.headers.get("authorization") or ""
            if auth_header.lower().startswith("bearer "):
                payload = decode_access_token(auth_header.split(" ", 1)[1].strip())
                if payload and payload.get("sub"):
                    try:
                        token = set_current_tenant(int(payload["sub"]))
                    except (TypeError, ValueError):
                        pass
        return await call_next(request)
    finally:
        reset_current_tenant(token)

# Handler central de exceções de negócio
@app.exception_handler(ProspectAIException)
async def prospect_ai_exception_handler(request: Request, exc: ProspectAIException):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"error": exc.__class__.__name__, "message": exc.message, "details": exc.details}
    )

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error(f"Erro 500 não tratado em {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": exc.__class__.__name__, "message": str(exc), "detail": str(exc)}
    )

@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "environment": settings.ENVIRONMENT
    }

# Roteador de API v1
app.include_router(api_router, prefix="/api/v1")
