# routes/seguridad.py
"""
Control de acceso centralizado: todo requiere sesión salvo lo declarado público.
"""

import posixpath

from flask import flash, jsonify, redirect, request, session, url_for

from routes.auth import tiene_modulo

PUBLICOS = {
    "home",
    "health",
    "auth.login",
    "auth.logout",
    "auth.demo_login",  # responde 404 si DEMO_ENABLED no está activo
    "auth.ping",
    "solicitudes.confirmar_solicitud",  # enlaces enviados al postulante
    "solicitudes.rechazar_solicitud",
}

# blueprint -> (módulos que permiten consultar, módulos que permiten modificar)
MODULOS = {
    "solicitudes": (("solicitudes", "postulantes", "reportes"), ("solicitudes",)),
    "generar_word": (("solicitudes", "reportes"), ("solicitudes",)),
    "postulantes": (("postulantes",), ("postulantes",)),
    "planes": (("planes", "solicitudes"), ("planes",)),
    "reportes": (("reportes",), ("reportes",)),
}

# Excepciones: endpoint -> módulos permitidos
EXCEPCIONES = {
    "planes.importar": ("planes", "solicitudes"),  # se usa desde convalidación
}


def _quiere_json():
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or request.headers.get("Accept") == "application/json"
        or request.is_json
        or "/api/" in request.path
    )


def _denegar(mensaje, codigo):
    if _quiere_json():
        return jsonify({"ok": False, "error": mensaje}), codigo
    if codigo == 401:
        return redirect(url_for("auth.login"))
    flash(mensaje, "danger")
    return redirect(url_for("dashboard.index"))


def controlar_acceso():
    endpoint = request.endpoint
    if endpoint is None or endpoint in PUBLICOS:
        return None

    if endpoint == "static":
        # Los archivos subidos no son públicos; el CSS e imágenes del sitio sí
        nombre = posixpath.normpath((request.view_args or {}).get("filename", ""))
        if not nombre.lower().startswith("uploads"):
            return None

    if not session.get("usuario_id"):
        return _denegar("Inicia sesión para continuar", 401)

    if session.get("primer_acceso") and endpoint != "auth.cambiar_contrasena":
        if _quiere_json():
            return _denegar("Debes cambiar tu contraseña", 403)
        return redirect(url_for("auth.cambiar_contrasena"))

    regla = MODULOS.get(request.blueprint)
    if regla:
        consulta, modifica = regla
        permitidos = EXCEPCIONES.get(endpoint) or (
            consulta if request.method in ("GET", "HEAD", "OPTIONS") else modifica
        )
        if not any(tiene_modulo(m) for m in permitidos):
            return _denegar("No tienes acceso a este módulo", 403)
    return None
