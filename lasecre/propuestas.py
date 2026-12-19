"""La secre propone vigilar sola: «¿Te aviso cuando conteste Rosa?» (plan-triggers §3.5).

Las propuestas salen de ganchos en el código, nunca del modelo:

| Gancho | Propuesta |
|---|---|
| Sale un correo que espera respuesta (`lazos._espera_respuesta`) | Avísame cuando conteste X |
| La secre apunta un plazo (`plazos_guardar`) | Avísame un día antes |
| La secre crea un evento (`calendario_crear`) | Avísame 30 min antes |
| Una tarea del navegador pasa de 2 min | Avísame cuando acabe |

Cada una es una tarjeta `siguiente` en el chat de la app (la que ya pinta),
con su opción y «No hace falta». Pulsar no abre un turno del modelo: el
enlace ve que el texto es el de una propuesta pendiente (`atender`), crea el
trigger (`lasecre.triggers.crear`, con su cambio y «Deshacer») y contesta en
el chat sin despertar al gateway.

Para no dar la lata: una propuesta por cosa (`clave`), y tres «No hace falta»
seguidos a un tipo lo apagan. Pedir hablando un trigger de ese tipo lo vuelve
a encender. Todo en `<raiz>/propuestas.json` (0600). Sin red ni modelo.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

FICHERO = "propuestas.json"
VIGENCIA = timedelta(hours=24)
MAX_RECHAZOS = 3
NO = "No hace falta"
TAREA_LARGA = timedelta(minutes=2)
MAX_CLAVES = 300
_CERROJO = threading.Lock()


def _leer(raiz: Path) -> dict:
    try:
        datos = json.loads((Path(raiz) / FICHERO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = {}
    datos = datos if isinstance(datos, dict) else {}
    return {"pendientes": [p for p in datos.get("pendientes") or [] if isinstance(p, dict)],
            "rechazos": dict(datos.get("rechazos") or {}), "apagados": list(datos.get("apagados") or []),
            "claves": list(datos.get("claves") or [])}


def _guardar(raiz: Path, datos: dict) -> None:
    from lasecre.util.fs import escribir_atomico

    Path(raiz).mkdir(parents=True, exist_ok=True)
    escribir_atomico(Path(raiz) / FICHERO, json.dumps(datos, ensure_ascii=False, indent=1))


def _plano(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto or "")
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).casefold().split())


def _vigentes(datos: dict, ahora: datetime) -> list[dict]:
    return [p for p in datos["pendientes"]
            if datetime.fromisoformat(p["expira"]) > ahora]


def proponer(raiz: Path, tipo: str, parametros: dict, opcion: str, *, clave: str,
             descripcion: str = "", ahora: datetime | None = None) -> dict | None:
    """Saca la tarjeta. None si ese tipo está apagado o esa cosa ya se propuso."""
    from lasecre import chat_app

    ahora = ahora or datetime.now(timezone.utc)
    with _CERROJO:
        datos = _leer(raiz)
        if tipo in datos["apagados"] or clave in datos["claves"]:
            return None
        propuesta = {"id": f"p_{secrets.token_hex(4)}", "tipo": tipo, "parametros": parametros,
                     "opcion": " ".join(opcion.split())[:60], "descripcion": descripcion[:120],
                     "clave": clave, "creada": ahora.isoformat(),
                     "expira": (ahora + VIGENCIA).isoformat()}
        datos["pendientes"] = [*_vigentes(datos, ahora), propuesta]
        datos["claves"] = [*datos["claves"], clave][-MAX_CLAVES:]
        _guardar(raiz, datos)
    chat_app.DiarioChat(raiz).registrar_salida(
        "tarjeta", {"clase": "siguiente", "opciones": [propuesta["opcion"], NO],
                    "turno": f"prop-{propuesta['id']}", "n": 0, "propuesta": propuesta["id"]},
        uid=f"propuesta-{propuesta['id']}")
    return propuesta


def encender(raiz: Path, tipo: str) -> None:
    """Pedir hablando un trigger de un tipo vuelve a encender sus propuestas."""
    with _CERROJO:
        datos = _leer(raiz)
        if tipo not in datos["apagados"] and not datos["rechazos"].get(tipo):
            return
        datos["apagados"] = [t for t in datos["apagados"] if t != tipo]
        datos["rechazos"].pop(tipo, None)
        _guardar(raiz, datos)


def atender(raiz: Path, texto: str, *, ahora: datetime | None = None, almacen=None) -> dict | None:
    """Si `texto` es la opción de una propuesta pendiente (o «No hace falta»), la
    resuelve y contesta en el chat. None si no es de ninguna: va al modelo."""
    from lasecre import chat_app, triggers

    ahora = ahora or datetime.now(timezone.utc)
    dicho = _plano(texto)
    if not dicho:
        return None
    with _CERROJO:
        datos = _leer(raiz)
        vigentes = _vigentes(datos, ahora)
        elegida = next((p for p in reversed(vigentes) if _plano(p["opcion"]) == dicho), None)
        if elegida is None and dicho == _plano(NO) and vigentes:
            elegida = vigentes[-1]
            rechazo = True
        else:
            rechazo = False
        if elegida is None:
            return None
        datos["pendientes"] = [p for p in vigentes if p["id"] != elegida["id"]]
        tipo = elegida["tipo"]
        if rechazo:
            datos["rechazos"][tipo] = int(datos["rechazos"].get(tipo, 0)) + 1
            if datos["rechazos"][tipo] >= MAX_RECHAZOS and tipo not in datos["apagados"]:
                datos["apagados"].append(tipo)
        else:
            datos["rechazos"][tipo] = 0
        _guardar(raiz, datos)
    resultado = None
    if rechazo:
        respuesta = "Vale, no te aviso."
        if tipo in datos["apagados"]:
            respuesta += " No te lo vuelvo a proponer; si cambias de idea, pídemelo."
    else:
        try:
            resultado = triggers.crear(raiz, tipo, elegida["parametros"],
                                       descripcion=elegida.get("descripcion", ""),
                                       origen="propuesta", ahora=ahora, almacen=almacen)
            respuesta = f"Hecho: {resultado['texto'][:1].lower()}{resultado['texto'][1:]}."
        except triggers.TriggerInvalido as error:
            respuesta = f"No he podido: {error}."
    chat_app.DiarioChat(raiz).registrar_salida(
        "final", {"texto": respuesta, "turno": f"prop-{elegida['id']}", "n": 1},
        uid=f"propuesta-fin-{elegida['id']}")
    return {"propuesta": elegida["id"], "rechazo": rechazo, "respuesta": respuesta,
            "trigger": resultado}


# --- los ganchos ----------------------------------------------------------------------

_ENVIA = re.compile(r"gmail_(send_email|reply_to_thread|send_draft)", re.I)


def _datos(valor) -> dict:
    if isinstance(valor, dict):
        return valor
    if isinstance(valor, str):
        try:
            leido = json.loads(valor)
        except ValueError:
            return {}
        return leido if isinstance(leido, dict) else {}
    return {}


def _buscar(valor, claves: tuple[str, ...], profundidad: int = 0):
    """El primer valor de texto de esas claves en un JSON anidado."""
    if profundidad > 5:
        return None
    if isinstance(valor, dict):
        for clave in claves:
            if isinstance(valor.get(clave), str) and valor[clave]:
                return valor[clave]
        valores = valor.values()
    elif isinstance(valor, list):
        valores = valor
    else:
        return None
    for dentro in valores:
        hallado = _buscar(dentro, claves, profundidad + 1)
        if hallado:
            return hallado
    return None


def _quien(direccion: str) -> str:
    nombre = direccion.split("<", 1)[0].strip().strip('"')
    return nombre or direccion.strip("<> ").split("@", 1)[0]


def tras_herramienta(raiz: Path, tool_name: str = "", args=None, result=None,
                     status: str | None = None, ahora: datetime | None = None) -> dict | None:
    """`post_tool_call`: si lo que acaba de pasar merece una propuesta, la saca."""
    from lasecre import lazos

    if status not in (None, "ok", "success"):
        return None
    nombre = str(tool_name or "")
    args = _datos(args)
    dentro = _datos(args.get("arguments")) or args
    resultado = _datos(result)
    if resultado.get("ok") is False or resultado.get("successful") is False:
        return None
    slug = nombre if _ENVIA.search(nombre) else str(args.get("tool_slug") or args.get("slug") or "")
    if _ENVIA.search(slug):
        hilo = _buscar(resultado, ("threadId", "thread_id")) or _buscar(dentro, ("thread_id",))
        destino = str(dentro.get("recipient_email") or dentro.get("to") or "")
        asunto = str(dentro.get("subject") or "")
        mensaje = {"to": destino, "subject": asunto, "messageText": str(dentro.get("body") or ""),
                   "labelIds": []}
        if not hilo or not destino or not lazos._espera_respuesta(mensaje):
            return None
        quien = _quien(destino)
        return proponer(raiz, "respuesta", {"hilo": hilo, "cuenta": str(args.get("cuenta") or "google"),
                                            "quien": quien, "asunto": asunto},
                        f"Avísame cuando conteste {quien}"[:60], clave=f"respuesta:{hilo}", ahora=ahora)
    if nombre.endswith("plazos_guardar") and not dentro.get("id"):
        plazo = resultado.get("plazo") if isinstance(resultado.get("plazo"), dict) else {}
        if plazo.get("id") and plazo.get("fecha"):
            return proponer(raiz, "plazo", {"plazo": str(plazo["id"]), "titulo": plazo.get("titulo", ""),
                                            "antelaciones_min": [1440]},
                            "Avísame un día antes", clave=f"plazo:{plazo['id']}",
                            descripcion=str(plazo.get("titulo") or ""), ahora=ahora)
        return None
    if nombre.endswith("calendario_crear") and resultado.get("id"):
        return proponer(raiz, "evento", {"evento": str(resultado["id"]),
                                         "titulo": str(resultado.get("titulo") or "")},
                        "Avísame 30 min antes", clave=f"evento:{resultado['id']}",
                        descripcion=str(resultado.get("titulo") or ""), ahora=ahora)
    return None


def tarea_en_curso(raiz: Path, tarea: dict, ahora: datetime | None = None) -> dict | None:
    """Una tarea del navegador que pasa de `TAREA_LARGA`: «¿Te aviso cuando acabe?»."""
    if not isinstance(tarea, dict) or tarea.get("estado") != "trabajando" or not tarea.get("id"):
        return None
    ahora = ahora or datetime.now(timezone.utc)
    try:
        iniciada = datetime.fromisoformat(str(tarea.get("iniciada")))
    except ValueError:
        return None
    if ahora - iniciada < TAREA_LARGA:
        return None
    titulo = str(tarea.get("titulo") or "la tarea")
    return proponer(raiz, "tarea", {"tarea": str(tarea["id"]), "titulo": titulo},
                    "Avísame cuando acabe", clave=f"tarea:{tarea['id']}", descripcion=titulo,
                    ahora=ahora)


__all__ = ["NO", "atender", "encender", "proponer", "tarea_en_curso", "tras_herramienta"]
