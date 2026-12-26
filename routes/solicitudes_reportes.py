# routes/solicitudes_reportes.py
"""Consolidado, historial y récord de notas."""

from flask import (
    jsonify,
    send_file,
)
from db.conexion import get_connection
from config import now_pe
import html
from routes.solicitudes import bp, logger


@bp.route("/consolidado-excel/<int:id>")
def consolidado_excel(id):
    """Genera y descarga un Excel con el consolidado de convalidacion."""
    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*,
                   COALESCE(p.apellidos_nombres, '') AS nombre,
                   COALESCE(p.dni, '') AS dni,
                   COALESCE(p.programa, '') AS programa,
                   COALESCE(p.institucion_procedencia, '') AS institucion,
                   COALESCE(p.modalidad_admision, '') AS modalidad,
                   COALESCE(c.nombre, '') AS carrera_nombre
              FROM solicitudes s
              LEFT JOIN postulantes p ON s.postulante_id = p.id
              LEFT JOIN carreras c ON s.carrera_id = c.id
             WHERE s.id = %s
        """,
            (id,),
        )
        sol = cur.fetchone()
        if not sol:
            return "Solicitud no encontrada", 404

        cur.execute(
            """
            SELECT cp_externo.ciclo,
                   cp_externo.codigo,
                   cp_externo.nombre_curso,
                   cp_externo.creditos,
                   COALESCE(cp_externo.prerrequisito, '') AS prerrequisito,
                   CASE sc.estado
                       WHEN 'convalidado' THEN cp_local.nombre_curso
                       WHEN 'examen_suficiencia' THEN 'Examen Suficiencia'
                       WHEN 'pendiente' THEN sc.periodo_lectivo
                   END AS convalidacion,
                   cp_local.creditos AS cred,
                   sc.nota,
                   COALESCE(sc.estado, 'sin_validar') AS estado,
                   COALESCE(sc.periodo_lectivo, '') AS periodo_lectivo
              FROM solicitud_cursos sc
              LEFT JOIN cursos_plan cp_externo ON sc.curso_local_id = cp_externo.id
              LEFT JOIN cursos_plan cp_local ON sc.curso_externo_id = cp_local.id
             WHERE sc.solicitud_id = %s
               AND sc.curso_local_id IS NOT NULL
             ORDER BY cp_externo.ciclo, cp_externo.codigo ASC
        """,
            (id,),
        )
        cursos = cur.fetchall()

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Consolidado"

        title_font = Font(bold=True, size=14, color="1F3864")
        subtitle_font = Font(bold=True, size=11, color="1F3864")
        header_font = Font(bold=True, size=10, color="FFFFFF")
        normal_font = Font(size=10)
        bold_font = Font(bold=True, size=10)
        total_font = Font(bold=True, size=11, color="1F3864")

        header_fill = PatternFill("solid", fgColor="1F3864")
        section_fill = PatternFill("solid", fgColor="D9E2F0")
        light_gray_fill = PatternFill("solid", fgColor="F2F2F2")

        thin_border = Border(
            left=Side(style="thin", color="999999"),
            right=Side(style="thin", color="999999"),
            top=Side(style="thin", color="999999"),
            bottom=Side(style="thin", color="999999"),
        )
        center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
        left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)

        # Colores por periodo
        period_palette = [
            "D6EAF8",
            "D5F5E3",
            "FDEBD0",
            "E8DAEF",
            "FADBD8",
            "D1F2EB",
            "FCF3CF",
            "F5CBA7",
            "AED6F1",
            "A9DFBF",
        ]
        distinct_periodos = {}
        period_idx = 0
        for c in cursos:
            p = c.get("periodo_lectivo", "") or ""
            if p and p not in distinct_periodos:
                distinct_periodos[p] = period_palette[period_idx % len(period_palette)]
                period_idx += 1

        # ── TITULO ──
        ws.merge_cells("A1:J1")
        ws["A1"] = "REPORTE DE CONVALIDACIÓN"
        ws["A1"].font = title_font
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

        # ── CABECERA ──
        row = 3
        for lbl, val in [
            ("Estudiante:", sol.get("nombre", "")),
            ("Modalidad:", sol.get("modalidad", "")),
        ]:
            ws.cell(row=row, column=1, value=lbl).font = bold_font
            ws.cell(row=row, column=2, value=val).font = normal_font
            row += 1

        ws.cell(row=row, column=1, value="Código:").font = bold_font
        ws.cell(row=row, column=2, value=sol.get("codigo", "")).font = normal_font
        row += 1
        ws.cell(row=row, column=1, value="IES:").font = bold_font
        ws.cell(row=row, column=2, value=sol.get("institucion", "")).font = normal_font
        row += 1
        ws.cell(row=row, column=1, value="PLAN DE ESTUDIOS:").font = bold_font
        ws.cell(
            row=row, column=2, value=sol.get("carrera_nombre", "")
        ).font = subtitle_font
        row += 2

        # ── ENCABEZADOS DE TABLA ──
        # Secciones: Ext (1-5) | Convalidables (6-8) | Estado (9) | Periodo (10)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        ws.cell(row=row, column=1, value="ASIGNATURAS DEL PLAN EXTERNO").font = Font(
            bold=True, size=10, color="1F3864"
        )
        ws.cell(row=row, column=1).fill = section_fill
        ws.cell(row=row, column=1).alignment = center_align
        for c in range(1, 6):
            ws.cell(row=row, column=c).border = thin_border
            ws.cell(row=row, column=c).fill = section_fill

        ws.merge_cells(start_row=row, start_column=6, end_row=row, end_column=8)
        ws.cell(row=row, column=6, value="CONVALIDACIÓN").font = Font(
            bold=True, size=10, color="1F3864"
        )
        ws.cell(row=row, column=6).fill = section_fill
        ws.cell(row=row, column=6).alignment = center_align
        for c in range(6, 9):
            ws.cell(row=row, column=c).border = thin_border
            ws.cell(row=row, column=c).fill = section_fill

        row += 1

        # Sub-encabezados
        sub_headers = [
            "CICLO",
            "CÓDIGO",
            "NOMBRE DEL CURSO",
            "CRÉD.",
            "PRERREQ.",
            "NOMBRE DEL CURSO",
            "CRÉD.",
            "NOTA",
        ]
        for i, h in enumerate(sub_headers, 1):
            c = ws.cell(row=row, column=i, value=h)
            c.font = header_font
            c.fill = header_fill
            c.alignment = center_align
            c.border = thin_border

        ws.row_dimensions[row].height = 30
        row += 1

        # ── DATOS ──
        data_start = row
        total_creditos = 0
        for idx, c in enumerate(cursos):
            cred_local = c.get("creditos", 0) or 0
            total_creditos += cred_local
            estado = c.get("estado", "sin_validar")

            # Period fill
            periodo = c.get("periodo_lectivo", "") or ""
            period_fill = None
            if periodo and periodo in distinct_periodos:
                period_fill = PatternFill("solid", fgColor=distinct_periodos[periodo])

            for col in range(1, 9):
                ws.cell(row=row, column=col).border = thin_border

            ws.cell(row=row, column=1, value=c.get("ciclo", "")).font = normal_font
            ws.cell(row=row, column=1).alignment = center_align
            ws.cell(row=row, column=2, value=c.get("codigo", "")).font = normal_font
            ws.cell(row=row, column=2).alignment = center_align
            ws.cell(
                row=row, column=3, value=c.get("nombre_curso", "")
            ).font = normal_font
            ws.cell(row=row, column=3).alignment = left_align
            ws.cell(
                row=row, column=4, value=cred_local if cred_local else "-"
            ).font = normal_font
            ws.cell(row=row, column=4).alignment = center_align
            ws.cell(
                row=row, column=5, value=c.get("prerrequisito", "")
            ).font = normal_font
            ws.cell(row=row, column=5).alignment = center_align

            ws.cell(
                row=row, column=6, value=c.get("convalidacion", "")
            ).font = normal_font
            ws.cell(row=row, column=6).alignment = left_align
            cred_ext = c.get("cred", 0) or 0
            ws.cell(
                row=row, column=7, value=cred_ext if cred_ext else "-"
            ).font = normal_font
            ws.cell(row=row, column=7).alignment = center_align

            # Nota: solo para convalidados
            if estado == "convalidado":
                nota = c.get("nota")
                try:
                    nota_val = float(nota) if nota is not None else None
                except (ValueError, TypeError):
                    nota_val = None
                nota_str = (
                    str(int(nota_val))
                    if nota_val is not None and nota_val == int(nota_val)
                    else (str(nota_val) if nota_val is not None else "-")
                )
            else:
                nota_str = "-"
            nota_cell = ws.cell(row=row, column=8, value=nota_str)
            nota_cell.font = normal_font
            nota_cell.alignment = center_align

            # Aplicar color de periodo si existe
            if period_fill:
                for col in range(1, 9):
                    ws.cell(row=row, column=col).fill = period_fill
            elif idx % 2 == 1:
                for col in range(1, 9):
                    ws.cell(row=row, column=col).fill = light_gray_fill

            row += 1

        # ── TOTAL ──
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        ws.cell(row=row, column=1, value="TOTAL DE CRÉDITOS DEL PROGRAMA:")
        ws.cell(row=row, column=1).font = total_font
        ws.cell(row=row, column=1).alignment = Alignment(
            horizontal="right", vertical="center"
        )
        ws.cell(row=row, column=1).border = thin_border
        for c in range(2, 9):
            ws.cell(row=row, column=c).border = thin_border

        ws.merge_cells(start_row=row, start_column=6, end_row=row, end_column=7)
        ws.cell(row=row, column=6, value=total_creditos)
        ws.cell(row=row, column=6).font = total_font
        ws.cell(row=row, column=6).alignment = center_align
        ws.cell(row=row, column=8).border = thin_border

        # ── ANCHO DE COLUMNAS ──
        col_widths = [8, 12, 38, 9, 16, 38, 9, 8]
        for i, w in enumerate(col_widths, 1):
            ws.column_dimensions[chr(64 + i)].width = w

        # ── CONGELAR ENCABEZADOS ──
        ws.freeze_panes = f"A{data_start}"

        # ── CONFIGURACIÓN DE IMPRESIÓN ──
        ws.sheet_properties.pageSetUpPr = (
            openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)
        )
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.page_setup.orientation = "landscape"

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        nombre_archivo = f"Reporte_Convalidacion_{sol.get('codigo', 'sin_codigo')}.xlsx"

        return send_file(
            buf,
            as_attachment=True,
            download_name=nombre_archivo,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    except Exception as e:
        logger.error("Error en descarga Excel solicitud: %s", e, exc_info=True)
        return "Error interno al generar el archivo Excel", 500
    finally:
        cur.close()
        conn.close()


@bp.route("/consolidado-preview/<int:id>")
def consolidado_preview(id):
    """Genera el consolidado de convalidacion en HTML (para preview en iframe)"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*,
                   COALESCE(p.apellidos_nombres, '') AS nombre,
                   COALESCE(p.dni, '') AS dni,
                   COALESCE(p.programa, '') AS programa,
                   COALESCE(p.institucion_procedencia, '') AS institucion,
                   COALESCE(p.modalidad_admision, '') AS modalidad,
                   COALESCE(c.nombre, '') AS carrera_nombre,
                   pe.nombre_plan AS plan_nombre
              FROM solicitudes s
              LEFT JOIN postulantes p ON s.postulante_id = p.id
              LEFT JOIN carreras c ON s.carrera_id = c.id
              LEFT JOIN planes_estudio pe ON s.plan_externo_id = pe.id
             WHERE s.id = %s
        """,
            (id,),
        )
        sol = cur.fetchone()
        if not sol:
            return (
                '<div style="padding:2rem;text-align:center;color:#dc2626;">Solicitud no encontrada</div>',
                404,
            )

        cur.execute(
            """
            SELECT cp_externo.ciclo,
                   cp_externo.codigo,
                   cp_externo.nombre_curso,
                   cp_externo.creditos,
                   COALESCE(cp_externo.prerrequisito, '') AS prerrequisito,
                   CASE sc.estado
                       WHEN 'convalidado' THEN cp_local.nombre_curso
                       WHEN 'examen_suficiencia' THEN 'Examen Suficiencia'
                       WHEN 'pendiente' THEN sc.periodo_lectivo
                   END AS convalidacion,
                   cp_local.creditos AS cred,
                   sc.nota,
                   COALESCE(sc.estado, 'sin_validar') AS estado,
                   COALESCE(sc.periodo_lectivo, '') AS periodo_lectivo
              FROM solicitud_cursos sc
              LEFT JOIN cursos_plan cp_externo ON sc.curso_local_id = cp_externo.id
              LEFT JOIN cursos_plan cp_local ON sc.curso_externo_id = cp_local.id
             WHERE sc.solicitud_id = %s
               AND sc.curso_local_id IS NOT NULL
             ORDER BY cp_externo.ciclo, cp_externo.codigo ASC
        """,
            (id,),
        )
        cursos = cur.fetchall()

        total_creditos = sum(c.get("creditos", 0) or 0 for c in cursos)

        # Colores por periodo
        period_palette = [
            "D6EAF8",
            "D5F5E3",
            "FDEBD0",
            "E8DAEF",
            "FADBD8",
            "D1F2EB",
            "FCF3CF",
            "F5CBA7",
            "AED6F1",
            "A9DFBF",
        ]
        distinct_periodos = {}
        period_idx = 0
        for c in cursos:
            p = c.get("periodo_lectivo", "") or ""
            if p and p not in distinct_periodos:
                distinct_periodos[p] = period_palette[period_idx % len(period_palette)]
                period_idx += 1

        def _e(v):
            if v is None:
                return ""
            return html.escape(str(v))
        period_css = ""
        for p, bg in distinct_periodos.items():
            safe_p = _e(p.replace("-", "").replace("/", ""))
            period_css += f".period-{safe_p} {{ background:#{bg}; }}\n"

        html_out = f"""
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:Arial,sans-serif; font-size:9px; background:#fff; }}
.container {{ width:210mm; min-height:297mm; margin:0 auto; padding:8mm 7mm; background:white; }}
.header {{ text-align:center; margin-bottom:6px; border-bottom:2px solid #1F3864; padding-bottom:5px; }}
.header h1 {{ color:#1F3864; font-size:13px; margin-bottom:2px; }}
.header h2 {{ color:#4a7cc7; font-size:9px; font-weight:normal; }}
.info-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:3px 20px; margin-bottom:8px; font-size:8.5px; }}
.info-item {{}}
.info-label {{ font-weight:bold; color:#555; }}
table {{ width:100%; border-collapse:collapse; margin-bottom:6px; font-size:7.5px; }}
th {{ background:#1F3864; color:white; padding:3px 2px; text-align:center; font-weight:600; font-size:7px; }}
td {{ padding:2px 3px; border:1px solid #ccc; }}
.num {{ text-align:center; }}
{period_css}
.footer {{ text-align:center; font-size:6.5px; color:#888; margin-top:8px; padding-top:4px; border-top:1px solid #eee; }}
@page {{ size:A4; margin:0; }}
</style>
<div class="container">
  <div class="header">
    <h1>REPORTE DE CONVALIDACIÓN</h1>
    <h2>{_e(sol.get("carrera_nombre", ""))}</h2>
  </div>

  <div class="info-grid">
    <div class="info-item"><span class="info-label">Estudiante:</span> {_e(sol["nombre"])}</div>
    <div class="info-item"><span class="info-label">Modalidad:</span> {_e(sol["modalidad"])}</div>
    <div class="info-item"><span class="info-label">Código:</span> {_e(sol["codigo"])}</div>
    <div class="info-item"><span class="info-label">IES:</span> {_e(sol["institucion"])}</div>
    <div class="info-item"><span class="info-label">Plan de estudios:</span> {_e(sol.get("carrera_nombre", ""))}</div>
    <div class="info-item"><span class="info-label">Plan externo:</span> {_e(sol.get("plan_nombre", ""))}</div>
  </div>

  <table>
    <thead>
      <tr>
        <th colspan="5" style="background:#D9E2F0;color:#1F3864;font-size:8px;">ASIGNATURAS DEL PLAN EXTERNO</th>
        <th colspan="3" style="background:#D9E2F0;color:#1F3864;font-size:8px;border-left:2px solid #fff;">CONVALIDACIÓN</th>
      </tr>
      <tr>
        <th style="width:5%;">Ciclo</th>
        <th style="width:9%;">Código</th>
        <th style="width:28%;">Nombre del curso</th>
        <th style="width:6%;">Créd.</th>
        <th style="width:12%;">Prerreq.</th>
        <th style="width:30%;">Nombre del curso</th>
        <th style="width:6%;">Créd.</th>
        <th style="width:6%;">Nota</th>
      </tr>
    </thead>
    <tbody>
"""
        for c in cursos:
            estado = c.get("estado", "sin_validar")
            periodo = c.get("periodo_lectivo", "") or ""
            period_class = (
                f"period-{_e(periodo.replace('-', '').replace('/', ''))}"
                if periodo and periodo in distinct_periodos
                else ""
            )

            if estado == "convalidado":
                nota = c.get("nota")
                try:
                    nota_val = float(nota) if nota is not None else None
                except (ValueError, TypeError):
                    nota_val = None
                if nota_val is not None:
                    nota_display = (
                        int(nota_val) if nota_val == int(nota_val) else nota_val
                    )
                    nota_html = (
                        f'<span style="color:#16a34a;font-weight:bold;">{nota_display}</span>'
                        if nota_val >= 11
                        else f'<span style="color:#dc2626;font-weight:bold;">{nota_display}</span>'
                    )
                else:
                    nota_html = "-"
            else:
                nota_html = "-"

            cred_ext = c.get("cred", 0) or 0

            html_out += f"""
      <tr class="{_e(period_class)}">
        <td class="num">{_e(c.get("ciclo", ""))}</td>
        <td class="num">{_e(c.get("codigo", ""))}</td>
        <td>{_e(c.get("nombre_curso", ""))}</td>
        <td class="num">{c.get("creditos") if c.get("creditos") else "-"}</td>
        <td class="num">{_e(c.get("prerrequisito", ""))}</td>
        <td>{_e(c.get("convalidacion", ""))}</td>
        <td class="num">{cred_ext if cred_ext else "-"}</td>
        <td class="num">{nota_html}</td>
      </tr>"""

        html_out += f"""
    </tbody>
  </table>

  <div style="text-align:right;font-weight:bold;font-size:10px;padding:6px 0;border-top:1px solid #ddd;margin-top:6px;">
    TOTAL DE CRÉDITOS DEL PROGRAMA: <span style="color:#1F3864;">{total_creditos}</span>
  </div>

  <div class="footer">
    Sistema de Convalidaciones UAI - Generado: {now_pe().strftime("%d/%m/%Y %H:%M")}
  </div>
</div>"""

        return html_out, 200, {"Content-Type": "text/html; charset=utf-8"}

    except Exception as e:
        logger.error("Error en consolidado_preview: %s", e, exc_info=True)
        return "Error interno al generar el preview", 500
    finally:
        cur.close()
        conn.close()


@bp.route("/historial/<int:id>")
def historial_solicitud(id):
    """Devuelve el historial completo de una solicitud"""
    from flask import session

    es_admin = session.get("usuario_rol") == "admin"
    if not es_admin:
        return jsonify({"ok": False, "error": "Acceso no autorizado"}), 403

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT l.fecha, l.accion, l.descripcion,
                   COALESCE(u.nombre_completo, l.usuario_dni, '—') AS usuario_nombre
            FROM logs_sistema l
            LEFT JOIN usuarios u ON l.usuario_id = u.id
            WHERE l.entidad_id = %s AND l.modulo = 'solicitudes'
            ORDER BY l.fecha DESC
        """,
            (id,),
        )
        logs = cur.fetchall()
        for log in logs:
            log["fecha"] = (
                log["fecha"].strftime("%d/%m/%Y %H:%M") if log["fecha"] else None
            )
        return jsonify({"ok": True, "logs": logs})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/record-notas/<int:id>")
def record_notas(id):
    """Genera el record de notas del plan externo en HTML (para preview en iframe)"""
    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*, COALESCE(p.apellidos_nombres,'') AS nombre,
                   COALESCE(p.dni,'') AS dni, COALESCE(p.programa,'') AS programa,
                   COALESCE(p.institucion_procedencia,'') AS institucion,
                   pe.nombre_plan AS plan_nombre, pe.periodo_academico
             FROM solicitudes s
             LEFT JOIN postulantes p ON s.postulante_id = p.id
             LEFT JOIN planes_estudio pe ON s.plan_externo_id = pe.id
             WHERE s.id = %s
        """,
            (id,),
        )
        sol = cur.fetchone()

        if not sol:
            return (
                '<div style="padding:2rem;text-align:center;color:#dc2626;">Solicitud no encontrada</div>',
                404,
            )

        _oc = "CASE cp_e.ciclo WHEN 'I' THEN 1 WHEN 'II' THEN 2 WHEN 'III' THEN 3 WHEN 'IV' THEN 4 WHEN 'V' THEN 5 WHEN 'VI' THEN 6 WHEN 'VII' THEN 7 WHEN 'VIII' THEN 8 WHEN 'IX' THEN 9 WHEN 'X' THEN 10 END"
        cur.execute(
            f"""
            SELECT cp_e.ciclo, cp_e.codigo AS curso_codigo, 
                   cp_e.nombre_curso, cp_e.creditos,
                   COALESCE(sc.nota::TEXT, '') AS nota,
                   COALESCE(sc.estado, 'sin_validar') AS estado
            FROM cursos_plan cp_e
            LEFT JOIN solicitud_cursos sc ON sc.curso_externo_id = cp_e.id AND sc.solicitud_id = %s
            WHERE cp_e.plan_id = %s
            ORDER BY {_oc},
                     cp_e.nombre_curso
        """,
            (
                id,
                sol.get("plan_externo_id"),
            ),
        )
        cursos = cur.fetchall()

        cursos_por_ciclo = {}
        for c in cursos:
            ciclo = c.get("ciclo", "X")
            if ciclo not in cursos_por_ciclo:
                cursos_por_ciclo[ciclo] = []
            cursos_por_ciclo[ciclo].append(c)

        total_creditos = sum(c.get("creditos", 0) for c in cursos)

        # Obtener ultimo usuario que registro notas
        cur.execute(
            """
            SELECT u.nombre_completo, sc.fecha_registro
            FROM solicitud_cursos sc
            LEFT JOIN usuarios u ON sc.usuario_id = u.id
            WHERE sc.solicitud_id = %s AND sc.usuario_id IS NOT NULL
            ORDER BY sc.fecha_registro DESC
            LIMIT 1
        """,
            (id,),
        )
        ultimo_registro = cur.fetchone()
        ultimo_notas = ""
        if ultimo_registro and ultimo_registro.get("nombre_completo"):
            fecha_ult = (
                ultimo_registro["fecha_registro"].strftime("%d/%m/%Y %H:%M")
                if ultimo_registro.get("fecha_registro")
                else ""
            )
            ultimo_notas = f" - Ultimo registro de notas por: {html.escape(ultimo_registro['nombre_completo'])} {html.escape(fecha_ult)}"

        def _e(v):
            if v is None:
                return ""
            return html.escape(str(v))
        html_out = f"""
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: Arial, sans-serif; font-size: 10px; background: #fff; }}
.record-container {{
  width: 210mm; min-height: 297mm; margin: 0 auto; padding: 10mm 8mm; background: white; 
}}
.header {{ text-align: center; margin-bottom: 8px; border-bottom: 2px solid #1F3864; padding-bottom: 6px; }}
.header h1 {{ color: #1F3864; font-size: 14px; margin-bottom: 3px; }}
.header h2 {{ color: #4a7cc7; font-size: 10px; }}
.info-grid {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 4px; margin-bottom: 10px; font-size: 9px; }}
.info-item {{ }}
.info-label {{ font-weight: bold; color: #555; }}
table {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; font-size: 8px; }}
th {{ background: #1F3864; color: white; padding: 3px 2px; text-align: center; font-weight: 600; }}
td {{ padding: 2px; border: 1px solid #ddd; }}
tr:nth-child(even) {{ background: #f9f9f9; }}
td:nth-child(1), td:nth-child(2), td:nth-child(5), td:nth-child(6), td:nth-child(7) {{ text-align: center; }}
td:nth-child(3), td:nth-child(4) {{ text-align: left; }}
.nota-aprobado {{ color: #16a34a; font-weight: bold; }}
.nota-desaprobado {{ color: #dc2626; font-weight: bold; }}
.total {{ text-align: right; font-weight: bold; font-size: 10px; padding: 6px 0; border-top: 1px solid #ddd; margin-top: 6px; }}
.footer {{ text-align: center; font-size: 7px; color: #888; margin-top: 10px; padding-top: 6px; border-top: 1px solid #eee; }}
@page {{ size: A4; margin: 0; }}
</style>
<div class="record-container">
  <div class="header">
    <h1>RECORD DE NOTAS</h1>
    <h2>{_e(sol["institucion"] or "Institucion de origen")}</h2>
  </div>
  
  <div class="info-grid">
    <div class="info-item"><span class="info-label">Estudiante:</span> {_e(sol["nombre"])}</div>
    <div class="info-item"><span class="info-label">DNI:</span> {_e(sol["dni"])}</div>
    <div class="info-item"><span class="info-label">Programa:</span> {_e(sol["programa"])}</div>
    <div class="info-item"><span class="info-label">N° Solicitud:</span> {_e(sol["codigo"])}</div>
    <div class="info-item"><span class="info-label">Plan:</span> {_e(sol["plan_nombre"] or "-")}</div>
    <div class="info-item"><span class="info-label">Periodo:</span> {_e(sol["periodo_academico"] or "-")}</div>
  </div>
  
  <table>
    <thead>
      <tr>
        <th style="width:3%;">N°</th>
        <th style="width:5%;">Ciclo</th>
        <th style="width:8%;">Codigo</th>
        <th>Curso</th>
        <th style="width:5%;">Cred.</th>
        <th style="width:6%;">Nota</th>
      </tr>
    </thead>
    <tbody>
"""

        nro = 1
        for ciclo in ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]:
            if ciclo in cursos_por_ciclo:
                for c in cursos_por_ciclo[ciclo]:
                    nota = c.get("nota")
                    try:
                        nota_val = float(nota) if nota else None
                    except (ValueError, TypeError):
                        nota_val = None
                    if nota_val is not None:
                        nota_display = (
                            int(nota_val) if nota_val == int(nota_val) else nota_val
                        )
                        nota_html = (
                            f'<span class="nota-aprobado">{nota_display}</span>'
                            if nota_val >= 11
                            else f'<span class="nota-desaprobado">{nota_display}</span>'
                        )
                    else:
                        nota_html = "-"

                    html_out += f"""
      <tr>
        <td>{nro}</td>
        <td>{_e(c.get("ciclo", ""))}</td>
        <td>{_e(c.get("curso_codigo", ""))}</td>
        <td>{_e(c.get("nombre_curso", ""))}</td>
        <td>{c.get("creditos", 0)}</td>
        <td>{nota_html}</td>
      </tr>"""
                    nro += 1

        html_out += f"""
    </tbody>
  </table>
  
  <div class="total">Total Creditos: <strong>{total_creditos}</strong></div>
  
  <div class="footer">
    Sistema de Convalidaciones UAI - Generado: {now_pe().strftime("%d/%m/%Y %H:%M")}{_e(ultimo_notas)}
  </div>
</div>"""

        return html_out, 200, {"Content-Type": "text/html; charset=utf-8"}

    except Exception as e:
        logger.error("Error en record_notas: %s", e, exc_info=True)
        return "Error interno al generar el record de notas", 500
    finally:
        cur.close()
        conn.close()


@bp.route("/record-notas-pdf/<int:id>")
def record_notas_pdf(id):
    """Descarga el record de notas como PDF"""
    import io
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import (
        SimpleDocTemplate,
        Table,
        TableStyle,
        Paragraph,
        Spacer,
    )
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch

    conn = get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            """
            SELECT s.*, COALESCE(p.apellidos_nombres,'') AS nombre,
                   COALESCE(p.dni,'') AS dni, COALESCE(p.programa,'') AS programa,
                   COALESCE(p.institucion_procedencia,'') AS institucion,
                   pe.nombre_plan AS plan_nombre, pe.periodo_academico
             FROM solicitudes s
             LEFT JOIN postulantes p ON s.postulante_id = p.id
             LEFT JOIN planes_estudio pe ON s.plan_externo_id = pe.id
             WHERE s.id = %s
        """,
            (id,),
        )
        sol = cur.fetchone()

        if not sol:
            return "Solicitud no encontrada", 404

        _oc = "CASE cp_e.ciclo WHEN 'I' THEN 1 WHEN 'II' THEN 2 WHEN 'III' THEN 3 WHEN 'IV' THEN 4 WHEN 'V' THEN 5 WHEN 'VI' THEN 6 WHEN 'VII' THEN 7 WHEN 'VIII' THEN 8 WHEN 'IX' THEN 9 WHEN 'X' THEN 10 END"
        cur.execute(
            f"""
            SELECT cp_e.ciclo, cp_e.codigo AS curso_codigo, 
                   cp_e.nombre_curso, cp_e.creditos,
                   COALESCE(sc.nota::TEXT, '') AS nota
            FROM cursos_plan cp_e
            LEFT JOIN solicitud_cursos sc ON sc.curso_externo_id = cp_e.id AND sc.solicitud_id = %s
            WHERE cp_e.plan_id = %s
            ORDER BY {_oc},
                     cp_e.nombre_curso
        """,
            (id, sol.get("plan_externo_id")),
        )
        cursos = cur.fetchall()

        # Obtener ultimo usuario que registro notas
        cur.execute(
            """
            SELECT u.nombre_completo, sc.fecha_registro
            FROM solicitud_cursos sc
            LEFT JOIN usuarios u ON sc.usuario_id = u.id
            WHERE sc.solicitud_id = %s AND sc.usuario_id IS NOT NULL
            ORDER BY sc.fecha_registro DESC
            LIMIT 1
        """,
            (id,),
        )
        ultimo_registro = cur.fetchone()
        ultimo_notas_pdf = ""
        if ultimo_registro and ultimo_registro.get("nombre_completo"):
            fecha_ult = (
                ultimo_registro["fecha_registro"].strftime("%d/%m/%Y %H:%M")
                if ultimo_registro.get("fecha_registro")
                else ""
            )
            ultimo_notas_pdf = f" - Ultimo registro de notas por: {html.escape(ultimo_registro['nombre_completo'])} {html.escape(fecha_ult)}"

        cur.close()
        conn.close()

        buffer = io.BytesIO()
        # A4: 210mm x 297mm
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            topMargin=0.5 * inch,
            bottomMargin=0.5 * inch,
            leftMargin=0.6 * inch,
            rightMargin=0.6 * inch,
        )
        elements = []
        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            "Title",
            parent=styles["Heading1"],
            fontSize=14,
            alignment=1,
            textColor=colors.HexColor("#1F3864"),
        )
        subtitle_style = ParagraphStyle(
            "Subtitle",
            parent=styles["Heading2"],
            fontSize=11,
            alignment=1,
            textColor=colors.HexColor("#4a7cc7"),
        )
        normal_style = styles["Normal"]

        elements.append(Paragraph("RECORD DE NOTAS", title_style))
        elements.append(
            Paragraph(sol.get("institucion") or "Institución de Origen", subtitle_style)
        )
        elements.append(Spacer(1, 0.3 * inch))

        info_data = [
            ["Estudiante:", sol.get("nombre", ""), "DNI:", sol.get("dni", "")],
            [
                "Programa:",
                sol.get("programa", ""),
                "N° Solicitud:",
                sol.get("codigo", ""),
            ],
            [
                "Plan Estudios:",
                sol.get("plan_nombre") or "-",
                "Periodo:",
                sol.get("periodo_academico") or "-",
            ],
        ]
        info_table = Table(
            info_data, colWidths=[1.2 * inch, 2.3 * inch, 1 * inch, 2 * inch]
        )
        info_table.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                    ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#555")),
                    ("TEXTCOLOR", (2, 0), (2, -1), colors.HexColor("#555")),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(info_table)
        elements.append(Spacer(1, 0.2 * inch))

        table_data = [["N°", "Ciclo", "Código", "Curso", "Créd.", "Nota"]]
        nro = 1
        for c in cursos:
            nota = c.get("nota")
            nota_str = str(nota) if nota else "-"
            table_data.append(
                [
                    str(nro),
                    c.get("ciclo", ""),
                    c.get("curso_codigo", ""),
                    Paragraph(c.get("nombre_curso", "")[:45], normal_style),
                    str(c.get("creditos", 0)),
                    nota_str,
                ]
            )
            nro += 1

        cursos_table = Table(
            table_data,
            colWidths=[
                0.4 * inch,
                0.5 * inch,
                0.8 * inch,
                3.5 * inch,
                0.5 * inch,
                0.6 * inch,
            ],
        )
        cursos_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3864")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("ALIGN", (3, 0), (3, -1), "LEFT"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#f9f9f9")],
                    ),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(cursos_table)

        total_creditos = sum(c.get("creditos", 0) for c in cursos)
        elements.append(Spacer(1, 0.2 * inch))
        elements.append(
            Paragraph(f"<b>Total Créditos:</b> {total_creditos}", normal_style)
        )
        elements.append(Spacer(1, 0.3 * inch))
        elements.append(
            Paragraph(
                f"Documento generado automáticamente - Sistema de Convalidaciones UAI - {now_pe().strftime('%d/%m/%Y %H:%M')}{ultimo_notas_pdf}",
                ParagraphStyle(
                    "Footer", fontSize=8, alignment=1, textColor=colors.grey
                ),
            )
        )

        doc.build(elements)
        buffer.seek(0)

        nombre = sol.get('nombre')
        nombre_archivo = f"Record_Notas_{(nombre or 'sin_nombre').replace(' ', '_')}_{sol.get('dni', '')}.pdf"

        return send_file(
            buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=nombre_archivo,
        )

    except Exception as e:
        logger.error("Error en record_notas_pdf: %s", e, exc_info=True)
        return "Error interno al generar el PDF de notas", 500
    finally:
        cur.close()
        conn.close()
