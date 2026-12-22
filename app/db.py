import os
from sqlalchemy import text, inspect
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncConnection, AsyncSession

from .models import Base

DATABASE_URL = os.environ["DATABASE_URL"]

engine = create_async_engine(DATABASE_URL, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def schema_anlegen(conn: AsyncConnection) -> None:
    if conn.dialect.name == "postgresql":
        # App und Mail-Worker starten beim Deployment gemeinsam.
        await conn.execute(text("SELECT pg_advisory_xact_lock(540114824903)"))
    await conn.run_sync(Base.metadata.create_all)
    for tabelle, feld in (("einkaufsprojekt", "startdatum"), ("einkaufsmail", "mailtag")):
        vorhanden = await conn.run_sync(lambda c: {s["name"] for s in inspect(c).get_columns(tabelle)})
        if feld not in vorhanden:
            await conn.execute(text(f"ALTER TABLE {tabelle} ADD COLUMN {feld} DATE"))
            if tabelle == "einkaufsprojekt":
                await conn.execute(text(
                    "UPDATE einkaufsprojekt SET startdatum='2026-12-22', erfolg=NULL WHERE name='Boswellia'"
                ))
    await conn.execute(text("""
        INSERT INTO einkaufsprojekt (name, begriffe, aktiv, stand, startdatum)
        SELECT 'Boswellia', '["Boswellia","Weihrauch","Frankincense","Shallaki"]', true, '{}', '2026-12-22'
        WHERE NOT EXISTS (SELECT 1 FROM einkaufsprojekt)
    """))
    spalten = await conn.run_sync(lambda c: {s['name'] for s in inspect(c).get_columns('rechnung')})
    if 'originalanhaenge' not in spalten:
        await conn.execute(text('ALTER TABLE rechnung ADD COLUMN originalanhaenge JSON'))


async def get_session() -> AsyncSession:
    async with SessionLocal() as session:
        yield session
