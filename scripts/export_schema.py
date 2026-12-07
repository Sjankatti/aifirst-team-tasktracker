"""Write the DDL for SQLite and PostgreSQL to docs/schema_<dialect>.sql."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sqlalchemy.dialects import postgresql, sqlite  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

from app import models  # noqa: E402,F401
from app.db import Base  # noqa: E402

out = Path(__file__).resolve().parent.parent / "docs"
for name, dialect in (("sqlite", sqlite.dialect()), ("postgresql", postgresql.dialect())):
    parts = [f"-- TaskTracker schema ({name}). Generated from app/models.py by scripts/export_schema.py\n"]
    for table in Base.metadata.sorted_tables:
        parts.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";\n")
        for idx in sorted(table.indexes, key=lambda i: i.name):
            parts.append(str(CreateIndex(idx).compile(dialect=dialect)).strip() + ";\n")
    (out / f"schema_{name}.sql").write_text("\n".join(parts))
    print("wrote", out / f"schema_{name}.sql")
