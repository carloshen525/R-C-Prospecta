"""
Migração automática e idempotente para o modo multi-tenant.

- Adiciona colunas user_id/tenant e campos novos em bancos já existentes.
- Ajusta índices únicos para incluir user_id (PostgreSQL/SQLite).
- Atribui dados legados (user_id NULL) ao primeiro usuário (dono legado),
  preservando integralmente o funcionamento atual do sistema.

Usa somente SQL puro (sem ORM) para funcionar antes das colunas novas existirem.
"""
from sqlalchemy import inspect, text
from app.core.logging import logger


def _table_columns(conn, table_name: str):
    try:
        return {c["name"] for c in inspect(conn).get_columns(table_name)}
    except Exception:
        return set()


def _add_column(conn, table_name: str, column_name: str, ddl_type: str):
    cols = _table_columns(conn, table_name)
    if not cols or column_name in cols:
        return
    try:
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {ddl_type}"))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.warning(f"Coluna {table_name}.{column_name} não adicionada: {exc}")


def ensure_multitenant_schema(engine, db=None):
    """Executa migrações leves de schema e backfill do tenant legado."""
    dialect = engine.dialect.name
    try:
        with engine.connect() as conn:
            if dialect == "postgresql":
                ddl = [
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS plan VARCHAR(50) DEFAULT 'basico'",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS max_instances INTEGER DEFAULT 1",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS service_type VARCHAR(30) DEFAULT 'trafego'",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP",
                    "ALTER TABLE settings ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
                    "ALTER TABLE suppression_list ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
                    "ALTER TABLE sending_daily_usage ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
                    "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
                    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
                    "ALTER TABLE generated_sequences ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
                    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS opening_hours VARCHAR(255)",
                    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS photos JSONB",
                ]
                for stmt in ddl:
                    try:
                        conn.execute(text(stmt))
                        conn.commit()
                    except Exception as e:
                        conn.rollback()
                        logger.warning(f"DDL ignorado ({stmt[:70]}): {e}")
                try:
                    conn.execute(text(
                        "UPDATE users SET plan = COALESCE(plan, 'basico'), "
                        "max_instances = COALESCE(max_instances, 1), "
                        "service_type = COALESCE(service_type, 'trafego')"
                    ))
                    conn.commit()
                except Exception as e:
                    conn.rollback()
                    logger.warning(f"Default dos usuários não aplicado: {e}")
            else:
                _add_column(conn, "users", "plan", "VARCHAR(50) DEFAULT 'basico'")
                _add_column(conn, "users", "max_instances", "INTEGER DEFAULT 1")
                _add_column(conn, "users", "service_type", "VARCHAR(30) DEFAULT 'trafego'")
                _add_column(conn, "users", "last_login_at", "TIMESTAMP")
                _add_column(conn, "settings", "user_id", "INTEGER")
                _add_column(conn, "suppression_list", "user_id", "INTEGER")
                _add_column(conn, "sending_daily_usage", "user_id", "INTEGER")
                _add_column(conn, "conversations", "user_id", "INTEGER")
                _add_column(conn, "messages", "user_id", "INTEGER")
                _add_column(conn, "generated_sequences", "user_id", "INTEGER")
                _add_column(conn, "leads", "opening_hours", "VARCHAR(255)")
                _add_column(conn, "leads", "photos", "JSON")
    except Exception as e:
        logger.warning(f"Falha ao preparar schema multi-tenant: {e}")

    # Backfill: primeiro usuário existente é o dono legado dos dados atuais
    try:
        with engine.begin() as conn:
            row = conn.execute(text("SELECT id FROM users ORDER BY id ASC LIMIT 1")).first()
            if not row:
                return
            owner_id = row[0]

            # Deriva o dono de conversas/mensagens/sequências a partir do lead
            for table in ("conversations", "messages", "generated_sequences"):
                try:
                    conn.execute(text(
                        f"UPDATE {table} SET user_id = (SELECT user_id FROM leads WHERE leads.id = {table}.lead_id) "
                        f"WHERE user_id IS NULL"
                    ))
                except Exception:
                    pass

            for table in (
                "settings",
                "suppression_list",
                "sending_daily_usage",
                "conversations",
                "messages",
                "generated_sequences",
                "leads",
                "campaigns",
                "extraction_jobs",
                "activity_logs",
            ):
                try:
                    conn.execute(text(f"UPDATE {table} SET user_id = :owner WHERE user_id IS NULL"), {"owner": owner_id})
                except Exception:
                    pass

        # Ajusta índices únicos para escopo por usuário
        with engine.begin() as conn:
            index_ddls = [
                "DROP INDEX IF EXISTS ix_settings_key",
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_settings_user_key ON settings (user_id, key)",
                "DROP INDEX IF EXISTS ix_suppression_list_phone",
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_suppression_user_phone ON suppression_list (user_id, phone)",
                "DROP INDEX IF EXISTS ix_sending_daily_usage_usage_date",
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_daily_usage_user_date ON sending_daily_usage (user_id, usage_date)",
            ]
            for stmt in index_ddls:
                try:
                    conn.execute(text(stmt))
                except Exception as e:
                    logger.warning(f"Índice ignorado ({stmt[:60]}): {e}")
        logger.info(f"Schema multi-tenant pronto. Dados legados atribuídos ao usuário {owner_id}.")
    except Exception as e:
        logger.warning(f"Falha no backfill multi-tenant: {e}")
