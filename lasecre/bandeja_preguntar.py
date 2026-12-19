"""Preguntar desde la Bandeja (contrato de la app §1.3): una respuesta de solo lectura.

«¿Qué me falta entregar esta semana?» se contesta con lo que ya hay en la caja,
sin herramientas y con una sola llamada al modelo:

1. El contexto se arma sin modelo: los avisos abiertos (`pagina_aviso.api`) y
   los plazos que no han vencido (`plazos_app.plazos`), recortados, cada uno
   con su id y, si lleva fecha, con su fuente y si está confirmada.
2. El modelo (`lasecre.modelo_directo`, con su respaldo) responde en Markdown y
   cierra con una línea `FUENTES: id, id`. Esa línea no llega a la app: se
   quita del texto y sale como evento `fuentes`, solo con ids que estaban en
   el contexto (un id inventado no se enseña).
3. `responder` da los eventos del SSE en orden: `delta`, `fuentes`, `fin` o
   `error` (en palabras para la persona).

No envía, no borra y no cambia nada. Si la respuesta propone hacer algo, eso
va por el chat y las aprobaciones de siempre. Solo biblioteca estándar.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from lasecre.instancia import zona_local

MAX_PREGUNTA = 1000
MAX_AVISOS = 40
MAX_PLAZOS = 25
MARCA = "FUENTES:"


class PreguntaInvalida(ValueError):
    pass


def validar(pregunta) -> str:
    if not isinstance(pregunta, str) or not pregunta.strip():
        raise PreguntaInvalida("«pregunta» es el texto de la pregunta")
    pregunta = " ".join(pregunta.split())
    if len(pregunta) > MAX_PREGUNTA:
        raise PreguntaInvalida(f"la pregunta va hasta {MAX_PREGUNTA} caracteres")
    return pregunta


def _corto(texto, tope: int) -> str:
    texto = " ".join(str(texto or "").split())
    return texto if len(texto) <= tope else texto[: tope - 1] + "…"


def contexto(raiz: Path, ahora: datetime | None = None) -> tuple[str, set[str]]:
    """El texto que lee el modelo y los ids que puede citar."""
    from lasecre import eventos, pagina_aviso, plazos_app

    ahora = ahora or datetime.now(timezone.utc)
    libro = eventos.Libro(raiz)
    filas = libro.recientes(limite=pagina_aviso.LIMITE_MAX, activos=False)
    avisos = pagina_aviso.api(filas, bot="", estado="abiertos", ahora=ahora,
                              leidos=libro.leidos([f.short_id for f in filas]))["avisos"]
    lineas, ids = ["## Avisos abiertos de la Bandeja"], set()
    for a in avisos[:MAX_AVISOS]:
        ids.add(a["id"])
        partes = [f"[{a['id']}] {_corto(a['titulo_completo'], 160)}"]
        if a.get("de"):
            partes.append(f"de {_corto(a['de'], 60)}")
        if a.get("resumen"):
            partes.append(_corto(a["resumen"], 200))
        if a.get("vence"):
            confirmado = "confirmado" if a.get("plazo_confirmado") else "sin confirmar"
            partes.append(f"vence {a['vence']} (fuente: {a['vence_fuente']}; {confirmado})")
        etiquetas = [n for n, si in (("sin leer", not a.get("leido")),
                                     ("pide respuesta", a.get("pide_respuesta")),
                                     ("vigilando", a.get("vigilando"))) if si]
        if etiquetas:
            partes.append(", ".join(etiquetas))
        lineas.append("- " + " — ".join(partes))
    if len(lineas) == 1:
        lineas.append("- (ninguno)")
    lineas.append("")
    lineas.append("## Plazos que no han vencido")
    puestos = 0
    for p in plazos_app.plazos(raiz, ahora)["plazos"]:
        if p.get("vencido") or puestos >= MAX_PLAZOS:
            continue
        puestos += 1
        ids.add(str(p["id"]))
        confirmado = "confirmado" if p.get("plazo_confirmado") else "sin confirmar"
        lineas.append(f"- [{p['id']}] {_corto(p.get('titulo'), 160)} — {p.get('fecha') or 'sin fecha'} "
                      f"(fuente: {_corto(p.get('fuente_nombre') or p.get('fuente'), 60)}; {confirmado})")
    if not puestos:
        lineas.append("- (ninguno)")
    return "\n".join(lineas), ids


def mensajes(pregunta: str, texto_contexto: str, ahora: datetime) -> list[dict]:
    from zoneinfo import ZoneInfo

    hoy = ahora.astimezone(zona_local())
    sistema = (
        "Respondes desde la Bandeja de la app, en español, en segunda persona y en Markdown "
        "corto (frases o una lista breve). Solo puedes usar lo que hay en el contexto: si no "
        "está, dilo. No inventes fechas: cada fecha que des sale de una línea del contexto, con "
        "su fuente, y si está «sin confirmar», dilo. Escribe las fechas enteras («el lunes 21 de "
        "diciembre»). No puedes hacer nada: si algo pide actuar, sugiere decírselo a la secre en "
        f"el chat. Termina siempre con una línea «{MARCA} id1, id2» con los ids entre corchetes "
        "que has mirado para responder (o vacía si ninguno).\n\n"
        f"Ahora es {hoy:%Y-%m-%d %H:%M} (Europa/Madrid).\n\n{texto_contexto}")
    return [{"role": "system", "content": sistema}, {"role": "user", "content": pregunta}]


def _ids_citados(cola: str, validos: set[str]) -> list[str]:
    vistos: list[str] = []
    for crudo in re.split(r"[,\s]+", cola):
        id_ = crudo.strip().strip("[]().`*").removeprefix("ev_")
        if id_ in validos and id_ not in vistos:
            vistos.append(id_)
    return vistos


def responder(modelo, pregunta: str, raiz: Path,
              ahora: datetime | None = None) -> Iterator[tuple[str, dict]]:
    """Los eventos del SSE. Cerrar el generador corta la llamada al modelo."""
    from lasecre import modelo_directo

    ahora = ahora or datetime.now(timezone.utc)
    if modelo is None:
        yield "error", {"mensaje": "No tengo un modelo configurado para responder."}
        return
    try:
        texto_contexto, validos = contexto(raiz, ahora)
    except Exception:  # noqa: BLE001
        yield "error", {"mensaje": "No he podido leer la Bandeja; vuelve a probar."}
        return
    acumulado, enviado, marca_en = "", 0, -1
    flujo = modelo.stream(mensajes(pregunta, texto_contexto, ahora))
    try:
        for trozo in flujo:
            acumulado += trozo
            if marca_en < 0:
                marca_en = acumulado.find(MARCA)
            # Sin la marca, se retiene lo justo para no partirla por la mitad.
            hasta = marca_en if marca_en >= 0 else max(enviado, len(acumulado) - len(MARCA) + 1)
            if hasta > enviado:
                yield "delta", {"texto": acumulado[enviado:hasta]}
                enviado = hasta
    except modelo_directo.ModeloCaido as caida:
        yield "error", {"mensaje": str(caida)}
        return
    finally:
        flujo.close()
    if marca_en < 0 and len(acumulado) > enviado:
        yield "delta", {"texto": acumulado[enviado:]}
    if not acumulado.strip():
        yield "error", {"mensaje": "El modelo no ha dicho nada; vuelve a probar."}
        return
    cola = acumulado[marca_en + len(MARCA):] if marca_en >= 0 else ""
    citados = _ids_citados(cola, validos)
    if citados:
        yield "fuentes", {"ids": citados}
    yield "fin", {}


__all__ = ["MARCA", "PreguntaInvalida", "contexto", "mensajes", "responder", "validar"]
