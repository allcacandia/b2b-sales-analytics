"""
Crea (o actualiza) el usuario de SOLO LECTURA que usa la app de Streamlit.

- Solo puede hacer SELECT sobre el esquema dw (modelo estrella y vistas).
- No ve staging ni ningun otro esquema.
- Consultas limitadas a 30 s y como maximo 5 conexiones.

Genera una contrasena aleatoria y escribe app/.streamlit/secrets.toml (ignorado por git)
con la cadena de conexion lista para pegar en los Secrets de Streamlit Community Cloud.
La contrasena nunca se imprime.

    python scripts/crear_usuario_lectura.py
"""
from __future__ import annotations

import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from etl import config  # noqa: E402
from etl.db import conectar  # noqa: E402

ROL = "streamlit_lector"
SECRETS = config.BASE_DIR / "app" / ".streamlit" / "secrets.toml"


def main() -> None:
    clave = secrets.token_urlsafe(24)
    with conectar() as conn:
        existe = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROL,)).fetchone()
        accion = "ALTER" if existe else "CREATE"
        conn.execute(
            sql.SQL(accion + " ROLE {} WITH LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOINHERIT CONNECTION LIMIT 5").format(sql.Identifier(ROL), sql.Literal(clave))
        )
        for sentencia in (
            "ALTER ROLE {r} SET statement_timeout = '30s'",
            "ALTER ROLE {r} SET default_transaction_read_only = on",
            "GRANT USAGE ON SCHEMA dw TO {r}",
            "GRANT SELECT ON ALL TABLES IN SCHEMA dw TO {r}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA dw GRANT SELECT ON TABLES TO {r}",
        ):
            conn.execute(sql.SQL(sentencia).format(r=sql.Identifier(ROL)))
        conn.commit()

    # Misma cadena del pooler de Supabase, cambiando usuario y contrasena.
    # En el pooler el usuario es "<rol>.<id del proyecto>".
    partes = urlsplit(config.DATABASE_URL)
    usuario = partes.username or ""
    sufijo = usuario.split(".", 1)[1] if "." in usuario else ""
    nuevo_usuario = f"{ROL}.{sufijo}" if sufijo else ROL
    host = partes.hostname + (f":{partes.port}" if partes.port else "")
    url = urlunsplit((partes.scheme, f"{nuevo_usuario}:{clave}@{host}", partes.path, partes.query, ""))

    SECRETS.parent.mkdir(parents=True, exist_ok=True)
    SECRETS.write_text(f'DATABASE_URL = "{url}"\n', encoding="utf-8")
    print(f"Rol {ROL} {'actualizado' if existe else 'creado'} con permisos de solo lectura sobre dw.")
    print(f"Cadena de conexion guardada en {SECRETS.relative_to(config.BASE_DIR)} (no se sube a git).")


if __name__ == "__main__":
    main()
