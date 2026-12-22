#!/usr/bin/env python3
"""Precarga un historial largo de chat en una instancia de prueba (pruebas/e2e/demo.sh).

    precargar_historial.py [--mensajes 400] [--dias 20] [--raiz DIR] [--borrar]

Escribe en `<raiz>/chat.sqlite3` (por defecto `$SECRETARIA_RAIZ_ESTADO`), con
`lasecre.chat_app.DiarioChat`, turnos de pregunta y respuesta repartidos en los
últimos `--dias` días y acabando hace unos minutos: entradas del dueño (ya
entregadas, para que el gateway no las conteste) y finales de la secre de
longitudes variadas (una línea, un párrafo, varios con Markdown). Sirve para
probar el rendimiento del scroll y la paginación hacia atrás de la app.

Es idempotente: cada fila lleva un `uid` `precarga-…`; otra pasada con el mismo
número no duplica. `--borrar` quita solo lo precargado. Solo para instancias de
prueba: no lo lances contra la de verdad.
"""
from __future__ import annotations

import argparse
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lasecre.chat_app import DiarioChat

PREGUNTAS = [
    "¿Qué tengo hoy?", "¿Me ha escrito alguien importante?", "Recuérdame llamar a la gestoría",
    "¿Cuándo es la próxima entrega?", "Resúmeme el correo de ayer", "¿Hay algo urgente?",
    "Mueve el dentista al jueves", "¿Qué te dije antes?", "Gracias", "Vale",
    "¿Qué tiempo hará mañana?", "Apúntame que tengo que comprar pilas",
    "¿Me puedes explicar lo del justificante con calma?", "¿Y la semana que viene?",
    "Cuéntame todo lo pendiente, con detalle", "ok", "Perfecto, mándalo",
]

CORTAS = [
    "Hecho.", "Vale, apuntado.", "No hay nada urgente ahora mismo.",
    "Mañana a las 9:00 te lo recuerdo.", "Sí, ya está enviado.", "De nada 🙂",
]

PARRAFOS = [
    "Hoy tienes la reunión de las 10:00 y la cena con Ana a las 21:00. Entre medias, "
    "la tarde está libre.",
    "Del correo, lo único que pide respuesta es el hilo con la gestoría: quieren el "
    "justificante antes del viernes. Te he dejado un borrador corto.",
    "## Pendiente\n\n- **Gestoría**: el justificante, antes del viernes.\n- **Dentista**: "
    "se solapa con la reunión del martes.\n- **Biblioteca**: devolver dos libros.",
    "El martes se solapan la reunión de las 10:00 y el dentista de las 10:30. Propongo "
    "mover el dentista al jueves a la misma hora; no lo muevo sin tu sí.",
    "La búsqueda que he hecho es esta, por si quieres repetirla:\n\n```\ndesde: lunes\n"
    "hasta: domingo\nfiltro: sin boletines\n```",
    "Tres correos de esta semana eran del mismo remitente con el mismo asunto. Los he "
    "juntado en uno; el original sigue en Gmail.",
    "Mañana hará sol por la mañana y lloverá a partir de las 18:00. Si sales tarde, "
    "lleva paraguas.",
]


def respuesta(rng: random.Random) -> str:
    tipo = rng.choices(("corta", "parrafo", "larga"), weights=(4, 4, 2))[0]
    if tipo == "corta":
        return rng.choice(CORTAS)
    if tipo == "parrafo":
        return rng.choice(PARRAFOS)
    return "\n\n".join(rng.sample(PARRAFOS, k=rng.randint(3, 6)))


def borrar(raiz: Path) -> int:
    ruta = raiz / "chat.sqlite3"
    if not ruta.exists():
        return 0
    db = sqlite3.connect(ruta, timeout=10, isolation_level=None)
    try:
        return db.execute("DELETE FROM eventos WHERE uid LIKE 'precarga-%'").rowcount
    finally:
        db.close()


def precargar(raiz: Path, mensajes: int, dias: float, semilla: int = 7) -> int:
    """Escribe `mensajes` filas (la mitad entradas, la mitad finales). Devuelve las nuevas."""
    rng = random.Random(semilla)
    diario = DiarioChat(raiz)
    turnos = max(1, mensajes // 2)
    ahora = datetime.now(timezone.utc)
    inicio = ahora - timedelta(days=dias)
    paso = (ahora - timedelta(minutes=5) - inicio) / turnos
    nuevas = 0
    for i in range(turnos):
        momento = inicio + paso * i
        uid = f"precarga-{i:05d}"
        _, nuevo = diario.registrar_entrada(uid, rng.choice(PREGUNTAS), ahora=momento)
        diario.marcar_entregado(uid, ahora=momento)
        nuevas += int(nuevo)
        antes = diario.ultimo_seq()
        diario.registrar_salida("final", {"texto": respuesta(rng), "turno": uid, "n": 1},
                                uid=f"precarga-final-{i:05d}",
                                ahora=momento + timedelta(seconds=rng.randint(3, 40)))
        nuevas += int(diario.ultimo_seq() > antes)
    return nuevas


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    ap.add_argument("--mensajes", type=int, default=400, help="filas en total (por defecto 400)")
    ap.add_argument("--dias", type=float, default=20, help="días que abarca (por defecto 20)")
    ap.add_argument("--raiz", default=os.environ.get("SECRETARIA_RAIZ_ESTADO"),
                    help="estado de la instancia (por defecto $SECRETARIA_RAIZ_ESTADO)")
    ap.add_argument("--borrar", action="store_true", help="quita solo lo precargado")
    a = ap.parse_args()
    if not a.raiz:
        print("falta --raiz o SECRETARIA_RAIZ_ESTADO", file=sys.stderr)
        return 2
    raiz = Path(a.raiz)
    if a.borrar:
        print(f"borradas {borrar(raiz)} filas precargadas de {raiz / 'chat.sqlite3'}")
        return 0
    if not 2 <= a.mensajes <= 5000 or not 0 < a.dias < 30:
        print("--mensajes entre 2 y 5000; --dias entre 0 y 30 (el diario poda a los 30)",
              file=sys.stderr)
        return 2
    nuevas = precargar(raiz, a.mensajes, a.dias)
    total = DiarioChat(raiz).ultimo_seq()
    print(f"precargadas {nuevas} filas nuevas en {raiz / 'chat.sqlite3'} (último seq {total})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
