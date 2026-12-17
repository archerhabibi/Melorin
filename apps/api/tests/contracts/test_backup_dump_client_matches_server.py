"""r15 restore-drill finding: the api image carries pg clients 16 and 17; a dump made by 17 cannot be restored into the PostgreSQL 16 server.

The engine (melorin.backup) must therefore pick the client whose major matches the SERVER, for the dump and for the restore.
"""

from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "melorin" / "backup"


def test_engine_picks_the_pg_client_matching_the_server_major():
    pg = (ENGINE / "pg.py").read_text(encoding="utf-8")
    create = (ENGINE / "create.py").read_text(encoding="utf-8")
    restore = (ENGINE / "restore.py").read_text(encoding="utf-8")
    assert "/usr/lib/postgresql/{server_major}/bin/{name}" in pg
    assert 'pg_client("pg_dump", server_major)' in create and '"--format=custom"' in create
    assert 'pg_client("pg_restore", server_major)' in restore
