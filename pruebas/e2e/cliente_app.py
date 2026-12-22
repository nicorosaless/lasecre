#!/usr/bin/env python3
"""Lo que hará el iPhone (Naru) contra el enlace, de punta a punta.

1. Emparejar: `POST /api/emparejar` con el código (contrato v1 §3) o, si no
   hay, `--token` (el del emparejamiento de `apns`).
2. `GET /api/chat/eventos?desde=0` por SSE, en un hilo.
3. `POST /api/chat/mensajes` con un `uid`; espera `delta`s y un `final`.
4. `GET /api/chat/historial`: la entrada y el final están.
5. El mismo `uid` otra vez: `duplicado` y el historial no crece.
6. Con `--despues`, un segundo mensaje que depende del primero: su final
   dice `--despues-dice` (la misma conversación, no una sesión nueva).
7. Con `--aprobar`, un mensaje que pide el sí: llega la tarjeta de
   aprobación, se aprueba, se deshace antes de 10 s y el Composio falso
   (`--composio`) no ejecuta nada; se aprueba otra vez, pasan los 10 s, se
   ejecuta una vez y llega el final.
8. Con `--secreto`, un mensaje que pide un secreto: llega el evento `secreto`
   con su token, el valor (`NARU_E2E_SECRETO`, nunca por argv ni a la
   salida) va por `POST /api/secretos/<token>` y el final no lo lleva.

Cada comprobación es una línea `OK …` o `FALLO …`; sale con 0 si todo va.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

fallos: list[str] = []


def ver(cond: bool, texto: str) -> bool:
    print(("OK    " if cond else "FALLO ") + texto, flush=True)
    if not cond:
        fallos.append(texto)
    return cond


def pedir(base, metodo, ruta, token=None, cuerpo=None, timeout=15):
    cabeceras = {"Content-Type": "application/json"}
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(base + ruta, data=datos, method=metodo, headers=cabeceras)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, OSError) as e:
        return 0, {"error": f"{type(e).__name__}"}


def escuchar(base, token, eventos: list, listo: threading.Event):
    req = urllib.request.Request(base + "/api/chat/eventos?desde=0",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            listo.set()
            tipo, datos = None, []
            for crudo in r:
                linea = crudo.decode("utf-8").rstrip("\n")
                if linea.startswith("event:"):
                    tipo = linea[6:].strip()
                elif linea.startswith("data:"):
                    datos.append(linea[5:].strip())
                elif linea == "" and tipo:
                    try:
                        eventos.append((tipo, json.loads("\n".join(datos))))
                    except ValueError:
                        eventos.append((tipo, {}))
                    tipo, datos = None, []
    except Exception as e:  # noqa: BLE001
        eventos.append(("_error", {"error": f"{type(e).__name__}: {e}"}))
        listo.set()


def esperar(eventos: list, desde: int, cumple, tope: float):
    """El primer evento `(tipo, datos)` desde el índice `desde` que cumple, o None."""
    limite = time.monotonic() + tope
    while time.monotonic() < limite:
        for tipo, datos in list(eventos[desde:]):
            if cumple(tipo, datos):
                return datos
        time.sleep(0.1)
    return None


def ejecutadas(composio: str, slug: str) -> int:
    req = urllib.request.Request(composio + "/e2e/ejecutadas",
                                 headers={"x-api-key": "clave-falsa-composio"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return int(json.loads(r.read() or b"{}").get(slug, 0))


def pasada_aprobacion(a, token, eventos: list) -> None:
    slug = "GOOGLECALENDAR_CREATE_EVENT"
    desde = len(eventos)
    t0 = time.monotonic()
    estado, r = pedir(a.base, "POST", "/api/chat/mensajes", token,
                      {"uid": str(uuid.uuid4()), "texto": a.aprobar})
    ver(estado == 202, f"«{a.aprobar}» aceptado: {estado}")
    tarjeta = esperar(eventos, desde, lambda t, d: t == "tarjeta"
                      and (d.get("payload") or {}).get("clase") == "aprobacion", a.espera)
    if not ver(tarjeta is not None, f"tarjeta de aprobación en {time.monotonic() - t0:.1f} s"):
        return
    ident = tarjeta["payload"].get("solicitud_id") or ""
    print(f"      tarjeta: {tarjeta['payload'].get('texto', '')[:100]!r}")
    ver(tarjeta["payload"].get("irreversible") is True, "la tarjeta es irreversible (10 s)")
    estado, r = pedir(a.base, "POST", f"/api/aprobaciones/{ident}", token,
                      {"decision": "aprobar", "confirmacion": ident})
    ver(estado == 202 and r.get("estado") == "pendiente_deshacer",
        f"aprobar → {estado} {r.get('estado')} ({r.get('segundos')} s para deshacer)")
    estado, r = pedir(a.base, "POST", f"/api/aprobaciones/{ident}/deshacer", token, {})
    ver(estado == 200 and r.get("ok"), f"deshacer antes de 10 s → {estado} {r.get('estado')}")
    time.sleep(11)  # más que la ventana: si no se deshizo, ya se habría ejecutado
    ver(ejecutadas(a.composio, slug) == 0, "deshecha: el Composio falso no creó nada")
    ver(not any(t == "final" for t, _ in eventos[desde:]), "deshecha: el turno sigue esperando")
    estado, r = pedir(a.base, "POST", f"/api/aprobaciones/{ident}", token,
                      {"decision": "aprobar", "confirmacion": ident})
    ver(estado == 202 and r.get("estado") == "pendiente_deshacer", f"aprobar otra vez → {estado}")
    final = esperar(eventos, desde, lambda t, d: t == "final", a.espera)
    ver(final is not None, f"final tras el sí en {time.monotonic() - t0:.1f} s")
    texto = (final or {}).get("texto") or ""
    print(f"      final: {texto[:160]!r}")
    ver("Evento creado" in texto, "el final dice que creó el evento")
    ver(ejecutadas(a.composio, slug) == 1, "el Composio falso lo creó una sola vez")
    estado, r = pedir(a.base, "POST", f"/api/aprobaciones/{ident}", token,
                      {"decision": "aprobar", "confirmacion": ident})
    ver(estado == 200 and r.get("repetida") is True, f"aprobar ya ejecutada → repetida ({estado})")


def pasada_secreto(a, token, eventos: list) -> None:
    valor = os.environ.get("NARU_E2E_SECRETO") or ""
    if not ver(len(valor) >= 8, "hay valor de prueba (NARU_E2E_SECRETO)"):
        return
    desde = len(eventos)
    t0 = time.monotonic()
    estado, _ = pedir(a.base, "POST", "/api/chat/mensajes", token,
                      {"uid": str(uuid.uuid4()), "texto": a.secreto})
    ver(estado == 202, f"«{a.secreto}» aceptado: {estado}")
    secreto = esperar(eventos, desde, lambda t, d: t == "secreto" and d.get("token"), a.espera)
    if not ver(secreto is not None, f"evento secreto con token en {time.monotonic() - t0:.1f} s"):
        return
    tarjeta = esperar(eventos, desde, lambda t, d: t == "tarjeta"
                      and (d.get("payload") or {}).get("cajita_id") == secreto.get("cajita_id"), 5)
    ver(tarjeta is not None and secreto["token"] not in json.dumps(tarjeta),
        "su tarjeta «necesito» está y no lleva el token")
    ruta = f"/api/secretos/{secreto['token']}"
    estado, r = pedir(a.base, "POST", ruta, token, {"valores": {"valor": valor}})
    ver(estado == 200 and r.get("estado") == "entregada", f"secreto enviado → {estado} {r.get('estado')}")
    estado, _ = pedir(a.base, "POST", ruta, token, {"valores": {"valor": valor}})
    ver(estado == 410, f"el token no vale dos veces: {estado}")
    final = esperar(eventos, desde, lambda t, d: t == "final", a.espera)
    ver(final is not None, f"final tras el secreto en {time.monotonic() - t0:.1f} s")
    texto = (final or {}).get("texto") or ""
    print(f"      final: {texto[:160]!r}")
    ver("guardada" in texto, "el final dice que la guardó")
    ver(valor not in texto, "el final no lleva el valor")
    ver(not any(valor in json.dumps(d, ensure_ascii=False) for _, d in eventos),
        "ningún evento de la app lleva el valor")
    _, h = pedir(a.base, "GET", "/api/chat/historial?limite=200", token)
    ver(valor not in json.dumps(h, ensure_ascii=False), "el historial no lleva el valor")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8649")
    p.add_argument("--codigo")
    p.add_argument("--token")
    p.add_argument("--texto", default="¿Qué tengo hoy?")
    p.add_argument("--espera", type=float, default=90)
    p.add_argument("--debe-decir", action="append", default=[],
                   help="texto que tiene que salir en el final (p. ej. un evento del calendario)")
    p.add_argument("--despues", help="un segundo mensaje, que depende del primero")
    p.add_argument("--despues-dice", action="append", default=[],
                   help="texto que tiene que salir en el final del segundo mensaje")
    p.add_argument("--aprobar", help="un mensaje que pide el sí (crea un evento)")
    p.add_argument("--composio", default="http://127.0.0.1:8598")
    p.add_argument("--secreto", help="un mensaje que pide un secreto (NARU_E2E_SECRETO)")
    a = p.parse_args()

    token = a.token
    if a.codigo:
        estado, r = pedir(a.base, "POST", "/api/emparejar",
                          cuerpo={"codigo": a.codigo, "nombre": "iPhone de Marta", "plataforma": "ios"})
        ver(estado == 200 and r.get("ok") and r.get("token"), f"emparejar: {estado}")
        token = r.get("token") or token
        estado2, _ = pedir(a.base, "POST", "/api/emparejar",
                           cuerpo={"codigo": a.codigo, "nombre": "otro", "plataforma": "ios"})
        ver(estado2 == 410, f"el código no vale dos veces: {estado2}")
    if not ver(bool(token), "hay token del dispositivo"):
        return 1

    eventos: list = []
    listo = threading.Event()
    threading.Thread(target=escuchar, args=(a.base, token, eventos, listo), daemon=True).start()
    listo.wait(10)
    time.sleep(0.5)

    uid = str(uuid.uuid4())
    t0 = time.monotonic()
    estado, r = pedir(a.base, "POST", "/api/chat/mensajes", token, {"uid": uid, "texto": a.texto})
    ver(estado == 202 and r.get("uid") == uid, f"mensaje aceptado: {estado} {r}")
    seq = r.get("seq")

    final = None
    while time.monotonic() - t0 < a.espera and final is None:
        final = next((d for t, d in eventos if t == "final"), None)
        time.sleep(0.2)
    deltas = [d for t, d in eventos if t == "delta"]
    errores = [d for t, d in eventos if t == "_error"]
    ver(not errores, f"SSE abierto sin errores {errores[:1]}")
    ver(len(deltas) >= 1, f"{len(deltas)} delta(s) por SSE")
    ver(final is not None, f"final en {time.monotonic() - t0:.1f} s")
    if final is not None:
        texto = final.get("texto") or ""
        print(f"      final: {texto[:160]!r}")
        ver("Naru aquí" in texto, "el final es la respuesta del modelo")
        for esperado in a.debe_decir:
            ver(esperado in texto, f"el final dice «{esperado}»")
        ver(not texto.startswith(("\n", " ")), "el final no empieza con líneas en blanco")
        juntos = "".join(d.get("texto", "") for d in deltas).strip()
        ver(bool(juntos) and texto.strip().startswith(juntos[:10]),
            f"los deltas casan con el final ({juntos[:40]!r})")

    estado, h = pedir(a.base, "GET", "/api/chat/historial?limite=50", token)
    lista = h.get("eventos") or []
    ver(estado == 200 and any(e.get("uid") == uid for e in lista), f"historial con la entrada ({estado})")
    ver(any(e.get("tipo") == "final" for e in lista), "historial con el final")

    estado, r2 = pedir(a.base, "POST", "/api/chat/mensajes", token, {"uid": uid, "texto": a.texto})
    ver(estado in (200, 202) and r2.get("duplicado") is True and r2.get("seq") == seq,
        f"mismo uid → duplicado ({estado} {r2})")
    _, h2 = pedir(a.base, "GET", "/api/chat/historial?limite=50", token)
    ver(len(h2.get("eventos") or []) == len(lista), "el historial no crece con el reintento")

    if a.despues:
        antes = sum(1 for t, _ in eventos if t == "final")
        uid2 = str(uuid.uuid4())
        t0 = time.monotonic()
        estado, r = pedir(a.base, "POST", "/api/chat/mensajes", token, {"uid": uid2, "texto": a.despues})
        ver(estado == 202 and r.get("uid") == uid2, f"segundo mensaje aceptado: {estado}")
        final2 = None
        while time.monotonic() - t0 < a.espera and final2 is None:
            finales = [d for t, d in eventos if t == "final"]
            final2 = finales[antes] if len(finales) > antes else None
            time.sleep(0.2)
        ver(final2 is not None, f"segundo final en {time.monotonic() - t0:.1f} s")
        if final2 is not None:
            texto2 = final2.get("texto") or ""
            print(f"      final: {texto2[:160]!r}")
            ver(not texto2.startswith(("\n", " ")), "el final no empieza con líneas en blanco")
            for esperado in a.despues_dice:
                ver(esperado in texto2, f"recuerda el mensaje anterior: «{esperado}»")

    if a.aprobar:
        pasada_aprobacion(a, token, eventos)
    if a.secreto:
        pasada_secreto(a, token, eventos)

    print(json.dumps({"ok": not fallos, "fallos": fallos}, ensure_ascii=False))
    return 0 if not fallos else 1


if __name__ == "__main__":
    sys.exit(main())
