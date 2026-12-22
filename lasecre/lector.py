"""El lector de fondo: el correo y el calendario de la persona llenan los Plazos, la Bandeja
y «Esta semana» sin que nadie lo pida.

    secre lector [--sin-modelo] [--presupuesto N] [--presupuesto-dia N]

Lo lanza su timer (`lasecre/unidades_nucleo.py`, cada 20 minutos) y `secre setup apps` en cuanto
la persona conecta Gmail o Calendar. Una pasada:

1. Las cuentas que la persona conectó en Composio con su propia clave
   (`COMPOSIO_API_KEY` del `.env` del perfil): cada Gmail y cada Google Calendar es una
   fuente con su cursor (`correo:<id>`, `calendar:<id>`). Sin clave o sin ninguna de
   esas cuentas, calla: ni una lectura más ni un token.
2. La primera vez de cada cuenta, el correo de los últimos `PRIMERA_VEZ` (30 días, lo
   que promete el onboarding), hasta `MAX_PAGINAS_PRIMERA` páginas; después, desde su
   cursor. El calendario, lo que cambió en los próximos 30 días.
3. `lasecre.frentes.pasada`: reglas sin modelo (Nivel 0) y lo ambiguo en un solo lote al
   modelo de la instancia (`lasecre.modelo_fondo.para_el_lector`), dentro del
   presupuesto de la pasada y del día. Sin modelo (o con «solo local» y un modelo de la
   nube), lo ambiguo espera en la cola y no se gasta nada.
4. Escribe `frentes.json` (lo leen `GET /api/plazos` y «Esta semana") y pasa a la Bandeja
   (`eventos.Libro`, sin notificación) los correos que, según las reglas o el modelo,
   esperan algo de la persona; cuando dejan de esperarlo, se resuelven. Si algo cambió,
   avisa a la app (`bandeja_avisos.avisar_cambio`).

5. Después, lo que lean los módulos (`Modulo.lector`) y lo que la secre dice por su cuenta
   (`lasecre.presentacion`): lo que ha encontrado la primera vez, el resumen de las 8:00 y el
   aviso de cada plazo. Con la proactividad encendida, un correo nuevo que pide respuesta entra
   en la Bandeja por el repartidor, que decide si suena; la primera pasada nunca suena.

Solo lee: nunca envía, borra ni marca nada. Imprime una línea de JSON y sale con 0 aunque
una fuente falle (va en `fallos` y su cursor no avanza): un 1 dejaría la unidad `failed`.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from lasecre import frentes as fr

PRIMERA_VEZ = timedelta(days=30)
MAX_CORREOS = 50                 # por página
MAX_PAGINAS_PRIMERA = 10         # hasta 500 correos la primera vez
MAX_PAGINAS = 2
MARGEN = timedelta(minutes=2)
HORIZONTE_CALENDAR = timedelta(days=30)
# Google rechaza un `updatedMin` de hace unas cuatro semanas (`updatedMinTooLongAgo`).
VENTANA_CALENDAR = timedelta(days=20)
GMAIL, CALENDAR = "gmail", "googlecalendar"
ESTADO = "lector-estado.json"
ORIGEN = "lector"

Ejecutar = Callable[[str, dict, "str | None"], dict]


@dataclass(frozen=True)
class Fuentes:
    """Lo que el lector necesita de Composio: las cuentas (`[(toolkit, id)]`) y una acción."""

    cuentas: Callable[[], list[tuple[str, str]]]
    ejecutar: Ejecutar


def fuentes_reales(env: dict) -> Fuentes | None:
    """Composio por HTTP con la clave del proyecto de la persona; None sin clave. Nunca la
    CLI ni las credenciales de otra cuenta (`~/.composio`)."""
    import os

    from lasecre import composio

    clave = (env.get("COMPOSIO_API_KEY") or "").strip()
    if not clave or "\n" in clave or "\r" in clave:
        return None
    http = composio.ClienteHTTP({"api_key": clave, "modo": "proyecto",
                                 "base_url": os.environ.get("SECRE_COMPOSIO_URL") or None})

    def sin_cli(*_a, **_k):
        raise OSError("sin CLI de composio")

    cliente = composio.Composio(ejecutar=sin_cli, http=http)

    def cuentas() -> list[tuple[str, str]]:
        return [((c.get("toolkit") or {}).get("slug") or "", str(c.get("id") or ""))
                for c in http.cuentas_activas() if c.get("id")]

    return Fuentes(cuentas=cuentas, ejecutar=cliente.ejecutar)


# --- las fuentes ---------------------------------------------------------------------------


class AdaptadorGmail:
    def __init__(self, ejecutar: Ejecutar, cuenta: str, ahora: datetime) -> None:
        self.ejecutar, self.cuenta, self.ahora = ejecutar, cuenta, ahora
        self.nombre = f"correo:{cuenta}"

    def novedades(self, desde: datetime | None) -> list[fr.Senal]:
        inicio = desde - MARGEN if desde else self.ahora - PRIMERA_VEZ
        datos = {"query": f"after:{int(inicio.timestamp())} -in:chats -category:promotions -category:social",
                 "max_results": MAX_CORREOS, "user_id": "me", "include_payload": False,
                 "verbose": True}   # sin verbose, `messageText` llega vacío
        senales: list[fr.Senal] = []
        for _ in range(MAX_PAGINAS if desde else MAX_PAGINAS_PRIMERA):
            pagina = self.ejecutar("GMAIL_FETCH_EMAILS", datos, self.cuenta)
            mensajes = pagina.get("messages")
            if not isinstance(mensajes, list):
                raise RuntimeError("Gmail devolvió una lista ilegible")
            senales += [s for m in mensajes if isinstance(m, dict) and (s := fr.senal_de_correo(m, self.cuenta))]
            siguiente = pagina.get("nextPageToken") or pagina.get("next_page_token")
            if not siguiente:
                break
            datos = {**datos, "page_token": siguiente}
        return senales


class AdaptadorCalendar:
    def __init__(self, ejecutar: Ejecutar, cuenta: str, ahora: datetime) -> None:
        self.ejecutar, self.cuenta, self.ahora = ejecutar, cuenta, ahora
        self.nombre = f"calendar:{cuenta}"
        self.leido_hasta: datetime | None = None

    def novedades(self, desde: datetime | None) -> list[fr.Senal]:
        datos = {"calendarId": "primary", "timeMin": self.ahora.isoformat(),
                 "timeMax": (self.ahora + HORIZONTE_CALENDAR).isoformat(), "singleEvents": True,
                 "showDeleted": True, "maxResults": 250,
                 "fields": "items(id,summary,start,status,updated,htmlLink,organizer,attendees)"}
        if desde:
            datos["updatedMin"] = max(desde - MARGEN, self.ahora - VENTANA_CALENDAR).isoformat()
        respuesta = self.ejecutar("GOOGLECALENDAR_EVENTS_LIST", datos, self.cuenta)
        items = respuesta.get("items", respuesta.get("events"))
        if not isinstance(items, list):
            raise RuntimeError("Calendar devolvió una lista ilegible")
        # La lectura cubre todo lo cambiado hasta ahora: el cursor avanza aunque no haya nada.
        self.leido_hasta = self.ahora
        return [s for e in items if (s := fr.senal_de_evento(e, self.ahora))]


def adaptadores(cuentas: list[tuple[str, str]], ejecutar: Ejecutar, ahora: datetime) -> list:
    clases = {GMAIL: AdaptadorGmail, CALENDAR: AdaptadorCalendar}
    return [clases[toolkit](ejecutar, cuenta, ahora) for toolkit, cuenta in cuentas
            if toolkit in clases and cuenta]


# --- la Bandeja ----------------------------------------------------------------------------


def _para_la_bandeja(f: fr.Frente, ahora: datetime) -> bool:
    """Un correo que espera algo de la persona, decidido por las reglas o por el modelo (lo
    provisional no) y vivo (lo que lleva semanas quieto va a «¿la dejamos morir?»)."""
    return (f.fuente == "correo" and f.estado == "abierto" and f.dueno == "dueno"
            and f.confianza != "baja" and not f.muerto(ahora))


def _firma(f: fr.Frente) -> str:
    vence = f.vence()
    return json.dumps([f.titulo, f.quien, f.espera, vence.isoformat() if vence else None], ensure_ascii=False)


def _evento(f: fr.Frente):
    from lasecre import eventos

    _, cuenta, hilo = (f.clave.split(":", 2) + ["", ""])[:3]
    quien = f.quien or f.contacto or "Correo"
    contexto = {"gmail_hilo": hilo, "cuenta": cuenta, "de": f.contacto or f.quien, "pide_respuesta": True}
    if f.plazo and f.plazo.plazo_confirmado and f.vence():
        contexto["plazo"] = {"vence": f.vence().isoformat(), "fuente": f.plazo.fuente,
                             "plazo_confirmado": True}
    return eventos.Evento(clave=f"{ORIGEN}:{f.clave}", origen=ORIGEN, grupo="correo",
                          titulo=f"{quien}: {f.titulo}"[:eventos.MAX_TITULO],
                          resumen=(f.espera or "")[:eventos.MAX_RESUMEN], url_externa=f.url or "",
                          contexto=contexto)


def _resuelto(clave: str):
    from lasecre import eventos

    return eventos.Evento(clave=f"{ORIGEN}:{clave}", origen=ORIGEN, grupo="correo", titulo="",
                          estado="resuelto")


def a_la_bandeja(raiz: Path, estado: fr.Estado, firmas: dict[str, str], ahora: datetime, emitir=None) -> int:
    """Con `emitir` (`Repartidor.emitir`), lo nuevo puede sonar; lo que solo cambia, no. Registra en el libro de la Bandeja lo nuevo o cambiado y resuelve lo que ya no
    espera nada. `firmas` (lo que ya está, por frente) se actualiza en sitio. Cuántos tocó."""
    from lasecre import eventos

    libro = eventos.Libro(raiz)
    tocados = 0
    for clave, f in sorted(estado.frentes.items()):
        if _para_la_bandeja(f, ahora):
            firma = _firma(f)
            if firmas.get(clave) != firma:
                if emitir is not None and clave not in firmas:
                    emitir(_evento(f))
                else:
                    libro.registrar(_evento(f), ahora)
                firmas[clave] = firma
                tocados += 1
        elif clave in firmas:
            libro.registrar(_resuelto(clave), ahora)
            del firmas[clave]
            tocados += 1
    for clave in [c for c in firmas if c not in estado.frentes]:
        libro.registrar(_resuelto(clave), ahora)
        del firmas[clave]
        tocados += 1
    return tocados


def _leer_estado(raiz: Path) -> dict:
    try:
        datos = json.loads((raiz / ESTADO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


# --- la pasada -----------------------------------------------------------------------------


def pasada(raiz: Path, fuentes: Fuentes | None, ahora: datetime, extractor=None,
           presupuesto: int = fr.PRESUPUESTO_N1, presupuesto_dia: int = fr.PRESUPUESTO_DIA, emitir=None) -> dict:
    raiz = Path(raiz)
    if fuentes is None:
        return {"ok": True, "estado": "sin_conexiones"}
    try:
        cuentas = fuentes.cuentas()
    except Exception as fallo:  # noqa: BLE001 — sin red no es un error de la persona
        return {"ok": True, "estado": "sin_respuesta", "fallos": [f"composio: {type(fallo).__name__}"]}
    lista = adaptadores(cuentas, fuentes.ejecutar, ahora)
    if not lista:
        return {"ok": True, "estado": "sin_conexiones"}

    almacen = fr.Almacen(raiz)
    estado = almacen.cargar()
    informe = fr.pasada(estado, lista, ahora, extractor=extractor, presupuesto_tokens=presupuesto,
                        presupuesto_dia=presupuesto_dia)
    almacen.guardar(estado, ahora)

    propio = _leer_estado(raiz)
    firmas = dict(propio.get("bandeja") or {})
    tocados = a_la_bandeja(raiz, estado, firmas, ahora, emitir if propio.get("ultima") else None)
    # `toolkits`: lo que ya leyó (`setup.despertar_lector` no lo vuelve a lanzar por ellas).
    toolkits = sorted({toolkit for toolkit, cuenta in cuentas if toolkit in (GMAIL, CALENDAR) and cuenta})
    fr.escribir_privado(raiz / ESTADO, json.dumps({"version": 1, "ultima": ahora.isoformat(), "toolkits": toolkits,
                                                   "bandeja": firmas}, ensure_ascii=False, indent=1))
    i = informe.como_dict()
    plazos_cambian = bool(i["abiertos"] or i["cerrados"] or i["tocados"])
    if tocados or plazos_cambian:
        from lasecre import bandeja_avisos

        bandeja_avisos.avisar_cambio(raiz, "avisos" if tocados else "plazos")
    return {"ok": True, "estado": "leido", "cuentas": [a.nombre for a in lista], "bandeja": tocados,
            "fallos": i["fallos"], "informe": i}


def de_modulos(raiz: Path, ahora: datetime) -> dict[str, dict]:
    """La pasada de cada módulo que tiene algo conectado. Uno que falla no para a los demás."""
    from lasecre import modulo

    salida: dict[str, dict] = {}
    for m in modulo.MODULOS.values():
        if m.lector is None:
            continue
        try:
            informe = m.lector(raiz, ahora)
        except Exception as fallo:  # noqa: BLE001
            informe = {"errores": {m.nombre: type(fallo).__name__}}
        if informe is not None:
            salida[m.nombre] = informe
    return salida


def entera(raiz: Path, fuentes: Fuentes | None, ahora: datetime, extractor=None, *,
           presupuesto: int = fr.PRESUPUESTO_N1, presupuesto_dia: int = fr.PRESUPUESTO_DIA,
           repartidor=None) -> dict:
    """Lo conectado, los módulos y lo que la secre dice por su cuenta."""
    from lasecre import presentacion

    if repartidor is None:
        from lasecre import avisos

        repartidor = avisos.Repartidor(raiz)
    r = pasada(raiz, fuentes, ahora, extractor, presupuesto, presupuesto_dia,
               emitir=repartidor.emitir if presentacion.activa(raiz) else None)
    modulos = de_modulos(raiz, ahora)
    if modulos:
        r["modulos"] = {n: {k: i[k] for k in ("leidas", "sin_sesion", "errores", "entregas") if k in i}
                        for n, i in modulos.items()}
    mal = r["estado"] == "sin_respuesta" or r.get("fallos") or any(
        i.get("errores") or i.get("sin_sesion") for i in modulos.values())
    dicho = presentacion.tras_leer(raiz, ahora, repartidor.emitir, leido=not mal)
    return {**r, "dicho": dicho} if dicho else r


def main(argv: list[str] | None = None) -> int:
    from lasecre import instancia, modelo_fondo, setup

    p = argparse.ArgumentParser(prog="secre lector", description="Lee el correo y el calendario conectados.")
    p.add_argument("--sin-modelo", action="store_true", help="solo las reglas (0 tokens)")
    p.add_argument("--presupuesto", type=int, default=fr.PRESUPUESTO_N1, help="tokens por pasada")
    p.add_argument("--presupuesto-dia", type=int, default=fr.PRESUPUESTO_DIA, help="tokens por día")
    a = p.parse_args(sys.argv[1:] if argv is None else argv)
    ent = setup.Entorno.desde_os()
    try:
        inst = instancia.leer(ent.raiz)
    except instancia.InstanciaRota as error:
        print(json.dumps({"ok": False, "estado": "instancia_rota", "detalle": str(error)}, ensure_ascii=False))
        return 0
    env = setup.leer_env(ent.env)
    extractor = None
    if not a.sin_modelo:
        modelo = modelo_fondo.para_el_lector(inst, env, solo_local=instancia.solo_local(ent.raiz))
        if modelo is not None:
            extractor = fr.ExtractorLLM(modelo_fondo.resumir(modelo, esfuerzo="low"))
    r = entera(ent.raiz, fuentes_reales(env), datetime.now(timezone.utc), extractor,
               presupuesto=a.presupuesto, presupuesto_dia=a.presupuesto_dia)
    if "informe" in r:
        i = r.pop("informe")
        r["resumen"] = {k: i[k] for k in ("nuevas", "n0", "n1_enviados", "n1_tokens", "n1_pendientes")}
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
