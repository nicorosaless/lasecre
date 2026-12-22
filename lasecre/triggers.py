"""Triggers v1: la secre reacciona a estímulos (plan-triggers, decisión del grill
del martes 15 de diciembre de 2026).

Un trigger es una fila de `vigilancias` (`lasecre.almacen`) con su tipo, sus
`parametros`, un `cursor` con lo último visto y la `proxima` vez que toca
mirarlo. Los tipos:

| Tipo | Se cumple cuando | Cómo se mira |
|---|---|---|
| `respuesta` | contestan a un correo que enviaste | el hilo, por Composio, cada 5 min (30 tras 48 h) |
| `remitente` | te escribe alguien concreto | una búsqueda por cuenta para todos, cada 5 min |
| `plazo` | un plazo se acerca (24 h y 2 h antes) | `plazos_app.plazos`, local |
| `evento` | un evento del calendario se acerca (30 min) | una lectura del calendario cada 15 min para todos |
| `fuente` | hay novedad en una fuente de un módulo | lo que diga el módulo (`Modulo.triggers`) |
| `tarea` / `pid` | acaba una tarea larga | el estado de la tarea / `/proc` |

**Comprobar un trigger nunca llama al modelo**: son lecturas baratas y
textos de plantilla. Ningún trigger envía, borra ni entrega nada: solo avisa
(un `eventos.Evento` por `Repartidor.emitir`, que decide si suena) o propone.

En la Bandeja, cada trigger vivo es una fila `vig:<id>` con
`contexto.vigilando` (el filtro «Vigilando»). Crear o cancelar uno se cuenta a
la app como un cambio con «Deshacer» (`lasecre.cambios`).

**Punto de extensión.** El núcleo no nombra ninguna institución. Un módulo
trae sus fuentes en `Modulo.triggers` (`() -> [FuenteTrigger]`); un trigger
`fuente` lleva `{"fuente": "<modulo>.<id>", …filtros}` y su comprobación es la
de la fuente.

Solo biblioteca estándar; las fuentes de fuera (Composio) entran inyectadas.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

from lasecre import instancia as _instancia
from lasecre.vigilancias import EstadoVigilancia, TipoVigilancia, Vigilancia

# La de `instancia.toml` (`[dueno].zona`) al arrancar el proceso; sin ella, Europe/Madrid.
ZONA = _instancia.zona_local()
TIPOS = tuple(t.value for t in TipoVigilancia)
MAX_VIVOS = 50
MAX_POR_TIPO = 20
# Cuánto vive cada tipo si nada lo cierra antes.
DURACION = {"respuesta": timedelta(days=30), "remitente": timedelta(days=90),
            "fuente": timedelta(days=90), "tarea": timedelta(days=1), "pid": timedelta(days=1)}
ANTELACIONES_PLAZO = (24 * 60, 2 * 60)   # minutos antes de que venza
ANTELACION_EVENTO = 30
CADA_CALENDARIO = timedelta(minutes=15)
VENTANA_CALENDARIO = timedelta(hours=36)
GRUPO = {"respuesta": "correo", "remitente": "correo", "plazo": "agenda", "evento": "agenda",
         "fuente": "agenda", "tarea": "caja", "pid": "caja"}
MAX_DISPAROS_POR_PASADA = 3


class TriggerInvalido(ValueError):
    """No se puede crear; el texto se le puede decir a la persona."""


class FuenteCaida(Exception):
    """La fuente no contestó: esta pasada no cumple ni cierra nada."""


@dataclass(frozen=True)
class Disparo:
    """Lo que se le cuenta a la persona cuando se cumple."""

    titulo: str
    resumen: str = ""
    urgencia: str = "normal"
    url: str = ""
    grupo: str = ""
    contexto: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Resultado:
    disparos: tuple[Disparo, ...] = ()
    cursor: dict | None = None        # None: el de antes
    cerrar: bool = False              # se cumplió del todo (o ya no tiene sentido)
    motivo: str = ""
    proxima_s: float | None = None    # None: el intervalo del tipo


@runtime_checkable
class FuenteTrigger(Protocol):
    """Lo que trae un módulo para el tipo `fuente`. `comprobar` es barata y sin
    modelo; si su origen no contesta, lanza `FuenteCaida`."""

    id: str
    nombre: str
    filtros: tuple[str, ...]
    intervalo_s: float

    def describir(self, parametros: dict) -> str: ...

    def comprobar(self, raiz: Path, parametros: dict, cursor: dict,
                  ahora: datetime) -> Resultado: ...


def fuentes_de_modulos(raiz: Path | None = None) -> dict[str, FuenteTrigger]:
    """Las fuentes de los módulos activos, por `<modulo>.<id>`."""
    from lasecre import modulo

    try:
        activos = modulo.activos(raiz) if raiz is not None else None
    except Exception:  # noqa: BLE001 — una instancia rota no tumba los triggers
        activos = None
    elegidos = (modulo.MODULOS if activos is None else
                {n: modulo.MODULOS[n] for n in modulo._con_requisitos(activos)})
    fuentes: dict[str, FuenteTrigger] = {}
    for nombre, m in elegidos.items():
        traer = getattr(m, "triggers", None)
        if traer is None:
            continue
        try:
            for f in traer():
                fuentes[f"{nombre}.{f.id}"] = f
        except Exception:  # noqa: BLE001 — un módulo roto no tumba los demás
            continue
    return fuentes


# --- textos ------------------------------------------------------------------------

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def cuando(momento: datetime, ahora: datetime) -> str:
    """«hoy a las 23:59», «mañana a las 9:00», «el lunes 21 de diciembre a las 10:00»."""
    local, hoy = momento.astimezone(ZONA), ahora.astimezone(ZONA).date()
    hora = f"{'a la' if local.hour == 1 else 'a las'} {local:%H:%M}"
    if local.date() == hoy:
        return f"hoy {hora}"
    if (local.date() - hoy).days == 1:
        return f"mañana {hora}"
    return f"el {_DIAS[local.weekday()]} {local.day} de {_MESES[local.month - 1]} {hora}"


def _corto(texto, tope: int = 80) -> str:
    texto = " ".join(str(texto or "").split())
    return texto if len(texto) <= tope else texto[: tope - 1] + "…"


def texto_vigilando(tipo: str, p: dict, descripcion: str = "",
                    fuente: FuenteTrigger | None = None) -> str:
    quien = _corto(p.get("quien") or p.get("direccion") or "", 40)
    if tipo == "respuesta":
        return f"Te aviso cuando conteste {quien or 'alguien'}" + (
            f" a «{_corto(p['asunto'], 50)}»" if p.get("asunto") else "")
    if tipo == "remitente":
        return f"Te aviso cuando te escriba {quien}"
    if tipo == "plazo":
        return f"Te aviso antes de que venza «{_corto(p.get('titulo') or descripcion, 60)}»"
    if tipo == "evento":
        return f"Te aviso antes de «{_corto(p.get('titulo') or descripcion, 60)}»"
    if tipo == "fuente":
        return fuente.describir(p) if fuente is not None else (descripcion or "Te aviso de lo nuevo")
    return f"Te aviso cuando acabe «{_corto(descripcion or p.get('titulo') or 'la tarea', 60)}»"


# --- validar y crear ------------------------------------------------------------------

_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _texto(p: dict, nombre: str, tope: int = 200) -> str:
    return " ".join(str(p.get(nombre) or "").split())[:tope]


def preparar(tipo: str, parametros: dict, ahora: datetime,
             fuentes: dict[str, FuenteTrigger] | None = None) -> tuple[str, dict, bool, datetime]:
    """`(objetivo, parametros limpios, repetir, expira_en)`. `TriggerInvalido` si no vale."""
    if tipo not in TIPOS:
        raise TriggerInvalido(f"el tipo es {', '.join(TIPOS)}")
    p = {k: v for k, v in (parametros or {}).items() if v not in (None, "", [])}
    if tipo == "respuesta":
        hilo, cuenta = _texto(p, "hilo", 64), _texto(p, "cuenta", 40) or "google"
        if not re.fullmatch(r"[0-9A-Za-z_-]{6,64}", hilo):
            raise TriggerInvalido("para vigilar una respuesta hace falta el hilo del correo (thread_id)")
        limpio = {"hilo": hilo, "cuenta": cuenta, "quien": _texto(p, "quien", 60),
                  "asunto": _texto(p, "asunto", 120)}
        return f"gmail:{cuenta}:{hilo}", limpio, False, ahora + DURACION["respuesta"]
    if tipo == "remitente":
        direccion = _texto(p, "direccion", 120).lower()
        if not _CORREO.match(direccion):
            raise TriggerInvalido("para vigilar a alguien hace falta su dirección de correo")
        limpio = {"direccion": direccion, "cuenta": _texto(p, "cuenta", 40) or "google",
                  "quien": _texto(p, "quien", 60) or direccion}
        return f"de:{direccion}", limpio, True, ahora + DURACION["remitente"]
    if tipo == "plazo":
        plazo = _texto(p, "plazo", 300)
        if not plazo:
            raise TriggerInvalido("di qué plazo vigilar (su id de plazos_listar)")
        antes = p.get("antelaciones_min") or list(ANTELACIONES_PLAZO)
        if not isinstance(antes, list) or not all(isinstance(a, int) and 0 < a <= 14 * 1440 for a in antes):
            raise TriggerInvalido("las antelaciones son minutos (de 1 a 20160)")
        limpio = {"plazo": plazo, "titulo": _texto(p, "titulo", 120),
                  "antelaciones_min": sorted(set(antes), reverse=True)}
        # Vive hasta un día después del plazo; el motor lo cierra antes al pasar.
        return f"plazo:{plazo}", limpio, False, ahora + timedelta(days=120)
    if tipo == "evento":
        evento = _texto(p, "evento", 200)
        if not evento:
            raise TriggerInvalido("di qué evento del calendario vigilar (su id)")
        antes = p.get("antelacion_min", ANTELACION_EVENTO)
        if not isinstance(antes, int) or not 0 < antes <= 1440:
            raise TriggerInvalido("la antelación son minutos (de 1 a 1440)")
        limpio = {"evento": evento, "titulo": _texto(p, "titulo", 120), "antelacion_min": antes}
        return f"cal:{evento}", limpio, False, ahora + timedelta(days=120)
    if tipo == "fuente":
        nombre = _texto(p, "fuente", 80)
        fuente = (fuentes or {}).get(nombre)
        if fuente is None:
            hay = ", ".join(sorted(fuentes or {})) or "ninguna"
            raise TriggerInvalido(f"no hay ninguna fuente «{nombre}» (hay: {hay})")
        limpio = {"fuente": nombre, **{f: _texto(p, f, 80) for f in fuente.filtros if p.get(f)}}
        filtros = ",".join(f"{f}={limpio[f]}" for f in fuente.filtros if f in limpio)
        return f"fuente:{nombre}:{filtros}", limpio, True, ahora + DURACION["fuente"]
    if tipo == "tarea":
        tarea = _texto(p, "tarea", 64)
        if not re.fullmatch(r"nav-[0-9A-Za-z-]{1,40}", tarea):
            raise TriggerInvalido("di qué tarea vigilar (su id nav-…)")
        return f"tarea:{tarea}", {"tarea": tarea, "titulo": _texto(p, "titulo", 120)}, False, \
            ahora + DURACION["tarea"]
    pid = str(p.get("pid") or "").strip()
    if not pid.isdigit() or int(pid) <= 0:
        raise TriggerInvalido("para vigilar un proceso hace falta su pid")
    return pid, {"pid": int(pid)}, False, ahora + DURACION["pid"]


def _almacen(raiz: Path, almacen=None):
    if almacen is not None:
        return almacen
    from lasecre.almacen import Almacen

    return Almacen(Path(raiz) / "estado.sqlite3")


def crear(raiz: Path, tipo: str, parametros: dict, *, descripcion: str = "", origen: str = "chat",
          ahora: datetime | None = None, almacen=None,
          fuentes: dict[str, FuenteTrigger] | None = None, contar: bool = True) -> dict:
    """Crea el trigger, su fila «Vigilando» y su cambio con «Deshacer». Si ya hay
    uno vivo igual, lo devuelve (`repetido`)."""
    from lasecre import cambios, eventos

    ahora = ahora or datetime.now(timezone.utc)
    raiz = Path(raiz)
    if tipo == "fuente" and fuentes is None:
        fuentes = fuentes_de_modulos(raiz)
    objetivo, p, repetir, expira = preparar(tipo, parametros, ahora, fuentes)
    almacen = _almacen(raiz, almacen)
    if origen == "chat":
        from lasecre import propuestas

        propuestas.encender(raiz, tipo)   # pedirlo hablando vuelve a encender sus propuestas
    vivas = [v for v in almacen.vigilancias_vivas(ahora) if v.tipo.value != "pid" or v.origen != "agente"]
    igual = next((v for v in vivas if v.tipo.value == tipo and v.objetivo == objetivo), None)
    if igual is not None:
        return {"ok": True, "id": igual.id, "texto": texto_vigilando(tipo, igual.parametros,
                igual.descripcion, (fuentes or {}).get(p.get("fuente", ""))), "repetido": True}
    if len(vivas) >= MAX_VIVOS or sum(v.tipo.value == tipo for v in vivas) >= MAX_POR_TIPO:
        raise TriggerInvalido("ya vigilo demasiadas cosas; cancela alguna antes")
    if tipo == "plazo" and not p.get("titulo"):
        p["titulo"] = _titulo_del_plazo(raiz, p["plazo"], ahora)
    descripcion = _corto(descripcion, 120)
    texto = texto_vigilando(tipo, p, descripcion, (fuentes or {}).get(p.get("fuente", "")))
    v = almacen.crear_vigilancia(TipoVigilancia(tipo), objetivo, descripcion, ahora,
                                 timeout_s=int((expira - ahora).total_seconds()),
                                 parametros=p, repetir=repetir, proxima=ahora, origen=origen)
    fila, _ = eventos.Libro(raiz).registrar(eventos.Evento(
        clave=f"vig:{v.id}", origen="vigilancia", grupo=GRUPO[tipo], urgencia="baja",
        titulo=texto, resumen="La secre está pendiente de esto.",
        contexto={"vigilando": True, "trigger": v.id, "tipo_trigger": tipo}), ahora)
    if fila is not None:
        almacen.actualizar_vigilancia(v.id, aviso=fila.short_id)
    cambio = None
    if contar:
        cambio = cambios.contar(raiz, "avisos", f"{texto}.", {"op": "cancelar_vigilancia", "id": v.id})
    return {"ok": True, "id": v.id, "texto": texto, "repetido": False, "cambio": cambio}


def _titulo_del_plazo(raiz: Path, id_: str, ahora: datetime) -> str:
    try:
        fila = next((f for f in _plazos_locales(raiz, ahora) if str(f.get("id")) == id_), None)
    except Exception:  # noqa: BLE001 — sin título, el texto genérico
        fila = None
    return _texto(fila or {}, "titulo", 120) or "ese plazo"


def cerrar(raiz: Path, v: Vigilancia, estado: EstadoVigilancia, motivo: str, ahora: datetime,
           almacen=None) -> None:
    """Cierra el trigger y su fila «Vigilando» (sin borrar nada)."""
    from lasecre import eventos

    almacen = _almacen(raiz, almacen)
    almacen.resolver_vigilancia(v.id, estado, ahora, motivo)
    libro = eventos.Libro(raiz)
    fila = libro.buscar(v.aviso) if v.aviso else None
    if fila is not None and fila.estado != "resuelto":
        libro.registrar(eventos.como_evento(fila, estado="resuelto"), ahora)


def cancelar(raiz: Path, id_: str, *, almacen=None, ahora: datetime | None = None) -> bool:
    """Deja de vigilar. False si no existe o ya no estaba viva."""
    almacen = _almacen(raiz, almacen)
    v = almacen.vigilancia(id_)
    if v is None or v.estado is not EstadoVigilancia.VIVA:
        return False
    cerrar(raiz, v, EstadoVigilancia.CANCELADA, "cancelada", ahora or datetime.now(timezone.utc),
           almacen)
    return True


def listar(raiz: Path, *, almacen=None, ahora: datetime | None = None) -> list[dict]:
    ahora = ahora or datetime.now(timezone.utc)
    return [{"id": v.id, "tipo": v.tipo.value, "texto": texto_vigilando(v.tipo.value, v.parametros,
             v.descripcion), "desde": v.creada_en.isoformat(), "hasta": v.expira_en.isoformat()}
            for v in _almacen(raiz, almacen).vigilancias_vivas(ahora)
            if v.tipo.value != "pid" or v.origen != "agente"]


def _deshacer_vigilancia(raiz: Path, datos: dict) -> None:
    cancelar(raiz, str(datos["id"]))


def _registrar_operacion() -> None:
    from lasecre import cambios

    cambios.registrar_operacion("cancelar_vigilancia", _deshacer_vigilancia)


_registrar_operacion()


# --- las fuentes de fuera -------------------------------------------------------------

class FuenteCorreo(Protocol):
    def hilo(self, cuenta: str, hilo: str) -> list[dict]: ...

    def buscar(self, cuenta: str, consulta: str) -> list[dict]: ...


# `calendario(desde, hasta) -> [{"id", "titulo", "inicio", "dia_completo"}]`; `FuenteCaida` si falla.
FuenteCalendario = Callable[[datetime, datetime], list[dict]]


def calendario_composio(composio=None, *, cuenta: str = "google",
                        calendario: str = "primary") -> FuenteCalendario:
    """Google Calendar por Composio, solo lectura."""
    def leer(desde: datetime, hasta: datetime) -> list[dict]:
        nonlocal composio
        if composio is None:
            from lasecre.composio import Composio

            composio = Composio()
        params = {"calendarId": calendario, "timeMin": desde.isoformat(), "timeMax": hasta.isoformat(),
                  "singleEvents": True, "orderBy": "startTime", "maxResults": 250,
                  "fields": "items(id,summary,start)"}
        try:
            datos = composio.ejecutar("GOOGLECALENDAR_EVENTS_LIST", params, cuenta)
        except Exception:  # noqa: BLE001
            raise FuenteCaida("calendario") from None
        salida = []
        for e in (datos or {}).get("items") or []:
            inicio = (e.get("start") or {}) if isinstance(e, dict) else {}
            momento = inicio.get("dateTime") or inicio.get("date")
            if e.get("id") and momento:
                salida.append({"id": e["id"], "titulo": e.get("summary") or "",
                               "inicio": momento, "dia_completo": "date" in inicio})
        return salida

    return leer


@dataclass
class Fuentes:
    """Todo lo que el motor lee del mundo, inyectable en las pruebas."""

    correo: FuenteCorreo | None = None
    calendario: FuenteCalendario | None = None
    plazos: Callable[[Path, datetime], list[dict]] | None = None
    modulos: dict[str, FuenteTrigger] | None = None

    @classmethod
    def reales(cls, raiz: Path) -> "Fuentes":
        from lasecre import lazos

        return cls(correo=lazos.FuenteGmail(), calendario=calendario_composio(),
                   modulos=fuentes_de_modulos(raiz))


def _plazos_locales(raiz: Path, ahora: datetime) -> list[dict]:
    from lasecre import plazos_app

    return plazos_app.plazos(raiz, ahora)["plazos"]


# --- el motor --------------------------------------------------------------------------

@dataclass(frozen=True)
class Disparado:
    """Lo que salió en una pasada, para el resumen de «Mientras estaba apagada…»."""

    trigger: str
    tipo: str
    titulo: str
    short_id: str | None


Emitir = Callable[["object"], object]   # `Repartidor.emitir(evento)` o un doble


class Motor:
    """Evalúa los triggers vivos que tocan. Lo llama el vigilante del gateway."""

    def __init__(self, raiz: Path, almacen, *, emitir: Emitir, fuentes: Fuentes | None = None,
                 reloj: Callable[[], datetime] | None = None) -> None:
        self.raiz = Path(raiz)
        self.almacen = almacen
        self.emitir = emitir
        self.fuentes = fuentes or Fuentes()
        self.reloj = reloj or (lambda: datetime.now(timezone.utc))
        self._calendario: tuple[datetime, list[dict]] | None = None
        self._tareas: dict[str, dict] = {}
        self._cerrojo = threading.Lock()
        self._atrasado = False   # al volver de una caída: lo atrasado no suena

    def latir(self, ahora: datetime | None = None) -> None:
        from lasecre import caidas

        caidas.latir(self.raiz, ahora or self.reloj())

    def mantener_latido(self) -> None:
        """Otro latido, solo si este proceso ya dio el primero: `al_volver` necesita leer
        antes el del proceso anterior para saber cuánto estuvo apagada."""
        from lasecre import caidas

        if caidas.late_este_proceso(self.raiz):
            caidas.latir(self.raiz, self.reloj())

    def al_volver(self, ahora: datetime | None = None, umbral: timedelta | None = None):
        """Al arrancar: si hubo un hueco, mira todos los triggers en el acto (sin
        que suene lo atrasado, salvo lo crítico) y emite «Mientras estaba
        apagada…». Devuelve el aviso o None. Nunca lanza."""
        from lasecre import caidas

        ahora = ahora or self.reloj()
        try:
            hueco = caidas.al_arrancar(self.raiz, ahora, umbral or caidas.UMBRAL_DORMIDA)
        except Exception:  # noqa: BLE001
            return None
        if hueco is None:
            return None
        self._atrasado = True
        try:
            disparados = self.pasada(ahora, todas=True)
        finally:
            self._atrasado = False
        try:
            return caidas.resumir(self.raiz, hueco[0], hueco[1], disparados, emitir=self.emitir,
                                  plazos=self.fuentes.plazos)
        except Exception:  # noqa: BLE001
            return None

    # El gateway le cuenta cómo van las tareas del navegador (`tareas_navegador`).
    def anotar_tarea(self, tarea: dict) -> None:
        if isinstance(tarea, dict) and tarea.get("id"):
            with self._cerrojo:
                self._tareas[str(tarea["id"])] = dict(tarea)

    def pasada(self, ahora: datetime | None = None, *, todas: bool = False) -> list[Disparado]:
        """Una pasada. `todas`: también las que aún no tocaban (al volver de una caída).
        Nunca lanza por un trigger: el que falla se reintenta con espera creciente."""
        ahora = ahora or self.reloj()
        salida: list[Disparado] = []
        try:
            todas_las = self.almacen.vigilancias()
        except Exception:  # noqa: BLE001
            return salida
        for v in todas_las:
            if (v.estado is EstadoVigilancia.VIVA and v.tipo is not TipoVigilancia.PID
                    and ahora > v.expira_en):
                cerrar(self.raiz, v, EstadoVigilancia.FALLIDA, "venció", ahora, self.almacen)
        vivas = [v for v in todas_las if v.viva(ahora) and v.tipo is not TipoVigilancia.PID]
        tocan = [v for v in vivas if todas or v.proxima is None or v.proxima <= ahora]
        if not tocan:
            return salida
        lotes = self._precargar(tocan, ahora)
        for v in tocan:
            try:
                resultado = self._evaluar(v, ahora, lotes)
            except FuenteCaida:
                fallos = int(v.cursor.get("fallos", 0)) + 1
                espera = min(300 * 2 ** (fallos - 1), 1800)
                self.almacen.actualizar_vigilancia(v.id, cursor={**v.cursor, "fallos": fallos},
                                                   proxima=ahora + timedelta(seconds=espera))
                continue
            except Exception:  # noqa: BLE001 — un trigger roto no para el resto
                self.almacen.actualizar_vigilancia(v.id, proxima=ahora + timedelta(minutes=30))
                continue
            try:
                salida.extend(self._aplicar(v, resultado, ahora))
            except Exception:  # noqa: BLE001 — sin avisar no se avanza: se reintenta en 1 min
                self.almacen.actualizar_vigilancia(v.id, proxima=ahora + timedelta(minutes=1))
        return salida

    def al_cumplir_pid(self, v: Vigilancia, motivo: str, ahora: datetime | None = None) -> None:
        """Una vigilancia de proceso pedida desde la app o el chat: a la Bandeja."""
        if v.origen == "agente":
            return
        ahora = ahora or self.reloj()
        self._aplicar(v, Resultado((Disparo(f"Ha terminado «{_corto(v.descripcion or v.objetivo, 60)}»",
                                            "El proceso ha acabado."),), cerrar=True), ahora)

    # interno ---------------------------------------------------------------------------

    def _precargar(self, tocan: list[Vigilancia], ahora: datetime) -> dict:
        lotes: dict = {"remitente": {}, "calendario": None}
        cuentas: dict[str, list[str]] = {}
        for v in tocan:
            if v.tipo is TipoVigilancia.REMITENTE:
                cuentas.setdefault(v.parametros.get("cuenta", "google"), []).append(
                    v.parametros["direccion"])
        if cuentas and self.fuentes.correo is not None:
            for cuenta, direcciones in cuentas.items():
                consulta = f"from:({' OR '.join(sorted(set(direcciones)))}) newer_than:2d"
                try:
                    lotes["remitente"][cuenta] = self.fuentes.correo.buscar(cuenta, consulta)
                except Exception:  # noqa: BLE001 — FuenteError o lo que sea: esta pasada no
                    lotes["remitente"][cuenta] = None
        if any(v.tipo is TipoVigilancia.EVENTO for v in tocan) and self.fuentes.calendario is not None:
            if self._calendario is None or ahora - self._calendario[0] >= CADA_CALENDARIO:
                try:
                    self._calendario = (ahora, self.fuentes.calendario(
                        ahora - timedelta(hours=1), ahora + VENTANA_CALENDARIO))
                except Exception:  # noqa: BLE001
                    self._calendario = None
            lotes["calendario"] = self._calendario[1] if self._calendario else None
        return lotes

    def _evaluar(self, v: Vigilancia, ahora: datetime, lotes: dict) -> Resultado:
        tipo = v.tipo
        if tipo is TipoVigilancia.RESPUESTA:
            return self._respuesta(v, ahora)
        if tipo is TipoVigilancia.REMITENTE:
            return self._remitente(v, ahora, lotes["remitente"])
        if tipo is TipoVigilancia.PLAZO:
            return self._plazo(v, ahora)
        if tipo is TipoVigilancia.EVENTO:
            return self._evento(v, ahora, lotes["calendario"])
        if tipo is TipoVigilancia.FUENTE:
            fuente = (self.fuentes.modulos or {}).get(v.parametros.get("fuente", ""))
            if fuente is None:
                return Resultado(cerrar=True, motivo="esa fuente ya no está activa")
            resultado = fuente.comprobar(self.raiz, dict(v.parametros), dict(v.cursor), ahora)
            if resultado.proxima_s is None:
                resultado = Resultado(resultado.disparos, resultado.cursor, resultado.cerrar,
                                      resultado.motivo, fuente.intervalo_s)
            return resultado
        if tipo is TipoVigilancia.TAREA:
            return self._tarea(v)
        return Resultado(proxima_s=60)

    def _respuesta(self, v: Vigilancia, ahora: datetime) -> Resultado:
        from lasecre import lazos

        if self.fuentes.correo is None:
            raise FuenteCaida("correo")
        p = v.parametros
        try:
            mensajes = self.fuentes.correo.hilo(p["cuenta"], p["hilo"])
        except Exception:  # noqa: BLE001
            raise FuenteCaida("correo") from None
        respuestas = [m for m in mensajes if lazos._de_otro(m)
                      and (lazos._cuando(m) or ahora) > v.creada_en]
        intervalo = 300 if ahora - v.creada_en < timedelta(hours=48) else 1800
        if not respuestas:
            return Resultado(proxima_s=intervalo)
        m = max(respuestas, key=lambda x: lazos._cuando(x) or ahora)
        de = str(m.get("sender") or "")
        quien = p.get("quien") or _nombre(de)
        disparo = Disparo(f"Ha contestado {quien}", f"«{_corto(m.get('subject') or p.get('asunto'), 100)}»",
                          urgencia="alta", grupo="correo",
                          contexto={"gmail_hilo": p["hilo"], "cuenta": p["cuenta"], "de": de,
                                    "pide_respuesta": True})
        return Resultado((disparo,), cerrar=True, motivo="contestaron")

    def _remitente(self, v: Vigilancia, ahora: datetime, lote: dict) -> Resultado:
        from lasecre import lazos

        p = v.parametros
        mensajes = lote.get(p.get("cuenta", "google"))
        if mensajes is None:
            raise FuenteCaida("correo")
        vistos = list(v.cursor.get("vistos") or [])
        nuevos = [m for m in mensajes
                  if p["direccion"] in str(m.get("sender") or "").lower()
                  and "SENT" not in lazos._etiquetas(m)
                  and (lazos._cuando(m) or ahora) > v.creada_en
                  and str(m.get("messageId") or m.get("id") or "") not in vistos]
        nuevos.sort(key=lambda m: lazos._cuando(m) or ahora)
        disparos = []
        for m in nuevos[:MAX_DISPAROS_POR_PASADA]:
            de = str(m.get("sender") or "")
            disparos.append(Disparo(
                f"Te ha escrito {p.get('quien') or _nombre(de)}", f"«{_corto(m.get('subject'), 100)}»",
                urgencia="alta", grupo="correo",
                contexto={"gmail_hilo": str(m.get("threadId") or ""), "cuenta": p.get("cuenta", "google"),
                          "de": de}))
        vistos += [str(m.get("messageId") or m.get("id") or "") for m in nuevos]
        return Resultado(tuple(disparos), cursor={"vistos": vistos[-100:]}, proxima_s=300)

    def _plazo(self, v: Vigilancia, ahora: datetime) -> Resultado:
        p = v.parametros
        try:
            filas = (self.fuentes.plazos or _plazos_locales)(self.raiz, ahora)
        except Exception:  # noqa: BLE001
            raise FuenteCaida("plazos") from None
        fila = next((f for f in filas if str(f.get("id")) == p["plazo"]), None)
        if fila is None:
            return Resultado(cerrar=True, motivo="ese plazo ya no está en Plazos")
        from lasecre import eventos

        vence = eventos._fecha(fila.get("fecha"))
        if vence is None:
            return Resultado(proxima_s=1800)
        if ahora >= vence:
            return Resultado(cerrar=True, motivo="el plazo ya ha pasado")
        avisados = set(v.cursor.get("hitos") or [])
        cruzados = [a for a in p["antelaciones_min"] if ahora >= vence - timedelta(minutes=a)]
        nuevos = [a for a in cruzados if a not in avisados]
        disparos: tuple[Disparo, ...] = ()
        if nuevos:
            # Tras una caída se cruzan varios a la vez: un solo aviso, el más cercano.
            confirmado = fila.get("plazo_confirmado") is True
            fuente = fila.get("fuente_nombre") or fila.get("fuente") or "Plazos"
            queda = vence - ahora
            urgencia = "critica" if queda <= timedelta(hours=1) else (
                "alta" if queda <= timedelta(hours=24) else "normal")
            titulo = _corto(fila.get("titulo") or p.get("titulo"), 80)
            disparos = (Disparo(
                f"«{titulo}» vence {cuando(vence, ahora)}",
                f"Fuente: {fuente}." + ("" if confirmado else " La fecha no está confirmada."),
                urgencia=urgencia, grupo="agenda", url=str(fila.get("url") or ""),
                contexto={"plazo": {"vence": vence.isoformat(), "fuente": fuente,
                                    "plazo_confirmado": confirmado}}),)
        avisados |= set(cruzados)
        pendientes = [vence - timedelta(minutes=a) for a in p["antelaciones_min"] if a not in avisados]
        if not pendientes:
            return Resultado(disparos, cursor={"hitos": sorted(avisados)}, cerrar=True,
                             motivo="avisado")
        hasta = min(pendientes) - ahora
        return Resultado(disparos, cursor={"hitos": sorted(avisados)},
                         proxima_s=max(30.0, min(hasta.total_seconds(), 300.0)))

    def _evento(self, v: Vigilancia, ahora: datetime, calendario: list[dict] | None) -> Resultado:
        from lasecre import eventos

        if calendario is None:
            raise FuenteCaida("calendario")
        p = v.parametros
        e = next((x for x in calendario if str(x.get("id")) == p["evento"]), None)
        if e is None:
            visto = eventos._fecha(v.cursor.get("inicio"))
            if visto is not None and ahora - timedelta(hours=1) <= visto <= ahora + VENTANA_CALENDARIO:
                return Resultado(cerrar=True, motivo="el evento ya no está en el calendario")
            return Resultado(proxima_s=CADA_CALENDARIO.total_seconds())
        if e.get("dia_completo"):
            dia = datetime.fromisoformat(str(e["inicio"])[:10])
            inicio = datetime(dia.year, dia.month, dia.day, 8, 0, tzinfo=ZONA)
            avisar = inicio
        else:
            inicio = eventos._fecha(e["inicio"])
            avisar = inicio - timedelta(minutes=p["antelacion_min"])
        cursor = {"inicio": inicio.isoformat()}
        if ahora < avisar:
            return Resultado(cursor=cursor,
                             proxima_s=max(30.0, min((avisar - ahora).total_seconds(), 900.0)))
        if ahora > inicio + timedelta(minutes=10):
            return Resultado(cursor=cursor, cerrar=True, motivo="el evento ya empezó")
        titulo = _corto(e.get("titulo") or p.get("titulo"), 80)
        texto = (f"Hoy tienes «{titulo}»" if e.get("dia_completo")
                 else f"«{titulo}» empieza {cuando(inicio, ahora)}")
        disparo = Disparo(texto, "Fuente: tu calendario.", urgencia="alta", grupo="agenda",
                          contexto={"evento": p["evento"], "inicio": inicio.isoformat()})
        return Resultado((disparo,), cursor=cursor, cerrar=True, motivo="avisado")

    def _tarea(self, v: Vigilancia) -> Resultado:
        with self._cerrojo:
            tarea = self._tareas.get(v.parametros["tarea"])
        estado = (tarea or {}).get("estado")
        if estado not in ("hecha", "fallida", "parada"):
            return Resultado(proxima_s=5)
        titulo = _corto(v.descripcion or (tarea or {}).get("titulo") or v.parametros.get("titulo"), 60)
        texto = {"hecha": f"Ha terminado «{titulo}»", "fallida": f"No he podido terminar «{titulo}»",
                 "parada": f"Se ha parado «{titulo}»"}[estado]
        return Resultado((Disparo(texto, str((tarea or {}).get("motivo") or ""),
                                  urgencia="normal" if estado == "hecha" else "alta"),),
                         cerrar=True, motivo=estado)

    def _aplicar(self, v: Vigilancia, resultado: Resultado, ahora: datetime) -> list[Disparado]:
        from lasecre import eventos

        hechos: list[Disparado] = []
        for n, d in enumerate(resultado.disparos):
            if self._atrasado and d.urgencia != "critica":
                # Lo que tocaba durante la caída va en el resumen, sin sonar una a una.
                d = Disparo(d.titulo, d.resumen, "baja", d.url, d.grupo, d.contexto)
            evento = eventos.Evento(
                clave=f"trigger:{v.id}:{int(ahora.timestamp())}:{n}", origen="trigger",
                grupo=d.grupo or GRUPO.get(v.tipo.value, "caja"), urgencia=d.urgencia,
                titulo=_corto(d.titulo, eventos.MAX_TITULO), resumen=_corto(d.resumen, 400),
                url_externa=d.url if eventos.url_valida(d.url) else "",
                contexto={**d.contexto, "trigger": v.id, "tipo_trigger": v.tipo.value})
            self.emitir(evento)
            fila = eventos.Libro(self.raiz).por_clave(evento.clave)
            hechos.append(Disparado(v.id, v.tipo.value, evento.titulo, fila.short_id if fila else None))
        cursor = resultado.cursor if resultado.cursor is not None else v.cursor
        cursor = {k: val for k, val in cursor.items() if k != "fallos"}
        # Cierra quien evalúa (`cerrar`): un plazo avisa dos veces antes de cerrarse.
        if resultado.cerrar:
            self.almacen.actualizar_vigilancia(v.id, cursor=cursor)
            cerrar(self.raiz, v, EstadoVigilancia.HECHA, resultado.motivo or "cumplida", ahora,
                   self.almacen)
        else:
            espera = resultado.proxima_s if resultado.proxima_s is not None else 300
            self.almacen.actualizar_vigilancia(v.id, cursor=cursor,
                                               proxima=ahora + timedelta(seconds=espera))
        return hechos


def _nombre(remitente: str) -> str:
    nombre = remitente.split("<", 1)[0].strip().strip('"')
    return nombre or remitente.strip("<> ") or "alguien"


__all__ = ["Disparado", "Disparo", "FuenteCaida", "FuenteTrigger", "Fuentes", "Motor", "Resultado",
           "TIPOS", "TriggerInvalido", "calendario_composio", "cancelar", "cerrar", "crear", "cuando",
           "fuentes_de_modulos", "listar", "preparar", "texto_vigilando"]
