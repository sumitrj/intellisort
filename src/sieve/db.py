"""Engine + models. Models are reflected from the live schema (db/schema.sql is the source of truth)."""
from functools import lru_cache
from types import SimpleNamespace

from pgvector.sqlalchemy import Vector
from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.automap import automap_base

from sieve.config import get_settings


@lru_cache
def get_engine() -> Engine:
    engine = create_engine(get_settings().database_url)
    engine.dialect.ischema_names["vector"] = Vector
    return engine


@lru_cache
def get_models():
    base = automap_base()
    base.prepare(autoload_with=get_engine())
    models = {c.__table__.name: c for c in base.classes}
    # automap treats pure-FK link tables (e.g. lens_review_rule) as secondary tables: map them too
    for name, table in base.metadata.tables.items():
        if name not in models:
            models[name] = base.registry.map_imperatively(type(name, (), {}), table).class_
    return SimpleNamespace(**models)
