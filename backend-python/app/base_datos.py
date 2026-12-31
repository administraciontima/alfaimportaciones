from __future__ import annotations

from collections.abc import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.configuracion import configuracion


es_sqlite = configuracion.url_sqlalchemy.startswith("sqlite")
usa_pooler_supabase = (
    ":6543" in configuracion.url_sqlalchemy
    or "pooler.supabase.com" in configuracion.url_sqlalchemy
)

if es_sqlite:
    motor = create_engine(
        configuracion.url_sqlalchemy,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )

    @event.listens_for(motor, "connect")
    def activar_claves_foraneas_sqlite(conexion_dbapi, _registro_conexion) -> None:
        cursor = conexion_dbapi.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
elif configuracion.es_vercel_serverless or usa_pooler_supabase:
    # En Vercel Serverless o Supabase Transaction Pooler (6543) usar NullPool
    # y desactivar prepared statements en psycopg v3 (prepare_threshold=None).
    connect_args_pg = {"prepare_threshold": None} if usa_pooler_supabase else {"options": "-c timezone=America/Caracas"}
    motor = create_engine(
        configuracion.url_sqlalchemy,
        poolclass=NullPool,
        connect_args=connect_args_pg,
    )

    @event.listens_for(motor, "connect")
    def configurar_zona_horaria_pg_pooler(conexion_dbapi, _registro_conexion) -> None:
        cursor = conexion_dbapi.cursor()
        try:
            cursor.execute("SET TIME ZONE 'America/Caracas'")
        finally:
            cursor.close()
else:
    motor = create_engine(
        configuracion.url_sqlalchemy,
        connect_args={"options": "-c timezone=America/Caracas"},
        pool_pre_ping=True,
    )

    @event.listens_for(motor, "connect")
    def configurar_zona_horaria_pg(conexion_dbapi, _registro_conexion) -> None:
        cursor = conexion_dbapi.cursor()
        try:
            cursor.execute("SET TIME ZONE 'America/Caracas'")
        finally:
            cursor.close()


SesionLocal = sessionmaker(autocommit=False, autoflush=False, bind=motor)


class Base(DeclarativeBase):
    """Clase base para todos los modelos ORM."""


def obtener_bd() -> Generator[Session, None, None]:
    """Dependencia FastAPI que provee una sesión de base de datos por solicitud."""
    bd = SesionLocal()
    try:
        yield bd
    finally:
        bd.close()
