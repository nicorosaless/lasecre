"""El aviso de un correo se cierra solo al contestarlo o archivarlo (plan-avisos-app, fase 0).

Como `lasecre.ci` con el verde: `sondear` corre en cada pasada del timer
de hilos y, como mucho cada `INTERVALO`, mira el hilo de Gmail de hasta
`MAXIMO` avisos abiertos que nacen de un correo (los de `correo` y `cuentas`,
y los «YA TÉCNICO:» de `ci` cuya clave es el hilo). Si la persona ya ha contestado
(el último mensaje del hilo lleva `SENT`) o lo ha archivado (ningún mensaje
lleva `INBOX`), emite `resuelto` y el repartidor borra la notificación. Cada
vuelta empieza por los que hace más que no se miran.

Cada hilo se mira en su cuenta (`cuenta_de`: `contexto["cuenta"]`, un alias de
`lasecre.cuentas`; sin ella, la de por defecto). El hilo de una cuenta no existe
en otra: mirarlo ahí daría «sin mensajes» y no se cerraría nunca.

`estado_hilo` también lo usa `lasecre.estado_vivo` al volver de un aviso.

El acceso a Gmail entra inyectado (`Gmail`: hilo → mensajes). El de verdad,
`gmail`, usa composio como `scripts/secre-correo-nuevo.py` y solo devuelve
metadatos (id, etiquetas, fecha): el cuerpo no sale de aquí, y la copia
que composio deja en disco con las salidas grandes se borra al leerla.

Sin dependencias.
"""

from __future__ import annotations

import json
import os
import pwd
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from lasecre import cuentas

INTERVALO = timedelta(minutes=15)
FICHERO = "correo-sondeo.json"
MAXIMO = 10  # hilos por vuelta: el timer tiene 120 s para toda la pasada
PRESUPUESTO = 45.0  # segundos de una vuelta, como mucho
GRUPOS = ("correo", "cuentas", "ci")
HERRAMIENTA = "GMAIL_FETCH_MESSAGE_BY_THREAD_ID"
# Los alias de las cuentas de Gmail en composio (`composio connections list`).
CUENTAS = cuentas.alias()
CUENTA_POR_DEFECTO = "google"

Gmail = Callable[..., list]  # (hilo, cuenta=…) → mensajes
Ejecutar = Callable[[list], str]


def composio(argumentos: list[str]) -> str:
    """`composio <argumentos>` con el home de la cuenta (el cron de Hermes
    cambia `HOME`). Devuelve stdout; lanza si falla."""
    casa = pwd.getpwuid(os.getuid()).pw_dir
    proceso = subprocess.run([os.environ.get("COMPOSIO", "composio"), *argumentos],
                             capture_output=True, text=True, timeout=20,
                             env={**os.environ, "HOME": casa})
    if proceso.returncode != 0:
        raise RuntimeError(f"composio salió con {proceso.returncode}")
    return proceso.stdout


def gmail(hilo: str, ejecutar: Ejecutar | None = None,
          cuenta: str = CUENTA_POR_DEFECTO) -> list[dict]:
    """Los mensajes del hilo en `cuenta`, solo `messageId`, `labelIds` y
    `messageTimestamp`. Lanza si Gmail no contesta o la cuenta no es una
    de `CUENTAS`. Solo lee: ni archiva ni marca nada."""
    if cuenta not in CUENTAS:
        raise ValueError("cuenta de Gmail desconocida")
    salida = (ejecutar or composio)(["execute", HERRAMIENTA, "--account", cuenta,
                                     "-d", json.dumps({"thread_id": hilo})])
    respuesta = json.loads(salida or "{}")
    if respuesta.get("storedInFile") and respuesta.get("outputFilePath"):
        # Con salidas grandes composio deja el resultado (con los cuerpos) en
        # un fichero: se lee y se borra.
        guardado = Path(respuesta["outputFilePath"])
        try:
            respuesta = json.loads(guardado.read_text())
        finally:
            guardado.unlink(missing_ok=True)
    if not respuesta.get("successful", True):
        raise RuntimeError("Gmail no ha devuelto el hilo")
    mensajes = (respuesta.get("data") or {}).get("messages") or []
    return [{"messageId": str(m.get("messageId") or ""),
             "labelIds": [str(e) for e in m.get("labelIds") or []],
             "messageTimestamp": str(m.get("messageTimestamp") or "")}
            for m in mensajes if isinstance(m, dict)]


def estado_hilo(mensajes: list[dict]) -> str:
    """`contestado` (el último mensaje es de la persona), `archivado` (ningún
    mensaje en la bandeja), `bandeja` o vacío si no hay mensajes."""
    if not mensajes:
        return ""
    ordenados = sorted(enumerate(mensajes),
                       key=lambda par: (str(par[1].get("messageTimestamp") or ""), par[0]))
    ultimo = ordenados[-1][1]
    if "SENT" in (ultimo.get("labelIds") or []):
        return "contestado"
    if not any("INBOX" in (m.get("labelIds") or []) for m in mensajes):
        return "archivado"
    return "bandeja"


def hilo_de(fila) -> str:
    """El hilo de Gmail de un aviso: el del contexto o el de su clave."""
    contexto = fila.contexto or {}
    if contexto.get("gmail_hilo"):
        return str(contexto["gmail_hilo"])
    if fila.clave.startswith("gmail:"):
        return fila.clave.removeprefix("gmail:")
    return ""


def cuenta_de(fila) -> str:
    """La cuenta de Gmail del aviso (`contexto["cuenta"]`); `google` si no lo dice."""
    cuenta = (fila.contexto or {}).get("cuenta")
    return cuenta if cuenta in CUENTAS else CUENTA_POR_DEFECTO


def lector_de(fila, leer: Gmail | None = None) -> Callable[[str], list]:
    """`hilo → mensajes` en la cuenta de `fila` (para `estado_vivo.revisar`)."""
    leer, cuenta = leer or gmail, cuenta_de(fila)
    return lambda hilo: leer(hilo, cuenta=cuenta)


def resolver(repartidor, fila, motivo: str) -> str:
    """Emite el `resuelto` de la fila sin tocar su urgencia ni lo sensible, y
    apunta por qué se cerró (`contexto["cierre"]`). Sin texto: el libro
    conserva el de antes, y así el repartidor no lo toma por un código o un
    login que alguien espera."""
    from lasecre import eventos

    evento = eventos.como_evento(fila, estado="resuelto", titulo="", resumen="", detalle_md="",
                                 contexto={**(fila.contexto or {}), "cierre": motivo})
    return repartidor.emitir(evento)


def _leer_marca(ruta: Path) -> dict:
    try:
        datos = json.loads(ruta.read_text())
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def sondear(repartidor, ahora: datetime, leer: Gmail | None = None,
            forzar: bool = False) -> list[str]:
    """Resuelve los avisos de correo ya contestados o archivados. Devuelve
    sus claves. Como mucho una vuelta cada `INTERVALO` (salvo `forzar`)."""
    marca = Path(repartidor.raiz) / FICHERO
    datos = _leer_marca(marca)
    if not forzar:
        try:
            ultima = datetime.fromisoformat(str(datos.get("ultima", "")))
            if timedelta(0) <= ahora - ultima < INTERVALO:
                return []
        except (ValueError, TypeError):
            pass
    mirados = datos.get("mirados") if isinstance(datos.get("mirados"), dict) else {}
    candidatas = []
    for grupo in GRUPOS:
        for fila in repartidor.libro.recientes(200, activos=True, grupo=grupo):
            if grupo == "ci" and not fila.clave.startswith("gmail:"):
                continue  # un fallo de Actions lo cierra `ci.sondear`
            if hilo_de(fila):
                candidatas.append(fila)
    candidatas.sort(key=lambda f: (str(mirados.get(f.clave, "")), -f.ultima.timestamp()))
    leer = leer or gmail
    resueltos, inicio = [], time.monotonic()
    for fila in candidatas[:MAXIMO]:
        if time.monotonic() - inicio > PRESUPUESTO:
            break
        mirados[fila.clave] = ahora.isoformat()
        try:
            estado = estado_hilo(leer(hilo_de(fila), cuenta=cuenta_de(fila)))
        except Exception:  # noqa: BLE001 — sin Gmail: la próxima vuelta
            continue
        if estado in ("contestado", "archivado"):
            resolver(repartidor, fila, estado)
            resueltos.append(fila.clave)
    vivas = {f.clave for f in candidatas}
    marca.parent.mkdir(parents=True, exist_ok=True)
    marca.write_text(json.dumps({"ultima": ahora.isoformat(),
                                 "mirados": {c: v for c, v in mirados.items() if c in vivas}}))
    return resueltos


__all__ = ["CUENTAS", "GRUPOS", "INTERVALO", "MAXIMO", "cuenta_de", "estado_hilo", "gmail",
           "hilo_de", "lector_de", "resolver", "sondear"]
