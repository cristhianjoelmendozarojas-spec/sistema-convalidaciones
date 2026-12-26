# routes/postulantes_checklist.py
"""Checklist documentario y recepciones del postulante."""

from flask import (
    render_template,
    request,
    redirect,
    url_for,
    flash,
    jsonify,
    session,
)
from db.conexion import get_connection
import os
from routes.postulantes import DOCUMENTOS_BASE, bp_post


@bp_post.route("/ver/<int:id>/checklist")
def checklist(id):
    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    cur.execute(
        "SELECT id, apellidos_nombres, programa FROM postulantes WHERE id=%s", (id,)
    )
    p = cur.fetchone()
    if not p:
        flash("Postulante no encontrado.", "danger")
        return redirect(url_for("postulantes.index"))

    # Crear items faltantes si aún no existen
    cur.execute(
        "SELECT documento FROM checklist_documentos WHERE postulante_id=%s", (id,)
    )
    existentes = {r["documento"] for r in cur.fetchall()}

    for nombre, es_silabo in DOCUMENTOS_BASE:
        if nombre not in existentes:
            cur.execute(
                """
                INSERT INTO checklist_documentos (postulante_id, documento, es_silabo)
                VALUES (%s, %s, %s)
            """,
                (id, nombre, bool(es_silabo)),
            )
    conn.commit()

    cur.execute(
        """
        SELECT * FROM checklist_documentos
        WHERE postulante_id=%s ORDER BY id
    """,
        (id,),
    )
    items = cur.fetchall()
    total = len(items)
    entregados = sum(1 for i in items if i["entregado"])

    cur.close()
    conn.close()
    return render_template(
        "postulantes/checklist.html",
        p=p,
        items=items,
        total=total,
        entregados=entregados,
    )


@bp_post.route("/checklist/guardar/<int:item_id>", methods=["POST"])
def guardar_item(item_id):
    d = request.get_json()
    entregado = True if d.get("entregado") else False
    conn = get_connection()
    cur = conn.cursor()
    try:
        if "archivo" in d:
            cur.execute(
                "UPDATE checklist_documentos SET archivo=NULL WHERE id=%s", (item_id,)
            )
            conn.commit()
            return jsonify({"ok": True})
        elif entregado:
            cur.execute(
                """
                UPDATE checklist_documentos
                SET entregado=%s, tipo_doc=%s, detalle=%s, observacion=%s, fecha_entrega=%s
                WHERE id=%s
            """,
                (
                    entregado,
                    d.get("tipo_doc", ""),
                    d.get("detalle", ""),
                    d.get("observacion", ""),
                    d.get("fecha_entrega") or None,
                    item_id,
                ),
            )
        else:
            cur.execute(
                """
                UPDATE checklist_documentos
                SET entregado=FALSE, fecha_entrega=NULL
                WHERE id=%s
            """,
                (item_id,),
            )
        conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        cur.close()
        conn.close()


@bp_post.route("/checklist/agregar/<int:postulante_id>", methods=["POST"])
def agregar_item(postulante_id):
    """Agregar documento personalizado (ej: sílabo con detalle específico)."""
    d = request.get_json()
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO checklist_documentos (postulante_id, documento, es_silabo, detalle)
            VALUES (%s, %s, %s, %s)
        """,
            (
                postulante_id,
                d.get("documento", ""),
                bool(d.get("es_silabo", False)),
                d.get("detalle", ""),
            ),
        )
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid})
    except Exception as e:
        conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        cur.close()
        conn.close()


@bp_post.route("/checklist/eliminar/<int:item_id>", methods=["POST"])
def eliminar_item(item_id):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM checklist_documentos WHERE id=%s", (item_id,))
        conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        cur.close()
        conn.close()


@bp_post.route("/checklist/upload/<int:item_id>", methods=["POST"])
def upload_item_file(item_id):
    """Sube archivo para un item del checklist y actualiza el registro."""
    import uuid

    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No se encontró archivo"}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"ok": False, "error": "No se seleccionó archivo"}), 400

    ext = file.filename.rsplit(".", 1)[1].lower() if "." in file.filename else "jpg"
    if ext not in {
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "csv",
    }:
        return jsonify({"ok": False, "error": "Tipo de archivo no permitido"}), 400

    try:
        folder = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "static", "uploads"
        )
        os.makedirs(folder, exist_ok=True)

        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT postulante_id FROM checklist_documentos WHERE id=%s", (item_id,)
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            conn.close()
            return jsonify({"ok": False, "error": "Item no encontrado"}), 404

        filename = f"item_{item_id}_{uuid.uuid4().hex[:8]}.{ext}"
        filepath = os.path.join(folder, filename)
        file.save(filepath)

        cur.execute(
            """
            UPDATE checklist_documentos
            SET archivo=%s
            WHERE id=%s
        """,
            (filename, item_id),
        )
        conn.commit()

        # Obtener el item actualizado para devolver estado completo
        cur.execute(
            """
            SELECT id, documento, archivo, es_silabo, detalle, tipo_doc, entregado, observacion, fecha_entrega
            FROM checklist_documentos WHERE id=%s
        """,
            (item_id,),
        )
        item_actualizado = cur.fetchone()
        cur.close()
        conn.close()

        return jsonify(
            {
                "ok": True,
                "filename": filename,
                "url": f"/uploads/{filename}",
                "es_imagen": ext in {"png", "jpg", "jpeg", "gif", "webp"},
                "item": item_actualizado,
            }
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp_post.route("/checklist/item/<int:item_id>")
def get_checklist_item(item_id):
    """Obtiene un item individual del checklist."""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT id, documento, archivo, es_silabo, detalle, tipo_doc, entregado, observacion, fecha_entrega
        FROM checklist_documentos WHERE id=%s
    """,
        (item_id,),
    )
    item = cur.fetchone()
    cur.close()
    conn.close()
    if not item:
        return jsonify({"ok": False, "error": "No encontrado"}), 404
    return jsonify({"ok": True, "item": item})


# ── RECEPCIONES DE DOCUMENTOS ─────────────────────────────────────


@bp_post.route("/checklist/recepciones/<int:documento_id>")
def get_recepciones(documento_id):
    """Obtiene el historial de recepciones de un documento."""
    try:
        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            """
            SELECT id, area, fecha_recepcion, observaciones, registrado_por, created_at
            FROM checklist_recepciones
            WHERE documento_id = %s
            ORDER BY fecha_recepcion DESC, id DESC
        """,
            (documento_id,),
        )
        recepciones = cur.fetchall()
        cur.close()
        conn.close()
        return jsonify({"ok": True, "recepciones": recepciones})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp_post.route("/checklist/recepciones", methods=["POST"])
def registrar_recepcion():
    """Registra una nueva recepcion de documento."""
    d = request.get_json()
    documento_id = d.get("documento_id")
    area = d.get("area", "Oficina").strip()
    fecha = d.get("fecha_recepcion")
    observaciones = d.get("observaciones", "").strip()

    if not documento_id or not fecha:
        return jsonify({"ok": False, "error": "Documento y fecha requeridos"}), 400

    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO checklist_recepciones (documento_id, area, fecha_recepcion, observaciones, registrado_por)
            VALUES (%s, %s, %s, %s, %s)
        """,
            (
                documento_id,
                area,
                fecha,
                observaciones or None,
                session.get("usuario_nombre"),
            ),
        )
        conn.commit()
        recepcion_id = cur.lastrowid
        cur.close()
        conn.close()
        return jsonify({"ok": True, "id": recepcion_id})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@bp_post.route("/checklist/recepciones/<int:recepcion_id>", methods=["DELETE"])
def eliminar_recepcion(recepcion_id):
    """Elimina un registro de recepcion."""
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM checklist_recepciones WHERE id=%s", (recepcion_id,))
        conn.commit()
        cur.close()
        conn.close()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ── EDITAR POSTULANTE ──────────────────────────────────────────────

