from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.schema import CreateColumn, DefaultClause


class Base(DeclarativeBase):
    pass


# Verified PostgreSQL Boolean Default DDL Compiler Hook
# Why @compiles(CreateColumn, "postgresql") instead of @compiles(DefaultClause, "postgresql"):
# In SQLAlchemy 2.x (verified on 2.1.8), PGDDLCompiler.get_column_default_string(column)
# is invoked directly from visit_create_column(CreateColumn) and calls
# self.render_default_string(column.server_default.arg) without dispatching DefaultClause
# through compiler.process(). Intercepting CreateColumn on the 'postgresql' dialect
# allows legacy SQLite integer boolean defaults (such as server_default=sa.text("1") on
# appointments.is_customer_visible in 0002_auth_and_crm_schema.py) to compile as
# 'DEFAULT true' / 'DEFAULT false' on PostgreSQL while keeping 0001 and 0002 files
# 100% byte-for-byte unmodified and leaving non-Boolean numeric defaults untouched.
@compiles(CreateColumn, "postgresql")
def _compile_pg_create_column(element: CreateColumn, compiler, **kw) -> str:
    column = element.element
    orig_default = column.server_default
    swapped = False
    try:
        if (
            orig_default is not None
            and isinstance(column.type, sa.Boolean)
            and isinstance(orig_default, DefaultClause)
            and isinstance(orig_default.arg, sa.sql.elements.TextClause)
        ):
            raw = orig_default.arg.text.strip()
            if raw in {"1", "(1)"}:
                column.server_default = DefaultClause(sa.text("true"))
                swapped = True
            elif raw in {"0", "(0)"}:
                column.server_default = DefaultClause(sa.text("false"))
                swapped = True
        return compiler.visit_create_column(element, **kw)
    finally:
        if swapped:
            column.server_default = orig_default
