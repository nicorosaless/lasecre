#!/usr/bin/env python3
"""Modelo falso OpenAI-compatible para la pasada e2e (proveedor `custom` de Hermes).

`POST /v1/chat/completions` (con o sin `stream`) y `GET /v1/models`. Contesta
siempre lo mismo para la misma conversación, en trozos de 6 caracteres si es
streaming:

- «¿Qué tengo hoy?» con la herramienta `…calendario_buscar` a mano: la llama
  (hoy → mañana); con su resultado en la conversación, contesta con los
  títulos que devolvió («Naru aquí. Hoy tienes: Dentista, Cena con Ana.»).
- «¿Qué te dije antes?»: contesta con el mensaje anterior del usuario que
  trae la conversación (la memoria entre mensajes de la app), o «No me habías
  dicho nada» si no hay.
- «crea un evento mañana a las 10»: pide el sí (`…solicitar_aprobacion`,
  `irreversible`, para que la app tenga sus 10 s de «Deshacer»); con el sí,
  `…calendario_crear` (mañana de 10 a 11); con el evento creado, «Naru aquí.
  Evento creado: Reunión, mañana a las 10.». Sin el sí, no lo crea.
- «guarda la contraseña de la biblioteca»: `…pedir_secreto` (destino
  `archivo`); con `recibido`, «Naru aquí. Ya tengo la contraseña de la
  biblioteca guardada; no la he visto.». El valor nunca pasa por aquí.
- Lo demás: «Naru aquí. Me has dicho: «…».».

Para probar la app a mano (pruebas/e2e/demo.sh), respuestas de otras longitudes, en
streaming a un ritmo creíble:

- «medio»/«media»: dos párrafos (~2 s).
- «largo»/«larga»: siete párrafos con Markdown (título, lista, negrita, código; ~6 s).
- «muy largo»/«enorme»: el doble (~11 s).
- «lento»/«lenta»: como «largo», con 2 s de «pensar» y a ~60 caracteres por segundo (~25 s).
- Con `FALSO_MODELO_VARIADO=1` (lo pone la demo), lo que no casa con nada va
  rotando corto → medio → largo según cuántos mensajes lleve la conversación.
Solo biblioteca estándar; escucha en 127.0.0.1.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELO = "falso-1"


def _textos_usuario(mensajes) -> list[str]:
    textos = []
    for m in mensajes or []:
        if m.get("role") != "user":
            continue
        contenido = m.get("content")
        if isinstance(contenido, list):
            contenido = " ".join(p.get("text", "") for p in contenido if isinstance(p, dict))
        textos.append("\n".join(" ".join(l.split()) for l in str(contenido or "").splitlines()
                                if l.strip()))
    return textos


CABECERA_ENTORNO = "[Entorno de esta sesión, del sistema]"  # lasecre.cache_prompt


def _lo_dicho(mensajes) -> list[str]:
    """Lo que escribió la persona en cada mensaje, sin lo que añaden Hermes y la secre.

    El plugin pone delante del primer mensaje el entorno movido del system
    (`CABECERA_ENTORNO`, varios párrafos) y detrás de cada uno «Ahora: …», el canal
    y notas del sistema, separados por líneas en blanco. Lo dicho es el párrafo
    justo antes de «Ahora:»; sin él, el primer párrafo que no sea el entorno."""
    dichos = []
    for m in mensajes or []:
        if m.get("role") != "user":
            continue
        contenido = m.get("content")
        if isinstance(contenido, list):
            contenido = "\n\n".join(p.get("text", "") for p in contenido if isinstance(p, dict))
        parrafos = [p.strip() for p in re.split(r"\n\s*\n", str(contenido or "")) if p.strip()]
        ahora = next((i for i, p in enumerate(parrafos) if p.startswith("Ahora:")), None)
        if ahora:
            dicho = parrafos[ahora - 1]
        elif parrafos and parrafos[0].startswith(CABECERA_ENTORNO):
            dicho = parrafos[-1]
        else:
            dicho = parrafos[0] if parrafos else ""
        dichos.append(" ".join(dicho.split()))
    return dichos


def _texto_usuario(mensajes) -> str:
    textos = _textos_usuario(mensajes)
    return textos[-1] if textos else ""


def herramienta(peticion, sufijo: str = "calendario_buscar") -> str | None:
    for t in peticion.get("tools") or []:
        nombre = (t.get("function") or {}).get("name") or ""
        if nombre.endswith(sufijo):
            return nombre
    return None


def llamada(nombre: str, args: dict) -> dict:
    return {"id": f"call_e2e_{int(time.time() * 1000)}", "type": "function",
            "function": {"name": nombre, "arguments": json.dumps(args, ensure_ascii=False)}}


def _herramienta_respondida(mensajes) -> str:
    """El nombre de la herramienta cuyo resultado cierra la conversación."""
    ultimo = mensajes[-1] if mensajes else {}
    ident = ultimo.get("tool_call_id")
    for m in reversed(mensajes[:-1]):
        for c in m.get("tool_calls") or []:
            if not ident or c.get("id") == ident:
                return (c.get("function") or {}).get("name") or ""
    return ""


def _tras_herramienta(peticion, mensajes) -> tuple[str, dict | None]:
    contenido = str(mensajes[-1].get("content") or "")
    nombre = _herramienta_respondida(mensajes)
    if nombre.endswith("solicitar_aprobacion"):
        crear = herramienta(peticion, "calendario_crear")
        if re.search(r'"aprobado":\s*true', contenido) and crear:
            manana = (date.today() + timedelta(days=1)).isoformat()
            return "", llamada(crear, {"titulo": "Reunión", "inicio": f"{manana}T10:00",
                                       "fin": f"{manana}T11:00"})
        return "Naru aquí. No lo creo: no me has dado el sí.", None
    if nombre.endswith("calendario_crear"):
        if re.search(r'"ok":\s*true', contenido):
            return "Naru aquí. Evento creado: Reunión, mañana a las 10.", None
        return f"Naru aquí. No he podido crear el evento ({contenido[:120]}).", None
    if nombre.endswith("pedir_secreto"):
        estado = (re.findall(r'"estado":\s*"([^"]+)"', contenido) or ["?"])[0]
        if estado == "recibido":
            return "Naru aquí. Ya tengo la contraseña de la biblioteca guardada; no la he visto.", None
        return f"Naru aquí. No me ha llegado la contraseña ({estado}).", None
    titulos = list(dict.fromkeys(re.findall(r'"(?:titulo|summary)":\s*"([^"]+)"', contenido)))
    if titulos:
        return f"Naru aquí. Hoy tienes: {', '.join(titulos)}.", None
    return f"Naru aquí. El calendario no me ha dado eventos ({contenido[:120]}).", None


def decidir(peticion) -> tuple[str, dict | None]:
    """`(texto, llamada)`: la respuesta o una llamada a herramienta."""
    mensajes = peticion.get("messages") or []
    ultimo = mensajes[-1] if mensajes else {}
    if ultimo.get("role") == "tool":
        return _tras_herramienta(peticion, mensajes)
    dicho = _texto_usuario(mensajes).lower()
    nombre = herramienta(peticion)
    if nombre and "tengo hoy" in dicho:
        hoy = date.today()
        return "", llamada(nombre, {"desde": hoy.isoformat(),
                                    "hasta": (hoy + timedelta(days=1)).isoformat()})
    pedir_si = herramienta(peticion, "solicitar_aprobacion")
    if pedir_si and "crea un evento" in dicho:
        return "", llamada(pedir_si, {"accion": "irreversible",
                                      "detalle": "Crear «Reunión» mañana de 10:00 a 11:00"})
    pedir_secreto = herramienta(peticion, "pedir_secreto")
    if pedir_secreto and "guarda la contraseña" in dicho:
        return "", llamada(pedir_secreto, {"etiqueta": "Contraseña de la biblioteca",
                                           "motivo": "para guardarla", "destino": "archivo"})
    return respuesta(mensajes), None


_PARRAFOS = [
    "Te lo cuento por partes para que se lea bien en el móvil. Lo primero es que "
    "no hay prisa: nada de esto vence hoy, y lo que sí tiene fecha te lo marco con "
    "la fecha entera para que no haya dudas.",
    "## Lo que he mirado\n\n- El **correo** de los últimos tres días, sin los "
    "boletines.\n- El **calendario** de esta semana y la que viene.\n- Las notas que "
    "me dejaste el lunes, que siguen valiendo.",
    "Del correo, lo único que pide respuesta es el hilo con la gestoría: quieren el "
    "justificante antes del viernes. Te he dejado un borrador corto; si te parece "
    "bien, solo tienes que decirme «mándalo» y te pido el sí antes de enviarlo.",
    "Del calendario: el martes se solapan la reunión de las 10:00 y el dentista de "
    "las 10:30. Propongo mover el dentista al jueves a la misma hora, que tienes "
    "la mañana libre. No lo muevo sin que me digas que sí.",
    "Si quieres revisarlo tú, la búsqueda que he hecho es esta:\n\n```\n"
    "desde: lunes\nhasta: domingo\nfiltro: sin boletines, sin notificaciones\n```",
    "Una cosa más, por si te sirve: tres de los correos de esta semana eran del "
    "mismo remitente con el mismo asunto. Los he juntado en uno solo para que no "
    "te ocupen la bandeja; el original sigue en Gmail, no he borrado nada.",
    "Y para cerrar: mañana te recuerdo lo de la gestoría a las 9:00. Si prefieres "
    "otra hora, dímela y la cambio. Esto es todo por ahora.",
]


def _texto_largo(dicho: str, parrafos: int) -> str:
    cuerpo = [_PARRAFOS[i % len(_PARRAFOS)] for i in range(parrafos)]
    return "\n\n".join([f"Naru aquí. Sobre «{dicho}»:", *cuerpo])


def longitud(dicho: str, n_usuario: int) -> str:
    """«corto», «medio», «largo», «muy largo» o «lento» para lo que no casa con nada."""
    d = dicho.lower()
    if "muy largo" in d or "muy larga" in d or "enorme" in d:
        return "muy largo"
    for clave, palabras in (("lento", ("lento", "lenta")), ("largo", ("largo", "larga")),
                            ("medio", ("medio", "media"))):
        if any(re.search(rf"\b{p}\b", d) for p in palabras):
            return clave
    if os.environ.get("FALSO_MODELO_VARIADO") == "1":
        return ("corto", "medio", "largo")[(n_usuario - 1) % 3]
    return "corto"


def respuesta(mensajes) -> str:
    textos = [t[:80] for t in _lo_dicho(mensajes)]
    dicho = textos[-1] if textos else ""
    if "qué te dije" in dicho.lower():
        if len(textos) < 2:
            return "Naru aquí. No me habías dicho nada antes."
        return f"Naru aquí. Antes me dijiste: «{textos[-2]}»."
    tam = longitud(dicho, len(textos))
    if tam == "medio":
        return _texto_largo(dicho, 2)
    if tam in ("largo", "lento"):
        return _texto_largo(dicho, 7)
    if tam == "muy largo":
        return _texto_largo(dicho, 14)
    return f"Naru aquí. Me has dicho: «{dicho}»."


def ritmo(mensajes, texto: str) -> tuple[int, float, float]:
    """(caracteres por trozo, pausa entre trozos, espera antes del primero)."""
    if len(texto) < 200:
        return 6, 0.05, 0.0
    textos = _lo_dicho(mensajes)
    if longitud(textos[-1] if textos else "", len(textos)) == "lento":
        return 3, 0.05, 2.0
    return 8, 0.03, 0.4


class Manejador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, formato, *args):
        print("modelo:", formato % args, file=sys.stderr, flush=True)

    def _json(self, codigo: int, datos: dict) -> None:
        cuerpo = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._json(200, {"object": "list", "data": [
                {"id": MODELO, "object": "model", "owned_by": "e2e", "context_length": 128000}]})
        else:
            self._json(404, {"error": "no existe"})

    def do_POST(self):
        largo = int(self.headers.get("Content-Length") or 0)
        try:
            peticion = json.loads(self.rfile.read(largo) or b"{}")
        except ValueError:
            self._json(400, {"error": "json"})
            return
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._json(404, {"error": "no existe"})
            return
        if os.environ.get("FALSO_MODELO_VOLCAR"):  # la última petición, para depurar
            Path(os.environ["FALSO_MODELO_VOLCAR"]).write_text(
                json.dumps(peticion, ensure_ascii=False, indent=1))
        texto, llamada = decidir(peticion)
        ident, creado = f"chatcmpl-e2e-{int(time.time() * 1000)}", int(time.time())
        uso = {"prompt_tokens": 100, "completion_tokens": len(texto) // 4 + 1,
               "total_tokens": 101 + len(texto) // 4}
        fin = "tool_calls" if llamada else "stop"
        if not peticion.get("stream"):
            mensaje = {"role": "assistant", "content": texto or None}
            if llamada:
                mensaje["tool_calls"] = [llamada]
            self._json(200, {"id": ident, "object": "chat.completion", "created": creado, "model": MODELO,
                             "choices": [{"index": 0, "finish_reason": fin, "message": mensaje}],
                             "usage": uso})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def trozo(delta, fin=None, **extra):
            datos = {"id": ident, "object": "chat.completion.chunk", "created": creado, "model": MODELO,
                     "choices": [{"index": 0, "delta": delta, "finish_reason": fin}], **extra}
            self.wfile.write(b"data: " + json.dumps(datos).encode() + b"\n\n")
            self.wfile.flush()

        paso, pausa, espera = ritmo(peticion.get("messages") or [], texto)
        trozo({"role": "assistant", "content": ""})
        if llamada:
            trozo({"tool_calls": [{"index": 0, **llamada}]})
        time.sleep(espera)
        for i in range(0, len(texto), paso):
            trozo({"content": texto[i:i + paso]})
            time.sleep(pausa)
        trozo({}, fin, usage=uso)
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True


if __name__ == "__main__":
    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 8599
    ThreadingHTTPServer(("127.0.0.1", puerto), Manejador).serve_forever()
