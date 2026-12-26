# routes/solicitudes.py — Schema v2
# Lógica de negocio movida a services/solicitud_service.py
from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    jsonify,
    session,
)
from routes.logger import registrar
from routes.auth import modulo_requerido
from routes.generar_word import invalidar_cache
from services import solicitud_service as service
from services.solicitud_service import get_solicitud_completa
from db.conexion import get_connection
import base64
import secrets
import logging
from config import now_pe
import html

logger = logging.getLogger(__name__)


def generar_codigo_local(anio, facultad_codigo="FCS"):
    """Genera codigo correlativo por facultad. Ej: IC-CONVALIDACION-FCS-001-2026"""
    from db.conexion import fetch_one

    INICIO_POR_FACULTAD = {
        "FICA": 200,
        "FCS": 800,
    }
    inicio = INICIO_POR_FACULTAD.get(facultad_codigo, 1)

    try:
        row = fetch_one(
            "SELECT codigo FROM solicitudes WHERE codigo LIKE %s ORDER BY codigo DESC LIMIT 1",
            (f"IC-CONVALIDACION-{facultad_codigo}-%-{anio}",),
        )
        if not row:
            return f"IC-CONVALIDACION-{facultad_codigo}-{inicio:03d}-{anio}"
        codigo = row.get("codigo") if isinstance(row, dict) else (row[0] if row else "")
        if not codigo:
            return f"IC-CONVALIDACION-{facultad_codigo}-{inicio:03d}-{anio}"
        seq = int(codigo.split("-")[2]) + 1
        return f"IC-CONVALIDACION-{facultad_codigo}-{seq:03d}-{anio}"
    except Exception:
        return f"IC-CONVALIDACION-{facultad_codigo}-{inicio:03d}-{anio}"


bp = Blueprint("solicitudes", __name__)

CICLOS = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]
PERIODOS = [
    "2025-1",
    "2025-2",
    "2026-1",
    "2026-2",
    "2027-1",
    "2027-2",
    "2028-1",
    "2028-2",
]
# Alias para compatibilidad
generar_codigo = generar_codigo_local
get_planes_por_tipo = service.get_planes_por_tipo
get_cursos_plan = service.get_cursos_plan
buscar_postulante = service.buscar_postulante


def _get_s_basico(id):
    """Obtiene datos básicos de la solicitud + postulante para las etapas."""
    return get_solicitud_completa(id)


# ─────────────────────────────────────────────────────────────────
# LISTA
# ─────────────────────────────────────────────────────────────────


@bp.route("/")
@modulo_requerido("solicitudes")
def index():
    page = max(1, int(request.args.get("page", 1)))
    per_page = min(50, max(10, int(request.args.get("per_page", 20))))
    offset = (page - 1) * per_page

    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    cur.execute("SELECT COUNT(*) as total FROM solicitudes")
    total = cur.fetchone()["total"]
    total_pages = (total + per_page - 1) // per_page

    cur.execute(
        """
        SELECT s.id, s.codigo, s.fecha_emision, s.estado, s.fecha_registro, s.confirmado,
               s.plan_externo_id, s.fecha_confirmacion, s.estado_confirmacion, s.observacion,
               COALESCE(p.apellidos_nombres,'Sin nombre') AS nombre,
               COALESCE(p.dni,'—')      AS dni,
               COALESCE(p.programa,'—') AS programa,
               COALESCE(p.correo,'') AS correo,
               COALESCE(p.celular,'') AS celular
        FROM solicitudes s
        LEFT JOIN postulantes p ON s.postulante_id = p.id
        ORDER BY s.fecha_registro DESC
        LIMIT %s OFFSET %s
    """,
        (per_page, offset),
    )
    solicitudes = cur.fetchall()
    cur.close()
    conn.close()
    return render_template(
        "solicitudes/lista.html",
        solicitudes=solicitudes,
        page=page,
        per_page=per_page,
        total=total,
        total_pages=total_pages,
    )


# ─────────────────────────────────────────────────────────────────
# VER DETALLE
# ─────────────────────────────────────────────────────────────────


@bp.route("/ver/<int:id>")
def ver(id):
    try:
        s = get_solicitud_completa(id)
        if not s:
            flash("Solicitud no encontrada.", "danger")
            return redirect(url_for("solicitudes.index"))
        return render_template("solicitudes/detalle.html", s=s)
    except Exception as e:
        import traceback

        traceback.print_exc()
        flash(f"Error al cargar detalle: {e}", "danger")
        return redirect(url_for("solicitudes.index"))


# ─────────────────────────────────────────────────────────────────
# NUEVA SOLICITUD
# ─────────────────────────────────────────────────────────────────


@bp.route("/nueva", methods=["GET", "POST"])
def nueva():
    if request.method == "POST":
        data = request.form
        anio = data.get("anio", str(now_pe().year))

        postulante_id = data.get("postulante_id") or None
        if postulante_id:
            try:
                postulante_id = int(postulante_id)
            except Exception:
                postulante_id = None

        if not postulante_id:
            dni_val = data.get("dni", "").strip()
            if dni_val:
                conn_p = get_connection()
                cur_p = conn_p.cursor(dictionary=True)
                cur_p.execute(
                    "SELECT id FROM postulantes WHERE dni=%s LIMIT 1", (dni_val,)
                )
                row_p = cur_p.fetchone()
                if row_p:
                    postulante_id = row_p["id"]
                cur_p.close()
                conn_p.close()

        if postulante_id:
            conn_dup = get_connection()
            cur_dup = conn_dup.cursor(dictionary=True)
            cur_dup.execute(
                "SELECT id, codigo FROM solicitudes WHERE postulante_id=%s LIMIT 1",
                (postulante_id,),
            )
            dup = cur_dup.fetchone()
            cur_dup.close()
            conn_dup.close()
            if dup:
                flash(
                    f"Este postulante ya tiene la solicitud {dup['codigo']} registrada.",
                    "warning",
                )
                return redirect(url_for("solicitudes.nueva"))

        # Si viene carrera_id del formulario, actualizar sesión
        carrera_id = data.get("carrera_id")
        periodo_selected = data.get("periodo", "")
        if carrera_id:
            try:
                conn_c = get_connection()
                cur_c = conn_c.cursor(dictionary=True)
                cur_c.execute(
                    """
                    SELECT c.*, f.nombre AS facultad_nombre, f.codigo AS facultad_codigo,
                           cp.costo_convalidacion, cp.costo_examen
                    FROM carreras c
                    JOIN facultades f ON c.facultad_id = f.id
                    LEFT JOIN carreras_periodos cp ON cp.carrera_id = c.id AND cp.periodo=%s
                    WHERE c.id=%s
                """,
                    (periodo_selected, int(carrera_id)),
                )
                carrera = cur_c.fetchone()
                if carrera:
                    session["carrera_id"] = carrera["id"]
                    session["carrera_nombre"] = carrera["nombre"]
                    session["facultad_nombre"] = carrera["facultad_nombre"]
                    session["facultad_codigo"] = carrera["facultad_codigo"]
                    session["periodo"] = periodo_selected
                    session["costo_credito_carrera"] = float(
                        carrera["costo_convalidacion"] or 60
                    )
                    session["costo_examen_carrera"] = float(
                        carrera["costo_examen"] or 130
                    )
                cur_c.close()
                conn_c.close()
            except Exception:
                logging.getLogger(__name__).warning("Error ignorado", exc_info=True)

        carrera_id = session.get("carrera_id")

        facultad_codigo = session.get("facultad_codigo", "FCS")
        codigo = generar_codigo(anio, facultad_codigo)

        costo_cred = session.get(
            "costo_credito_carrera", float(data.get("costo_credito", 60))
        )
        costo_exam = session.get(
            "costo_examen_carrera", float(data.get("costo_examen", 130))
        )

        conn = get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                INSERT INTO solicitudes (codigo, postulante_id, carrera_id, fecha_emision, observacion, costo_credito, costo_examen)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
                (
                    codigo,
                    postulante_id,
                    carrera_id,
                    now_pe().strftime("%Y-%m-%d"),
                    data.get("observacion", ""),
                    costo_cred,
                    costo_exam,
                ),
            )
            conn.commit()
            nuevo_id = cur.lastrowid
            if not nuevo_id:
                flash(f"Solicitud creada — {codigo} (ID: {nuevo_id})", "success")
                return redirect(url_for("solicitudes.index"))
            registrar("crear", "solicitudes", f"Solicitud creada: {codigo}", nuevo_id)
            flash(f"Solicitud creada — {codigo}", "success")
            return redirect(url_for("solicitudes.convalidar", id=nuevo_id))
        except Exception as e:
            conn.rollback()
            flash(f"Error: {str(e)}", "danger")
        finally:
            cur.close()
            conn.close()

    anio_actual = now_pe().year
    facultad_codigo = session.get("facultad_codigo", "FCS")
    codigo_preview = generar_codigo(anio_actual, facultad_codigo)
    costo_credito_default = session.get("costo_credito_carrera", 60)
    costo_examen_default = session.get("costo_examen_carrera", 130)
    carrera_nombre = session.get("carrera_nombre", "")
    carrera_id_session = session.get("carrera_id")
    facultad_nombre = session.get("facultad_nombre", "")

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT c.id, c.nombre, cp.costo_convalidacion, cp.costo_examen,
               cp.periodo, f.nombre AS facultad_nombre
        FROM carreras c
        JOIN facultades f ON c.facultad_id = f.id
        JOIN carreras_periodos cp ON cp.carrera_id = c.id
        WHERE c.estado = 'activo'
        ORDER BY cp.periodo, f.nombre, c.nombre
    """)
    carreras = cur.fetchall()
    cur.execute("""
        SELECT DISTINCT cp.periodo FROM carreras_periodos cp
        JOIN carreras c ON cp.carrera_id = c.id
        WHERE c.estado='activo' AND cp.periodo IS NOT NULL AND cp.periodo != ''
        ORDER BY cp.periodo DESC
    """)
    periodos = [r["periodo"] for r in cur.fetchall()]
    cur.close()
    conn.close()

    return render_template(
        "solicitudes/formulario.html",
        anio_actual=anio_actual,
        codigo_preview=codigo_preview,
        costo_credito_default=costo_credito_default,
        costo_examen_default=costo_examen_default,
        carrera_nombre=carrera_nombre,
        carrera_id_session=carrera_id_session,
        facultad_nombre=facultad_nombre,
        carreras=carreras,
        periodos=periodos,
    )


# ─────────────────────────────────────────────────────────────────
# EDITAR SOLICITUD
# ─────────────────────────────────────────────────────────────────


@bp.route("/editar/<int:id>", methods=["GET", "POST"])
def editar(id):
    s = _get_s_basico(id)
    if not s:
        flash("No encontrado.", "danger")
        return redirect(url_for("solicitudes.index"))

    if request.method == "POST":
        data = request.form
        conn = get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                UPDATE solicitudes
                SET fecha_emision=%s, observacion=%s,
                    costo_credito=%s, costo_examen=%s
                WHERE id=%s
            """,
                (
                    data.get("fecha_emision") or now_pe().strftime("%Y-%m-%d"),
                    data.get("observacion", ""),
                    float(data.get("costo_credito", 60)),
                    float(data.get("costo_examen", 130)),
                    id,
                ),
            )
            conn.commit()
            invalidar_cache(id)
            registrar("editar", "solicitudes", f"Solicitud editada: id={id}", id)
            flash("Datos actualizados.", "success")
            return redirect(url_for("solicitudes.ver", id=id))
        except Exception as e:
            conn.rollback()
            flash(f"Error: {str(e)}", "danger")
        finally:
            cur.close()
            conn.close()

    return render_template("solicitudes/formulario.html", s=s, editando=True)


# ─────────────────────────────────────────────────────────────────
# CONVALIDACIÓN DE CURSOS
# ─────────────────────────────────────────────────────────────────


@bp.route("/convalidar/<int:id>")
def convalidar(id):
    try:
        s = get_solicitud_completa(id)
        if not s:
            flash("Solicitud no encontrada.", "danger")
            return redirect(url_for("solicitudes.index"))
        return render_template("solicitudes/convalidacion.html", s=s)
    except Exception as e:
        import traceback

        traceback.print_exc()
        flash(f"Error al cargar convalidación: {e}", "danger")
        return redirect(url_for("solicitudes.index"))


@bp.route("/guardar-convalidacion/<int:id>", methods=["POST"])
def guardar_convalidacion(id):
    data = request.get_json()
    conn = None
    cur = None
    try:
        conn = get_connection()
        cur = conn.cursor()
        usuario_id = session.get("usuario_id")
        # Actualizar planes seleccionados
        cur.execute(
            """
            UPDATE solicitudes SET plan_local_id=%s, plan_externo_id=%s WHERE id=%s
        """,
            (data.get("plan_local_id"), data.get("plan_externo_id"), id),
        )

        # Reemplazar cursos
        cur.execute("DELETE FROM solicitud_cursos WHERE solicitud_id=%s", (id,))
        for item in data.get("cursos", []):
            cur.execute(
                """
                INSERT INTO solicitud_cursos
                    (solicitud_id, curso_local_id, curso_externo_id, nota, estado, periodo_lectivo, usuario_id, fecha_registro)
                VALUES (%s,%s,%s,%s,%s,%s,%s,NOW())
            """,
                (
                    id,
                    item["curso_local_id"],
                    item.get("curso_externo_id"),
                    item.get("nota"),
                    item.get("estado", "pendiente"),
                    item.get("periodo_lectivo"),
                    usuario_id,
                ),
            )

        conn.commit()
        invalidar_cache(id)
        registrar("editar", "solicitudes", f"Cursos guardados en solicitud id={id}", id)
        return jsonify({"ok": True})
    except Exception as e:
        if conn:
            conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.route("/curso/eliminar/<int:curso_id>", methods=["POST"])
def eliminar_curso(curso_id):
    conn = None
    cur = None
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT solicitud_id FROM solicitud_cursos WHERE id=%s", (curso_id,)
        )
        row = cur.fetchone()
        cur.execute("DELETE FROM solicitud_cursos WHERE id=%s", (curso_id,))
        conn.commit()
        if row:
            invalidar_cache(row[0])
        return jsonify({"ok": True})
    except Exception as e:
        if conn:
            conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.route("/curso/editar/<int:curso_id>", methods=["POST"])
def editar_curso(curso_id):
    data = request.get_json()
    conn = None
    cur = None
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT solicitud_id FROM solicitud_cursos WHERE id=%s", (curso_id,)
        )
        row = cur.fetchone()
        usuario_id = session.get("usuario_id")
        cur.execute(
            """
            UPDATE solicitud_cursos
            SET nota=%s, periodo_lectivo=%s, usuario_id=%s, fecha_registro=NOW()
            WHERE id=%s
        """,
            (data.get("nota"), data.get("periodo_lectivo"), usuario_id, curso_id),
        )
        conn.commit()
        if row:
            invalidar_cache(row[0])
        return jsonify({"ok": True})
    except Exception as e:
        if conn:
            conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


# ─────────────────────────────────────────────────────────────────
# APIs
# ─────────────────────────────────────────────────────────────────


@bp.route("/api/buscar-postulante")
def api_buscar_postulante():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify([])
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    like = f"%{q}%"
    cur.execute(
        """
        SELECT id, codigo, apellidos_nombres, dni, programa, sexo,
               modalidad_estudios, modalidad_admision, semestre_academico,
               turno, asesora, correo, celular, institucion_procedencia
        FROM postulantes
        WHERE apellidos_nombres ILIKE %s OR dni ILIKE %s OR codigo ILIKE %s OR programa ILIKE %s
        LIMIT 10
    """,
        (like, like, like, like),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify(rows)


@bp.route("/api/planes-por-tipo")
def api_planes_por_tipo():
    try:
        return jsonify(get_planes_por_tipo())
    except Exception as e:
        import logging
        logging.getLogger(__name__).exception("Error en api_planes_por_tipo")
        return jsonify({"error": str(e), "locales": [], "externos": []}), 500


@bp.route("/api/cursos-plan/<int:plan_id>")
def api_cursos_plan(plan_id):
    return jsonify(get_cursos_plan(plan_id))


@bp.route("/eliminar/<int:id>", methods=["POST"])
def eliminar(id):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM solicitudes WHERE id=%s", (id,))
        conn.commit()
        invalidar_cache(id)
        registrar("eliminar", "solicitudes", f"Solicitud eliminada: id={id}", id)
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/api/verificar-duplicado")
def verificar_duplicado():
    postulante_id = request.args.get("postulante_id", type=int)
    excluir_id = request.args.get("excluir_id", type=int)
    if not postulante_id:
        return jsonify({"existe": False})
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    sql = "SELECT s.id, s.codigo FROM solicitudes s WHERE s.postulante_id=%s"
    params = [postulante_id]
    if excluir_id:
        sql += " AND s.id != %s"
        params.append(excluir_id)
    cur.execute(sql, params)
    row = cur.fetchone()
    cur.close()
    conn.close()
    return jsonify({"existe": bool(row), "solicitud": row})


@bp.route("/api/cursos-guardados/<int:id>")
def api_cursos_guardados(id):
    """Devuelve los cursos guardados de una solicitud para precargar la convalidación."""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(
        """
        SELECT sc.curso_local_id, sc.curso_externo_id, sc.nota, sc.estado, sc.periodo_lectivo
        FROM solicitud_cursos sc
        WHERE sc.solicitud_id = %s
    """,
        (id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify(rows)


@bp.route("/marcar-emitido/<int:id>", methods=["POST"])
def marcar_emitido(id):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE solicitudes SET estado='emitido' WHERE id=%s", (id,))
        conn.commit()
        usuario_nombre = session.get("usuario_nombre", "—")
        registrar(
            "emitir",
            "solicitudes",
            f"Solicitud emitida por {usuario_nombre}: id={id}",
            id,
        )
        flash("Solicitud marcada como emitida.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error: {str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("solicitudes.ver", id=id))


@bp.route("/enviar-correo/<int:id>", methods=["POST"])
def enviar_correo(id):
    from routes.correos import enviar_correo as enviar_email
    from routes.generar_word import generar_pdf

    data = request.get_json() or {}
    destinatario = data.get("correo", "").strip()
    asunto = data.get("asunto", f"Resolucion de Convalidacion - Solicitud {id}")
    mensaje = data.get("mensaje", "")
    adjuntar_pdf = data.get("adjuntar_pdf", True)
    remitente_id = data.get("remitente_id")

    if not destinatario or "@" not in destinatario:
        return jsonify({"ok": False, "error": "Correo invalido"})

    conn = None
    cur = None
    try:
        conn = get_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute(
            """
            SELECT s.*, COALESCE(p.apellidos_nombres,'') AS nombre,
                   COALESCE(p.correo,'') AS correo_postulant,
                   COALESCE(p.programa,'') AS programa
            FROM solicitudes s
            LEFT JOIN postulantes p ON s.postulante_id = p.id
            WHERE s.id=%s
        """,
            (id,),
        )
        sol = cur.fetchone()

        if not sol:
            return jsonify({"ok": False, "error": "Solicitud no encontrada"})

        if sol["estado"] != "emitido":
            return jsonify(
                {"ok": False, "error": "Solo se pueden enviar solicitudes emitidas"}
            )

        buffer_pdf, nombre_adjunto = generar_pdf(id)
        buffer_pdf.seek(0)
        ruta_adjunto_suffix = ".pdf"

        import tempfile
        import os

        with tempfile.NamedTemporaryFile(
            suffix=ruta_adjunto_suffix, delete=False
        ) as tmp:
            tmp.write(buffer_pdf.read())
            ruta_adjunto = tmp.name

        token = secrets.token_urlsafe(32)
        base_url = request.host_url.rstrip("/")

        # URL para confirmacion - usar variable de entorno o detectar automaticamente
        confirm_base_url = os.getenv("APP_BASE_URL", base_url)

        url_confirmar = f"{confirm_base_url}/solicitudes/confirmar/{token}"
        url_rechazar = f"{confirm_base_url}/solicitudes/rechazar/{token}"

        cur.execute(
            """
            UPDATE solicitudes 
            SET token_confirmacion = %s, 
                estado_confirmacion = 'pendiente'
            WHERE id = %s
        """,
            (token, id),
        )
        conn.commit()

        template_id = data.get("template_id")
        if template_id:
            cur.execute(
                "SELECT cuerpo FROM plantillas_correo WHERE id=%s AND activo",
                (template_id,),
            )
            row = cur.fetchone()
            cuerpo_base = row["cuerpo"] if row else ""
        else:
            cuerpo_base = html.escape(mensaje)

        def render_html(template, **vars):
            result = template
            for k, v in vars.items():
                safe = str(html.escape(str(v)))
                result = result.replace("@" + k, safe)
                result = result.replace("{{" + k + "}}", safe)
            return result

        cuerpo_plantilla = render_html(
            cuerpo_base,
            codigo=sol["codigo"],
            nombre=sol["nombre"],
            programa=sol["programa"] or "—",
        )

        botones_confirmacion = f'''
        <div style="background: #fffbeb; border: 2px solid #f59e0b; border-radius: 8px; padding: 20px; margin-top: 30px; text-align: center;">
            <p style="font-weight: 600; margin-bottom: 15px; color: #92400e;">¿Esta de acuerdo con esta resolucion?</p>
            <p style="font-size: 13px; color: #666; margin-bottom: 20px;">Haga clic en el boton correspondiente para confirmar o rechazar</p>
            <div style="display: flex; gap: 15px; justify-content: center; flex-wrap: wrap;">
                <a href="{url_confirmar}" style="background: #16a34a; color: white; padding: 12px 25px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px;">✔ Confirmar</a>
                <a href="{url_rechazar}" style="background: #dc2626; color: white; padding: 12px 25px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px;">✕ Rechazar</a>
            </div>
        </div>'''

        cuerpo_html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; color: #333; max-width: 600px; margin: 0 auto;">
            <div style="background: linear-gradient(135deg, #1F3864, #4a7cc7); padding: 20px; text-align: center;">
                <h1 style="color: white; margin: 0; font-size: 24px;">Resolucion de Convalidacion</h1>
            </div>
            <div style="padding: 30px;">
                {cuerpo_plantilla}
                {botones_confirmacion}
            </div>
        </body>
        </html>
        """

        adjuntos = [(ruta_adjunto, nombre_adjunto)] if adjuntar_pdf else None

        resultado = enviar_email(
            destinatario=destinatario,
            asunto=asunto,
            cuerpo_html=cuerpo_html,
            adjuntos=adjuntos,
            usuario_id=session.get("usuario_id"),
            config_id=remitente_id,
        )

        try:
            if os.path.exists(ruta_adjunto):
                os.remove(ruta_adjunto)
        except Exception:
            logging.getLogger(__name__).warning("Error ignorado", exc_info=True)

        if resultado["ok"]:
            registrar(
                "enviar_correo",
                "solicitudes",
                f"Correo enviado a {destinatario} para solicitud {sol['codigo']} con confirmacion",
                id,
            )
            return jsonify({"ok": True})
        else:
            return jsonify(
                {"ok": False, "error": resultado.get("error", "Error desconocido")}
            )

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@bp.route("/correo-preview/<int:id>")
def correo_preview(id):
    """Devuelve los datos para el modal de envio de correo"""
    from routes.correos import get_plantillas
    from routes.generar_word import generar_pdf

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*, COALESCE(p.apellidos_nombres,'') AS nombre,
                   COALESCE(p.correo,'') AS correo_postulant,
                   COALESCE(p.celular,'') AS celular,
                   COALESCE(p.dni,'') AS dni,
                   COALESCE(p.programa,'') AS programa,
                   COALESCE(p.modalidad_estudios,'') AS modalidad,
                   COALESCE(NULLIF(p.institucion_procedencia,''), pe.nombre_plan, '') AS ies_origen
            FROM solicitudes s
            LEFT JOIN postulantes p ON s.postulante_id = p.id
            LEFT JOIN planes_estudio pe ON s.plan_externo_id = pe.id
            WHERE s.id=%s
        """,
            (id,),
        )
        sol = cur.fetchone()

        if not sol:
            return jsonify({"ok": False, "error": "Solicitud no encontrada"})

        if sol["estado"] != "emitido":
            return jsonify(
                {"ok": False, "error": "Solo se pueden enviar solicitudes emitidas"}
            )

        es_admin = session.get("usuario_rol") == "admin"
        usuario_id = session.get("usuario_id")

        if es_admin:
            cur.execute("""
                SELECT c.id, c.correo_remitente, c.nombre_remitente, c.activo, u.nombre_completo as usuario_nombre
                FROM config_correo c
                LEFT JOIN usuarios u ON c.usuario_id = u.id
                WHERE c.correo_remitente!=''
                ORDER BY c.activo DESC, c.fecha_creacion DESC
            """)
            configs = cur.fetchall()
        else:
            cur.execute(
                """
                SELECT id, correo_remitente, nombre_remitente, activo, NULL as usuario_nombre
                FROM config_correo 
                WHERE usuario_id=%s AND correo_remitente!=''
                ORDER BY activo DESC, fecha_creacion DESC
            """,
                (usuario_id,),
            )
            configs = cur.fetchall()

            if not configs:
                cur.execute("""
                    SELECT id, correo_remitente, nombre_remitente, activo, 'Admin' as usuario_nombre
                    FROM config_correo 
                    WHERE activo AND correo_remitente!='' AND usuario_id=1
                    LIMIT 1
                """)
                configs = cur.fetchall()

        plantillas = get_plantillas()

        buffer_pdf, nombre_pdf = generar_pdf(id)
        buffer_pdf.seek(0)
        pdf_base64 = base64.b64encode(buffer_pdf.read()).decode("utf-8")

        fecha = (
            sol["fecha_emision"].strftime("%d/%m/%Y")
            if sol.get("fecha_emision")
            else now_pe().strftime("%d/%m/%Y")
        )

        datos = {
            "codigo": sol["codigo"],
            "nombre": sol["nombre"],
            "dni": sol.get("dni", ""),
            "programa": sol.get("programa", ""),
            "modalidad": sol.get("modalidad", ""),
            "ies_origen": sol.get("ies_origen", ""),
            "fecha": fecha,
            "total_costo": str(sol.get("total_costo", "")),
            "correo": sol["correo_postulant"],
            "celular": sol.get("celular", ""),
        }

        default_html_template = """<p>Hola <strong>@nombre</strong></p><br><br><p>Bienvenido(a) al Sistema de Convalidaciones UAI.</p>
<div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 15px; margin: 20px 0;">
    <p style="margin: 5px 0;"><strong>Codigo de solicitud:</strong> @codigo</p>
    <p style="margin: 5px 0;"><strong>Programa:</strong> @programa</p>
</div>
<p>Su reporte de convalidacion ha sido generado y se encuentra disponible en este correo.</p>
<p><strong>Por favor, revise el documento adjunto.</strong></p>
<p style="margin-top: 25px; color: #666; font-size: 12px;">
    Para cualquier consulta, comunicarse con la oficina de Convalidaciones.<br>
    Saludos cordiales,<br>
    <strong>Sistema de Convalidaciones UAI</strong>
</p>"""

        return jsonify(
            {
                "ok": True,
                "configs": configs,
                "plantillas": [
                    {
                        "id": p["id"],
                        "nombre": p["nombre"],
                        "asunto": p["asunto"],
                        "cuerpo": p["cuerpo"],
                    }
                    for p in plantillas
                ],
                "default_html_template": default_html_template,
                "postulante": {
                    "correo": sol["correo_postulant"],
                    "nombre": sol["nombre"],
                    "codigo": sol["codigo"],
                    "dni": sol.get("dni", ""),
                    "programa": sol.get("programa", ""),
                    "modalidad": sol.get("modalidad", ""),
                },
                "datos": datos,
                "pdf_nombre": nombre_pdf,
                "pdf_preview": pdf_base64,
            }
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})
    finally:
        cur.close()
        conn.close()


@bp.route("/whatsapp-preview/<int:id>")
def whatsapp_preview(id):
    """Devuelve datos para el modal de envío de WhatsApp"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*, COALESCE(p.apellidos_nombres,'') AS nombre,
                   COALESCE(p.correo,'') AS correo_postulant,
                   COALESCE(p.celular,'') AS celular,
                   COALESCE(p.programa,'') AS programa
            FROM solicitudes s
            LEFT JOIN postulantes p ON s.postulante_id = p.id
            WHERE s.id=%s
        """,
            (id,),
        )
        sol = cur.fetchone()

        if not sol:
            return jsonify({"ok": False, "error": "Solicitud no encontrada"})

        if sol["estado"] != "emitido":
            return jsonify(
                {"ok": False, "error": "Solo se pueden enviar solicitudes emitidas"}
            )

        cur.execute(
            """
            SELECT id FROM logs_sistema 
            WHERE modulo='solicitudes' AND entidad_id=%s AND accion='enviar_correo'
            LIMIT 1
        """,
            (id,),
        )
        correo_enviado = cur.fetchone() is not None

        genero = ""
        nombre_parts = sol["nombre"].split(" ")
        if len(nombre_parts) >= 2:
            primer_nombre = nombre_parts[0].lower()
            if primer_nombre.endswith("a") and not primer_nombre.endswith("ea"):
                genero = "a"
            elif primer_nombre.endswith("o") or primer_nombre.endswith("e"):
                genero = "o"
                _ = genero  # reserved

        correo_mensaje = (
            f"y enviada a su correo {sol['correo_postulant']}"
            if sol["correo_postulant"]
            else ""
        )
        _ = correo_mensaje  # reserved

        celular_raw = sol["celular"] or ""
        celular_limpio = "".join(c for c in celular_raw if c.isdigit())
        if celular_limpio.startswith("9") and len(celular_limpio) == 9:
            celular_formato = "51" + celular_limpio
        elif celular_limpio.startswith("51") and len(celular_limpio) >= 11:
            celular_formato = celular_limpio
        else:
            celular_formato = "51" + celular_limpio if len(celular_limpio) >= 9 else ""

        mensaje = f"""Hola {sol["nombre"]},\n\nBienvenido(a) al Sistema de Convalidaciones UAI.\n\n📋 Codigo de solicitud: {sol["codigo"]}\n🎓 Programa: {sol["programa"]}\n\nSu reporte de convalidacion ha sido enviado a su correo electronico registrado: {sol["correo_postulant"]}\n\n📧 Revise su bandeja de entrada (incluyendo spam).\n\nPara cualquier consulta, puede contactarse con la oficina de Convalidaciones.\n\nSaludos cordiales,\nSistema de Convalidaciones UAI"""

        return jsonify(
            {
                "ok": True,
                "postulante": {
                    "nombre": sol["nombre"],
                    "celular": celular_formato,
                    "correo": sol["correo_postulant"],
                    "codigo": sol["codigo"],
                    "programa": sol["programa"],
                    "dni": sol.get("dni", ""),
                },
                "correo_enviado": correo_enviado,
                "mensaje": mensaje,
            }
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})
    finally:
        cur.close()
        conn.close()


@bp.route("/wpp-log/<int:id>", methods=["POST"])
def wpp_log(id):
    """Registra el envío de WhatsApp en logs"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT codigo FROM solicitudes WHERE id=%s", (id,))
        sol = cur.fetchone()
        if sol:
            registrar(
                "enviar_whatsapp",
                "solicitudes",
                f"WhatsApp enviado para solicitud {sol['codigo']}",
                id,
            )
        return jsonify({"ok": True})
    except Exception:
        return jsonify({"ok": False})
    finally:
        cur.close()
        conn.close()


# ===== RUTAS DE CONFIRMACION =====
@bp.route("/confirmar/<token>")
def confirmar_solicitud(token):
    """Procesa la confirmacion de una solicitud via token"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*, p.apellidos_nombres AS nombre, p.correo AS correo_postulant,
                   p.dni, p.programa
            FROM solicitudes s
            LEFT JOIN postulantes p ON s.postulante_id = p.id
            WHERE s.token_confirmacion = %s
        """,
            (token,),
        )
        sol = cur.fetchone()

        if not sol:
            return render_template(
                "solicitudes/confirmacion.html",
                estado="error",
                mensaje="Enlace de confirmacion invalido o expirado.",
            )

        if sol["confirmado"] == 1:
            return render_template(
                "solicitudes/confirmacion.html",
                estado="info",
                mensaje="Esta solicitud ya fue confirmada anteriormente.",
            )

        if sol["confirmado"] == 2:
            return render_template(
                "solicitudes/confirmacion.html",
                estado="info",
                mensaje="Esta solicitud fue rechazada anteriormente.",
            )

        cur.execute(
            """
            UPDATE solicitudes 
            SET confirmado = 1,
                estado_confirmacion = 'aceptado',
                fecha_confirmacion = NOW()
            WHERE id = %s
        """,
            (sol["id"],),
        )
        conn.commit()

        registrar(
            "confirmacion",
            "solicitudes",
            f"Postulante confirmo la solicitud {sol['codigo']}",
            sol["id"],
        )

        return render_template(
            "solicitudes/confirmacion.html",
            estado="success",
            mensaje="Su confirmacion ha sido registrada correctamente.",
            datos=sol,
        )
    except Exception as e:
        return render_template(
            "solicitudes/confirmacion.html",
            estado="error",
            mensaje=f"Error al procesar la confirmacion: {str(e)}",
        )
    finally:
        cur.close()
        conn.close()


@bp.route("/rechazar/<token>", methods=["GET", "POST"])
def rechazar_solicitud(token):
    """Procesa el rechazo de una solicitud via token"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)

    if request.method == "POST":
        motivo = request.form.get("motivo", "").strip()
        cur.execute(
            """
            SELECT s.*, p.apellidos_nombres AS nombre, p.correo AS correo_postulant,
                   p.dni, p.programa
            FROM solicitudes s
            LEFT JOIN postulantes p ON s.postulante_id = p.id
            WHERE s.token_confirmacion = %s
        """,
            (token,),
        )
        sol = cur.fetchone()

        if not sol:
            return render_template(
                "solicitudes/confirmacion.html",
                estado="error",
                mensaje="Enlace de confirmacion invalido o expirado.",
            )

        if sol["confirmado"] in (1, 2):
            return render_template(
                "solicitudes/confirmacion.html",
                estado="info",
                mensaje="Esta solicitud ya fue procesada anteriormente.",
            )

        cur.execute(
            """
            UPDATE solicitudes 
            SET confirmado = 2,
                estado_confirmacion = 'rechazado',
                fecha_confirmacion = NOW(),
                observacion = CONCAT(COALESCE(observacion, ''), ' | Rechazo: ', %s)
            WHERE id = %s
        """,
            (motivo, sol["id"]),
        )
        conn.commit()

        registrar(
            "rechazo",
            "solicitudes",
            f"Postulante rechazo la solicitud {sol['codigo']}. Motivo: {motivo}",
            sol["id"],
        )

        return render_template(
            "solicitudes/confirmacion.html",
            estado="rechazado",
            mensaje="Su rechazo ha sido registrado. Nos pondremos en contacto con usted.",
            datos=sol,
        )

    cur.execute(
        """
        SELECT s.*, p.apellidos_nombres AS nombre, p.correo AS correo_postulant,
               p.dni, p.programa
        FROM solicitudes s
        LEFT JOIN postulantes p ON s.postulante_id = p.id
        WHERE s.token_confirmacion = %s
    """,
        (token,),
    )
    sol = cur.fetchone()

    if not sol:
        return render_template(
            "solicitudes/confirmacion.html",
            estado="error",
            mensaje="Enlace de confirmacion invalido o expirado.",
        )

    if sol["confirmado"] == 1:
        return render_template(
            "solicitudes/confirmacion.html",
            estado="info",
            mensaje="Esta solicitud ya fue confirmada anteriormente.",
        )

    if sol["confirmado"] == 2:
        return render_template(
            "solicitudes/confirmacion.html",
            estado="info",
            mensaje="Esta solicitud fue rechazada anteriormente.",
        )

    cur.close()
    conn.close()
    return render_template("solicitudes/rechazo.html", sol=sol, token=token)


@bp.route("/confirmacion-data/<int:id>")
def confirmacion_data(id):
    """Devuelve los datos de confirmacion de una solicitud"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.id, s.codigo, s.confirmado, s.fecha_confirmacion, s.observacion
            FROM solicitudes s
            WHERE s.id = %s
        """,
            (id,),
        )
        sol = cur.fetchone()

        if not sol:
            return jsonify({"ok": False, "error": "Solicitud no encontrada"})

        fecha_str = ""
        if sol.get("fecha_confirmacion"):
            fecha_str = sol["fecha_confirmacion"].strftime("%d/%m/%Y %H:%M:%S")

        return jsonify(
            {
                "ok": True,
                "codigo": sol["codigo"],
                "confirmado": sol["confirmado"],
                "fecha_confirmacion": fecha_str,
                "observacion": sol.get("observacion") or "",
            }
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})
    finally:
        cur.close()
        conn.close()


# Registra las rutas definidas en solicitudes_reportes.py
from routes import solicitudes_reportes  # noqa: E402,F401
