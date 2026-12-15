"""
Contexto multi-tenant.

O tenant ativo fica em um ContextVar (thread/async-safe). Os listeners do
SQLAlchemy registrados em app.models aplicam automaticamente:
  - filtro `user_id = tenant_atual` em toda consulta ORM de tabelas com user_id;
  - preenchimento de `user_id` em novos registros criados dentro do tenant.

Quando o tenant e None (startup, testes, admin panel, webhooks sem dono),
nenhum filtro é aplicado — preservando compatibilidade com dados legados.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

_current_tenant: ContextVar[Optional[int]] = ContextVar("current_tenant", default=None)


def get_current_tenant() -> Optional[int]:
    return _current_tenant.get()


def set_current_tenant(user_id: Optional[int]):
    return _current_tenant.set(user_id)


def reset_current_tenant(token):
    _current_tenant.reset(token)


@contextmanager
def tenant_scope(user_id: Optional[int]):
    token = set_current_tenant(user_id)
    try:
        yield user_id
    finally:
        reset_current_tenant(token)
