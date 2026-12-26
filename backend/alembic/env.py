from sqlalchemy import create_engine, pool

import app.models  # noqa: F401
from alembic import context
from app.core.settings import Settings
from app.db.base import Base

direct_url = Settings().direct_database_url
if direct_url is None:
    raise RuntimeError(
        "Set DIRECT_DATABASE_URL to the direct Neon URL before running migrations."
    )

database_url = direct_url.get_secret_value()

if context.is_offline_mode():
    context.configure(
        url=database_url, target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
