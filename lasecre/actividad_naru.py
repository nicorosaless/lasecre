"""Preguntas de los hilos vigilados, compartidas con las tarjetas del bot."""
from datetime import datetime, timedelta, timezone

from lasecre import tarjetas
from lasecre.avisos import sin_codigos
from lasecre.chat_app import tapar_tokens


def _limpiar(texto):
    return tapar_tokens(sin_codigos(str(texto)))[:1200]


def pendientes(raiz):
    desde = datetime.now(timezone.utc) - timedelta(days=7)
    hilos = []
    for fila in tarjetas.Libro(raiz).pendientes("necesito", desde):
        c = fila.contexto
        if c.get("clase") != "hilo" or fila.estado not in ("pregunta", "aprobacion"):
            continue
        peticion = c.get("peticion") or {}
        preguntas = [{"id": p["id"], "texto": _limpiar(p["pregunta"]),
                      "opciones": [_limpiar(o["etiqueta"]) for o in p.get("opciones", [])]}
                     for p in peticion.get("preguntas", [])]
        hilos.append({"id": c["threadId"], "titulo": _limpiar(c["titulo"]),
                      "enlace": c.get("enlace", ""), "estado": fila.estado,
                      "peticion": peticion.get("requestId", ""), "preguntas": preguntas})
    return {"ok": True, "hilos": hilos}


def responder(raiz, datos, cliente=None):
    """El móvil solo elige entre opciones guardadas o escribe texto. Sin permisos de T3."""
    from lasecre import botones, modulo

    fachada = modulo.api("t3")
    if fachada is None:
        return 404, {"ok": False, "error": "Esta secre no tiene T3"}
    aviso_t3, t3 = fachada.aviso_t3, fachada.t3
    if not isinstance(datos, dict) or not isinstance(datos.get("id"), str):
        return 400, {"ok": False, "error": "Falta el hilo"}
    clave = aviso_t3.clave(datos["id"])
    libro = tarjetas.Libro(raiz)
    fila = libro.buscar(clave)
    if not fila or fila.estado != "pregunta" or fila.contexto.get("clase") != "hilo":
        return 409, {"ok": False, "error": "El hilo ya no espera respuesta"}
    peticion = fila.contexto.get("peticion") or {}
    preguntas = peticion.get("preguntas", [])
    if not preguntas or not peticion.get("requestId") or datos.get("peticion") != peticion["requestId"]:
        return 409, {"ok": False, "error": "La pregunta ha cambiado"}
    respuestas = datos.get("respuestas")
    if not isinstance(respuestas, dict) or set(respuestas) != {p["id"] for p in preguntas}:
        return 400, {"ok": False, "error": "Contesta todas las preguntas"}
    valores = {}
    for p in preguntas:
        valor = respuestas[p["id"]]
        opciones = p.get("opciones", [])
        if type(valor) is int and 0 <= valor < len(opciones):
            valores[p["id"]] = opciones[valor]["valor"]
        elif isinstance(valor, str) and valor.strip() and len(valor) <= 2000:
            valores[p["id"]] = valor.strip()
        else:
            return 400, {"ok": False, "error": "Respuesta no válida"}
    try:
        # T3 valida el requestId, incluso si se resolvió en otro canal.
        (cliente or t3.T3Mcp(t3.token())).llamar("t3_pending_request", action="respond",
            threadId=datos["id"], requestId=peticion["requestId"], answers=valores)
    except Exception:
        return 502, {"ok": False, "error": "No se pudo confirmar la respuesta en T3. Actualiza el hilo."}
    with libro.cerrojo():
        actual = libro.buscar(clave)
        if actual and actual.contexto.get("peticion") == peticion:
            libro.resolver(clave)
            botones.Botones(raiz).gastar_tarjeta(clave, datetime.now(timezone.utc))
    return 200, {"ok": True}
