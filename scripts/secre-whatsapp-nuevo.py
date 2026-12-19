#!/usr/bin/env python3
"""secre-whatsapp-nuevo — los mensajes nuevos de WhatsApp, para el cron.

Lo ejecuta el cron `whatsapp-importante` antes de cada turno, como
`secre-correo-nuevo.py` con el correo. Lee el SQLite de mcp-whatsapp en solo
lectura (la secre no puede escribir en WhatsApp) e imprime los mensajes que
otros le han escrito a la persona desde la pasada anterior. Sin mensajes nuevos
imprime `{"wakeAgent": false}` y Hermes no llama al LLM.

- Primera pasada: marca todo como visto y calla. Al vincular, WhatsApp
  vuelca historial; tampoco se avisa de mensajes de más de 6 horas.
- Cada mensaje lleva una etiqueta corta [m1], [m2]… La secre termina su
  respuesta con `IMPORTANTES: m2, m5` (o `IMPORTANTES: -`); el plugin quita
  esa línea antes de mandar el aviso y la guarda como la decisión del LLM.
- En paralelo puntúa cada mensaje con localjev (Qwen3-4B en :8399), con las
  opciones en los dos órdenes para quitar el sesgo de posición. Esa
  probabilidad no decide nada todavía: se guarda junto a la decisión del LLM
  para calibrar el umbral de la cascada (docs/whatsapp-secre.md).

Datos, todo en `~/.local/state/secretaria-upc/` (modo 600, no sale de la
caja): `whatsapp-visto.json` (estado), `whatsapp-mensajes.jsonl` (cada
mensaje con su puntuación local y su pasada) y `avisos-whatsapp.md` (lo que
La persona pidió que se avise o no).
"""

from __future__ import annotations

import json
import os
import pwd
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

CASA = Path(pwd.getpwuid(os.getuid()).pw_dir)
DIR_ESTADO = Path(os.environ.get("SECRE_WHATSAPP_ESTADO_DIR", CASA / ".local/state/secretaria-upc"))
DB = Path(os.environ.get("SECRE_WHATSAPP_DB", DIR_ESTADO / "whatsapp/messages.db"))
ESTADO = DIR_ESTADO / "whatsapp-visto.json"
REGISTRO = DIR_ESTADO / "whatsapp-mensajes.jsonl"
AVISOS = DIR_ESTADO / "avisos-whatsapp.md"
LOCALJEV = Path(os.environ.get("SECRE_LOCALJEV_PYTHON", CASA / "src/localjev/.venv/bin/python"))
MADRID = ZoneInfo("Europe/Madrid")
MAXIMO = 60
ANTIGUEDAD_MAXIMA = timedelta(hours=6)
# WhatsApp vuelca historial al vincular (o al recuperarse): filas nuevas en la
# base con mensajes viejos. Solo cuentan los posteriores a la pasada anterior.
MARGEN = timedelta(minutes=2)
CALLA = json.dumps({"wakeAgent": False})
PREGUNTA = "¿Merece este mensaje de WhatsApp interrumpir ahora a la persona con un aviso?"
OPCION_SI = "Sí: una persona le pide algo, hay un plazo, una cita, dinero o algo que no puede esperar."
OPCION_NO = "No: puede esperar a que la persona abra WhatsApp."


# --- lectura ---------------------------------------------------------------

def instante(valor) -> datetime | None:
    """Los TIMESTAMP de go-sqlite3 llegan como texto en varios formatos."""
    if valor is None:
        return None
    texto = str(valor).strip().replace("T", " ")
    texto = texto.split(" m=")[0]  # time.Time.String() con reloj monotónico
    for corte in (texto, texto[:32], texto[:25], texto[:19]):
        for formato in ("%Y-%m-%d %H:%M:%S.%f%z", "%Y-%m-%d %H:%M:%S%z",
                        "%Y-%m-%d %H:%M:%S.%f %z %Z", "%Y-%m-%d %H:%M:%S %z %Z",
                        "%Y-%m-%d %H:%M:%S.%f %z", "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S"):
            try:
                valor_dt = datetime.strptime(corte, formato)
                return valor_dt if valor_dt.tzinfo else valor_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def nuevos(desde_rowid: int) -> tuple[list[dict], int]:
    """Mensajes de otros con rowid > desde_rowid, y el rowid más alto visto."""
    conexion = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)
    try:
        maximo = conexion.execute("SELECT COALESCE(MAX(rowid), 0) FROM messages").fetchone()[0]
        filas = conexion.execute(
            """SELECT m.rowid, m.id, m.chat_jid, m.sender, m.content, m.timestamp,
                      m.media_type, m.filename, c.name
               FROM messages m LEFT JOIN chats c ON c.jid = m.chat_jid
               WHERE m.rowid > ? AND NOT m.is_from_me
               ORDER BY m.rowid""", (desde_rowid,)).fetchall()
    finally:
        conexion.close()
    mensajes = [{"rowid": r[0], "id": r[1], "chat": r[2], "remitente": r[3] or "",
                 "texto": " ".join((r[4] or "").split()), "cuando": instante(r[5]),
                 "adjunto": r[6] or "", "archivo": r[7] or "", "nombre_chat": r[8] or r[2]}
                for r in filas]
    return mensajes, maximo


# --- puntuación local (sombra) -------------------------------------------

def puntuar(mensajes: list[dict], preferencias: str) -> list[float | None]:
    """p(merece aviso) por mensaje con localjev, media de los dos órdenes de las
    opciones. Una sola llamada a su CLI (su venv) por pasada; None si falla."""
    filas = []
    for i, m in enumerate(mensajes):
        grupo = m["chat"].endswith("@g.us")
        estado = (f"La persona estudia IA en la UPC y monta startups. Chat: {m['nombre_chat']} "
                  f"({'grupo' if grupo else 'conversación privada'}). "
                  f"Mensaje: «{m['texto'][:500] or m['adjunto'] or 'sin texto'}»")
        if preferencias:
            estado += f"\nPreferencias de la persona:\n{preferencias[:800]}"
        for orden, opciones in (("si", [OPCION_SI, OPCION_NO]), ("no", [OPCION_NO, OPCION_SI])):
            filas.append({"id": f"{i}-{orden}", "state": estado, "question": PREGUNTA,
                          "options": [{"id": f"o{j}", "description": d} for j, d in enumerate(opciones)]})
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(json.dumps(x, ensure_ascii=False) for x in filas))
        salida = subprocess.run([str(LOCALJEV), "-m", "localjev.cli", "score", "--input", f.name],
                                capture_output=True, text=True, timeout=120, cwd=CASA / "src/localjev",
                                env={**os.environ, "HOME": str(CASA)})
        os.unlink(f.name)
        primera = {}
        for linea_json in salida.stdout.splitlines():
            r = json.loads(linea_json)
            primera[r["id"]] = r["probabilities"]["A"]
    except Exception:
        return [None] * len(mensajes)
    resultado = []
    for i in range(len(mensajes)):
        if f"{i}-si" in primera and f"{i}-no" in primera:
            resultado.append(round((primera[f"{i}-si"] + 1 - primera[f"{i}-no"]) / 2, 4))
        else:
            resultado.append(None)
    return resultado


# --- estado ----------------------------------------------------------------

def leer_estado() -> dict | None:
    try:
        return json.loads(ESTADO.read_text())
    except (OSError, ValueError):
        return None


def guardar_estado(estado: dict) -> None:
    ESTADO.parent.mkdir(parents=True, exist_ok=True)
    temporal = ESTADO.with_suffix(".tmp")
    temporal.write_text(json.dumps(estado))
    os.chmod(temporal, 0o600)
    temporal.replace(ESTADO)


def registrar(filas: list[dict]) -> None:
    REGISTRO.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not REGISTRO.exists()
    with REGISTRO.open("a", encoding="utf-8") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    if nuevo:
        os.chmod(REGISTRO, 0o600)


def preferencias() -> str:
    try:
        return AVISOS.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# --- pasada ------------------------------------------------------------------

def linea(etiqueta: str, m: dict) -> str:
    hora = m["cuando"].astimezone(MADRID).strftime("%H:%M") if m["cuando"] else "?"
    grupo = m["chat"].endswith("@g.us")
    quien = m["remitente"].split("@")[0] if grupo else m["nombre_chat"]
    texto = m["texto"][:400] or ""
    if m["adjunto"]:
        texto = f"[{m['adjunto']}{': ' + m['archivo'] if m['archivo'] else ''}] {texto}".strip()
    donde = f" en {m['nombre_chat']} (grupo)" if grupo else ""
    return f"[{etiqueta}] {hora} {quien}{donde}: {texto or '(sin texto)'}"


def pasada(ahora: datetime | None = None) -> str:
    ahora = ahora or datetime.now(timezone.utc)
    estado = leer_estado()
    if not DB.exists():
        return CALLA  # sin vincular todavía: el aviso de desvinculado lo da la ficha
    try:
        mensajes, maximo = nuevos((estado or {}).get("rowid", 0))
    except sqlite3.Error:
        return CALLA
    if estado is None:
        guardar_estado({"rowid": maximo, "pasada": 0, "hasta": ahora.isoformat()})
        return CALLA

    desde = instante(estado.get("hasta")) if estado.get("hasta") else None
    recientes = [m for m in mensajes if m["cuando"] and ahora - m["cuando"] <= ANTIGUEDAD_MAXIMA
                 and (desde is None or m["cuando"] >= desde - MARGEN)]
    recientes = recientes[-MAXIMO:]
    numero = estado.get("pasada", 0) + 1
    estado.update(rowid=maximo, pasada=numero, hasta=ahora.isoformat())
    if not recientes:
        guardar_estado(estado)
        return CALLA

    prefs = preferencias()
    probabilidades = puntuar(recientes, prefs)
    etiquetas = {}
    filas = []
    for i, (m, p_local) in enumerate(zip(recientes, probabilidades), 1):
        etiqueta = f"m{i}"
        etiquetas[etiqueta] = [m["chat"], m["id"]]
        filas.append({"pasada": numero, "etiqueta": etiqueta, "id": m["id"], "chat": m["chat"],
                      "grupo": m["chat"].endswith("@g.us"), "nombre_chat": m["nombre_chat"],
                      "remitente": m["remitente"], "texto": m["texto"][:1000], "adjunto": m["adjunto"],
                      "cuando": m["cuando"].isoformat(), "p_local": p_local,
                      "registrado": ahora.isoformat()})
    registrar(filas)
    # El plugin empareja la línea IMPORTANTES de la respuesta con esta pasada.
    estado["pendiente"] = {"pasada": numero, "etiquetas": etiquetas, "cuando": ahora.isoformat()}
    guardar_estado(estado)

    partes = [f"{len(recientes)} mensajes nuevos de WhatsApp para la persona:\n"]
    partes.extend(linea(f["etiqueta"], m) for f, m in zip(filas, recientes))
    if prefs:
        partes.append(f"\nPreferencias de la persona (de {AVISOS}):\n\n{prefs}")
    return "\n".join(partes)


if __name__ == "__main__":
    print(pasada())
    sys.exit(0)
