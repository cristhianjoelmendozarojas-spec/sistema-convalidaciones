# routes/backup.py
from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    url_for,
    request,
    render_template,
)
from db.conexion import get_connection
from routes.auth import admin_requerido
import io
import os
import zipfile
import logging
from decimal import Decimal
from config import now_pe

logger = logging.getLogger(__name__)

bp_backup = Blueprint("backup", __name__)

def _escape(val):
    if val is None:
        return "NULL"
    if isinstance(val, (int, float, Decimal)):
        return str(val)
    # date, datetime y texto. Los saltos de línea se conservan tal cual
    s = str(val).replace("'", "''")
    return f"'{s}'"


def _tablas_en_orden(cur):
    """Todas las tablas, con las referenciadas antes que las que dependen de ellas."""
    cur.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    )
    pendientes = {r["tablename"]: set() for r in cur.fetchall()}
    cur.execute(
        """
        SELECT conrelid::regclass::text AS hija, confrelid::regclass::text AS padre
        FROM pg_constraint
        WHERE contype = 'f' AND connamespace = 'public'::regnamespace
    """
    )
    for r in cur.fetchall():
        if r["hija"] != r["padre"]:
            pendientes[r["hija"]].add(r["padre"])

    orden = []
    while pendientes:
        libres = [t for t, deps in pendientes.items() if not deps - set(orden)]
        if not libres:
            raise RuntimeError("Dependencias circulares entre tablas")
        orden += libres
        for t in libres:
            del pendientes[t]
    return orden


def _generar_sql(conn):
    """Genera el respaldo completo. Si una tabla falla, falla todo el respaldo."""
    cur = conn.cursor(dictionary=True)
    try:
        tablas = _tablas_en_orden(cur)
        nombres = ", ".join(f'"{t}"' for t in tablas)
        lineas = [f"TRUNCATE {nombres} CASCADE;\n"]
        for tabla in tablas:
            cur.execute(f'SELECT * FROM "{tabla}"')
            cols = [d[0] for d in cur.description]
            lista = ", ".join(f'"{c}"' for c in cols)
            for r in cur.fetchall():
                valores = ", ".join(_escape(r[c]) for c in cols)
                lineas.append(f'INSERT INTO "{tabla}" ({lista}) VALUES ({valores});\n')
            if "id" in cols:
                # Los contadores deben continuar después del último id restaurado
                lineas.append(
                    f"SELECT setval(seq, COALESCE((SELECT MAX(id) FROM \"{tabla}\"), 0) + 1, false) "
                    f"FROM (SELECT pg_get_serial_sequence('{tabla}', 'id') AS seq) s "
                    "WHERE seq IS NOT NULL;\n"
                )
        return "".join(lineas)
    finally:
        cur.close()


@bp_backup.route("/admin/backup")
@admin_requerido
def index():
    return render_template("admin/backup.html")


@bp_backup.route("/admin/backup/descargar")
@admin_requerido
def hacer_backup():
    try:
        conn = get_connection()
        try:
            sql = _generar_sql(conn)
        finally:
            conn.close()

        nombre = f"backup_sistema_{now_pe().strftime('%Y%m%d_%H%M%S')}.sql"
        return Response(
            sql,
            mimetype="application/sql",
            headers={"Content-Disposition": f"attachment; filename={nombre}"},
        )

    except Exception as e:
        flash(f"Error al generar backup: {e}", "danger")
        return redirect(url_for("backup.index"))


@bp_backup.route("/admin/backup/completo")
@admin_requerido
def backup_completo():
    try:
        conn = get_connection()
        buffer_zip = io.BytesIO()

        with zipfile.ZipFile(buffer_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                f"backup_{now_pe().strftime('%Y%m%d_%H%M%S')}.sql",
                _generar_sql(conn),
            )

            uploads_dir = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "static", "uploads"
            )
            if os.path.isdir(uploads_dir):
                for root, _, files in os.walk(uploads_dir):
                    for fname in files:
                        fpath = os.path.join(root, fname)
                        arcname = os.path.relpath(fpath, os.path.dirname(uploads_dir))
                        zf.write(fpath, arcname)

        conn.close()
        buffer_zip.seek(0)
        nombre = f"backup_completo_{now_pe().strftime('%Y%m%d_%H%M%S')}.zip"
        return Response(
            buffer_zip.getvalue(),
            mimetype="application/zip",
            headers={"Content-Disposition": f"attachment; filename={nombre}"},
        )

    except Exception as e:
        flash(f"Error al generar backup: {e}", "danger")
        return redirect(url_for("backup.index"))


@bp_backup.route("/admin/backup/restaurar", methods=["POST"])
@admin_requerido
def restaurar():
    if "archivo" not in request.files:
        flash("No se encontró archivo", "danger")
        return redirect(url_for("backup.index"))

    archivo = request.files["archivo"]
    if archivo.filename == "":
        flash("Selecciona un archivo", "danger")
        return redirect(url_for("backup.index"))

    if not (archivo.filename.endswith(".sql") or archivo.filename.endswith(".zip")):
        flash("Formato no permitido. Solo .sql o .zip", "danger")
        return redirect(url_for("backup.index"))

    try:
        contenido = archivo.read()

        if archivo.filename.endswith(".zip"):
            zf = zipfile.ZipFile(io.BytesIO(contenido))
            sql_files = [n for n in zf.namelist() if n.endswith(".sql")]
            if not sql_files:
                flash("El ZIP no contiene archivo SQL", "danger")
                return redirect(url_for("backup.index"))
            sql_content = zf.read(sql_files[0]).decode("utf-8")
        else:
            sql_content = contenido.decode("utf-8")

        # Una sola transacción: se restaura todo o no cambia nada
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=False)
            cur._cur.execute(sql_content)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        flash("Restauración exitosa.", "success")

    except Exception as e:
        logger.exception("Falló la restauración")
        flash(f"No se restauró nada. Error: {e}", "danger")

    return redirect(url_for("backup.index"))
