"""Snapshot catalog and content verification for every application table.

PostgreSQL JSON encodes column types consistently; sorted rows include duplicate
rows. Digests stay in the private manifest, never in public health responses.
"""
import hashlib
from pathlib import Path
import re
import tempfile
import uuid
from psycopg2 import sql


def inventory(cursor):
    cursor.execute("SET LOCAL timezone = 'UTC'")
    cursor.execute("SET LOCAL extra_float_digits = 3")
    cursor.execute("SET LOCAL statement_timeout = '5min'")
    cursor.execute("SET LOCAL lock_timeout = '5s'")
    cursor.execute("""SELECT n.nspname, c.relname, c.relkind
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
        AND c.relkind IN ('r','p','m','S') ORDER BY 1,2""")
    objects = cursor.fetchall()
    result = {"version": 1, "tables": {}, "sequences": {}}
    for schema, name, kind in objects:
        qualified = sql.Identifier(schema, name)
        if kind == "S":
            cursor.execute(sql.SQL("SELECT last_value, is_called FROM {}").format(qualified))
            value, called = cursor.fetchone()
            result["sequences"][f"{schema}.{name}"] = [value, called]
            continue
        cursor.execute("""SELECT column_name, data_type, udt_schema, udt_name, is_nullable,
            column_default, is_identity, identity_generation, is_generated, generation_expression
            FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""", (schema, name))
        columns = [list(row) for row in cursor.fetchall()]
        digest, count = hashlib.sha256(), 0
        with cursor.connection.cursor(name="mv_inventory_" + uuid.uuid4().hex) as reader:
            reader.execute(sql.SQL('SELECT row_to_json(t)::text FROM {} t ORDER BY row_to_json(t)::text COLLATE "C"').format(qualified))
            while rows := reader.fetchmany(512):
                for (row,) in rows:
                    encoded = row.encode("utf-8")
                    digest.update(len(encoded).to_bytes(8, "big"))
                    digest.update(encoded)
                    count += 1
        result["tables"][f"{schema}.{name}"] = {"kind": kind, "columns": columns, "rows": count, "content_sha256": digest.hexdigest()}
    cursor.execute("SELECT extname, extversion FROM pg_extension ORDER BY extname")
    result["extensions"] = [list(row) for row in cursor.fetchall()]
    cursor.execute("""SELECT pg_encoding_to_char(encoding), datcollate, datctype, datlocprovider, daticulocale
                      FROM pg_database WHERE datname=current_database()""")
    result["database_attributes"] = list(cursor.fetchone())
    cursor.execute("""SELECT DISTINCT s.spcname FROM pg_tablespace s WHERE s.spcname NOT IN ('pg_default','pg_global')
        AND (s.oid IN (SELECT reltablespace FROM pg_class) OR s.oid IN (SELECT dattablespace FROM pg_database WHERE datname=current_database())) ORDER BY 1""")
    result["custom_tablespaces"] = [row[0] for row in cursor.fetchall()]
    cursor.execute("""SELECT DISTINCT l.lanname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        JOIN pg_language l ON l.oid=p.prolang WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema' ORDER BY 1""")
    result["routine_languages"] = [row[0] for row in cursor.fetchall()]
    return result


def archived_sequences(manager, dump, cursor):
    """Read the sequence values actually saved by pg_dump.

    PostgreSQL sequences are not MVCC snapshots. Using live values before/after
    a dump would either reject ordinary concurrent billing or record the wrong
    expected values. Extract only SEQUENCE SET entries with pg_restore; never
    execute the extracted SQL against any database.
    """
    from app.desktop.backup import BackupError
    listing = manager._run([manager.exe("pg_restore"), "--list", str(dump)], timeout=300).stdout
    entries = [line for line in listing.splitlines() if not line.startswith(";") and " SEQUENCE SET " in line]
    if not entries:
        return {}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".list", dir=Path(dump).parent, delete=False) as out:
        out.write("\n".join(entries) + "\n")
        selected = Path(out.name)
    try:
        script = manager._run([manager.exe("pg_restore"), "--data-only", "--use-list", str(selected), "--file=-", str(dump)], timeout=300).stdout
    finally:
        selected.unlink(missing_ok=True)
    matches = re.findall(r"SELECT pg_catalog\.setval\('((?:[^']|'')*)', (-?\d+), (true|false)\);", script)
    if len(matches) != len(entries):
        raise BackupError("Cannot inventory every sequence value in the archive.")
    result = {}
    for identifier, value, called in matches:
        cursor.execute("SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid=%s::regclass AND c.relkind='S'", (identifier.replace("''", "'"),))
        row = cursor.fetchone()
        if not row:
            raise BackupError("Archived sequence is missing from the recovery catalog.")
        result[f"{row[0]}.{row[1]}"] = [int(value), called == "true"]
    return result
