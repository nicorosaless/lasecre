"""Vigilante de entregas del Racó y Atenea: solo el diff de bústies y plazos.

Nace del Lab 8 de APRNS (6 dic 2026): la bústia abrió el 25 nov, el plazo pasó
del 3 al 6 dic el 2 dic y en catorce días no salió un solo aviso. Esto compara
lo que dan las APIs con lo visto en la pasada anterior y emite, por clave
estable `raco:<id>` o `atenea:<id>`:

- `nueva`: bústia que no estaba, sin entregar y con plazo futuro. La primera
  vez que se lee una fuente solo se apunta la línea base; de ella únicamente
  se avisa lo que vence en 48 h o menos (un escalón, no una inundación).
- `plazo_movido`: cambió el plazo de algo aún sin entregar. Siempre avisa.
- `hito_48h` y `hito_6h`: una vez por escalón (`avisos_hito`). Si el plazo se
  aleja, los escalones que vuelven a quedar en el futuro se rearman.
- `entregada`: pasó a entregada; cierra el aviso (`resuelto`).

Como mucho un cambio por clave y pasada (el de más peso); los escalones que
ya cubre quedan marcados.

Reglas que no se negocian:

- Solo lectura por API, con el token que ya hay, de `jo/practiques` de la FIB
  (GET) y las `*_get_*` de Atenea. Nunca se lee ni se guarda el enunciado
  (`comentaris`, `intro`, adjuntos): solo título, asignatura y fechas.
- Sin token o con 401/403 no se intenta entrar: `SinSesion`, y como mucho un
  aviso cada 24 h (`ultimo_aviso_sesion`).
- Toda fecha sale tal cual de la API, con `fuente` y `plazo_confirmado`. Sin
  fecha, `plazo_iso` es None, `plazo_confirmado` False y no hay aviso de plazo.

El `jo/practiques` real (comprobado el 2026-12-02) no trae `id` ni estado de
entrega: el id del Racó es `<codi_asg>[:<grup>]:<slug(titol)>`, que no cambia
al mover el plazo, y `entregada` es None (desconocido) salvo que la API traiga
`entregada` o `lliurada` como booleano. Atenea sí: `mod_assign_get_submission_status`
(`submitted` es True, `new`/`draft`/`reopened` False y lo demás None).

`entregada` tiene tres valores y ninguno se inventa: True, False o None
(desconocido). Lo desconocido se avisa como pendiente (más vale un aviso de
más que una bústia perdida), pero no reabre lo que ya constaba entregado.

Estado en `<estado>/raco-entregas-estado.json` (0600, `tmp` + `os.replace`):

    {"version": 1, "entregas": {clave: {...}}, "avisos_hito": {clave: ["48h", "6h"]},
     "ultimo_aviso_sesion": iso | null, "fuentes_vistas": ["atenea", "raco"]}

Solo biblioteca estándar; sin red (los lectores reciben el cliente hecho).
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Iterable
from pathlib import Path
from zoneinfo import ZoneInfo

from lasecre import eventos
from lasecre.util.lectura import es_funcion_de_lectura as atenea_es_lectura
from lasecre_upc.raco.inventario import slug
from lasecre.util.fs import escribir_atomico

if TYPE_CHECKING:
    from lasecre.enrutador import ResultadoVerificacion

FICHERO_ESTADO = "raco-entregas-estado.json"
VERSION = 1
FUENTES = ("raco", "atenea")
ORIGEN = "vigilante-raco"
CLAVE_SESION = "vigilante-raco:sesion"
ZONA = ZoneInfo("Europe/Madrid")

RUTA_RACO = "jo/practiques"
FUENTE_RACO = "https://api.fib.upc.edu/v2/jo/practiques"
URL_RACO = "https://raco.fib.upc.edu/practiques/llista.jsp"
FUENTE_ATENEA = "atenea:mod_assign_get_assignments"
URL_ATENEA = "https://atenea.upc.edu/mod/assign/view.php?id={cmid}"
FUENTE_DE = {"raco": FUENTE_RACO, "atenea": FUENTE_ATENEA}
NOMBRE_DE = {"raco": "Racó", "atenea": "Atenea"}

# Escalones de más lejano a más cercano.
ESCALONES = (("48h", 48.0), ("6h", 6.0))
UMBRAL = dict(ESCALONES)
AVISO_SESION_CADA = timedelta(hours=24)
MAX_PAGINAS = 5
MAX_TITULO = 120

# Errores de la API (`ApiRacoError.estado`, `AteneaError.estado`) que son de
# sesión o de permisos, no de red.
_SIN_SESION = {"sesion_caducada", "reautorizar", "sin_autorizar", "sin_credenciales",
               "token_expuesto", "token_ilegible"}
_CODIGOS_SESION = {"401", "403"}
# `mod_assign_get_submission_status`: lo que Atenea da como no entregado.
_ATENEA_NO_ENTREGADA = {"new", "draft", "reopened", "notsubmitted"}
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre")


class SinSesion(Exception):
    """La fuente no tiene sesión o token válido. No se intenta entrar."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Entrega:
    id: str
    fuente: str          # "raco" | "atenea"
    asignatura: str
    titulo: str
    plazo_iso: str | None
    entregada: bool | None   # None = desconocido: la fuente no lo dice
    url: str
    modificada_iso: str | None

    @property
    def clave(self) -> str:
        return f"{self.fuente}:{self.id}"

    def como_dict(self) -> dict:
        return asdict(self)

    @property
    def estado_entrega(self) -> str:
        """`entregada`, `pendiente` o `desconocido`."""
        return {True: "entregada", False: "pendiente"}.get(self.entregada, "desconocido")

    @classmethod
    def desde_dict(cls, datos: dict) -> "Entrega":
        return cls(**{k: datos.get(k) for k in cls.__dataclass_fields__})


# --- fechas -----------------------------------------------------------------------


def _iso_local(valor) -> str | None:
    """`2026-12-06T23:59:00` (hora de Madrid, como la da la FIB) → ISO con zona."""
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        fecha = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    fecha = fecha.replace(tzinfo=ZONA) if fecha.tzinfo is None else fecha.astimezone(ZONA)
    return fecha.isoformat()


def _iso_epoch(valor) -> str | None:
    """Epoch de Moodle → ISO con zona; 0 o nada es «sin fecha»."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor <= 0:
        return None
    return datetime.fromtimestamp(valor, tz=ZONA).isoformat()


def _fecha(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        fecha = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=ZONA)


def horas_restantes(plazo_iso: str | None, ahora: datetime) -> float | None:
    return eventos.horas_hasta(plazo_iso, ahora, ZONA)


def fecha_humana(iso: str | None) -> str:
    fecha = _fecha(iso)
    if fecha is None:
        return "sin fecha"
    fecha = fecha.astimezone(ZONA)
    return f"el {_DIAS[fecha.weekday()]} {fecha.day} de {_MESES[fecha.month - 1]} a las {fecha:%H:%M}"


def _quedan(horas: float) -> str:
    if horas < 48:
        return f"en {max(1, round(horas))} h"
    return f"en {round(horas / 24)} días"


# --- adaptadores --------------------------------------------------------------------


def _corto(texto) -> str:
    return re.sub(r"\s+", " ", str(texto or "")).strip()[:MAX_TITULO]


def _resultados(payload) -> list:
    if isinstance(payload, dict):
        payload = payload.get("results")
    return [p for p in payload or [] if isinstance(p, dict)] if isinstance(payload, list) else []


def _entregada_raco(item: dict) -> bool | None:
    """True si algún campo lo dice, False si alguno lo niega y None si no hay dato."""
    valores = [item.get(c) for c in ("entregada", "lliurada") if isinstance(item.get(c), bool)]
    if not valores:
        return None
    return any(valores)


def extraer_raco(payload_practiques) -> list[Entrega]:
    """`jo/practiques` de la API v2 de la FIB (paginado `{results: [...]}` o lista)."""
    entregas = []
    for item in _resultados(payload_practiques):
        titulo = _corto(item.get("titol"))
        asignatura = _corto(item.get("codi_asg"))
        if not titulo or not asignatura:
            continue
        grup = _corto(item.get("grup"))
        id_ = ":".join(p for p in (asignatura, grup, slug(titulo)) if p)
        entregada = _entregada_raco(item)
        entregas.append(Entrega(id=id_, fuente="raco", asignatura=asignatura, titulo=titulo,
                                plazo_iso=_iso_local(item.get("data_limit")), entregada=entregada,
                                url=URL_RACO, modificada_iso=_iso_local(item.get("data_modificacio"))))
    return entregas


def _nombre_curso(curso: dict) -> str:
    nombre = _corto(curso.get("fullname") or curso.get("shortname"))
    nombre = re.sub(r"^\d+\s*-\s*", "", nombre)
    return re.sub(r"\s*\([^)]*\)\s*$", "", nombre) or nombre


def _estado_envio(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    intento = payload.get("lastattempt") or {}
    for campo in ("submission", "teamsubmission"):
        envio = intento.get(campo) if isinstance(intento, dict) else None
        if isinstance(envio, dict) and envio.get("status"):
            return str(envio["status"])
    return ""


def _entregada_atenea(payload) -> bool | None:
    estado = _estado_envio(payload).strip().lower()
    if estado == "submitted":
        return True
    if estado in _ATENEA_NO_ENTREGADA:
        return False
    return None


def extraer_atenea(payload_assignments, estados: dict | None = None) -> list[Entrega]:
    """`mod_assign_get_assignments` (+ `mod_assign_get_submission_status` por id)."""
    estados = {str(k): v for k, v in (estados or {}).items()}
    entregas = []
    cursos = payload_assignments.get("courses") if isinstance(payload_assignments, dict) else None
    for curso in cursos or []:
        if not isinstance(curso, dict):
            continue
        asignatura = _nombre_curso(curso)
        for tarea in curso.get("assignments") or []:
            if not isinstance(tarea, dict) or tarea.get("id") is None:
                continue
            titulo = _corto(tarea.get("name"))
            if not titulo:
                continue
            cmid = tarea.get("cmid")
            entregas.append(Entrega(
                id=str(tarea["id"]), fuente="atenea", asignatura=asignatura, titulo=titulo,
                plazo_iso=_iso_epoch(tarea.get("duedate")),
                entregada=_entregada_atenea(estados.get(str(tarea["id"]))),
                url=URL_ATENEA.format(cmid=cmid) if cmid else "https://atenea.upc.edu/",
                modificada_iso=_iso_epoch(tarea.get("timemodified"))))
    return entregas


# --- lectores (el cliente lo pone quien llama) ----------------------------------------


def _es_sin_sesion(exc: Exception) -> str | None:
    estado = getattr(exc, "estado", None)
    if estado in _SIN_SESION:
        return estado
    if estado == "error_http" and str(exc).rsplit(" ", 1)[-1] in _CODIGOS_SESION:
        return f"error_http {str(exc).rsplit(' ', 1)[-1]}"
    return None


def leer_raco(api) -> list[Entrega]:
    """`api.get` de `lasecre_upc.raco.api.ApiRaco`: GET de `jo/practiques` y sus páginas."""
    entregas, ruta = [], RUTA_RACO
    try:
        for _ in range(MAX_PAGINAS):
            pagina = api.get(ruta)
            entregas += extraer_raco(pagina)
            siguiente = pagina.get("next") if isinstance(pagina, dict) else None
            if not siguiente:
                break
            ruta = siguiente
    except Exception as exc:
        motivo = _es_sin_sesion(exc)
        if motivo:
            raise SinSesion(motivo) from None
        raise
    return entregas


def leer_atenea(api, ahora: datetime) -> list[Entrega]:
    """`api.llamar` de `lasecre_upc.atenea.ApiAtenea`, solo funciones `*_get_*`. El
    estado de entrega se pide solo de lo que aún no ha vencido."""
    try:
        info = api.llamar("core_webservice_get_site_info")
        cursos = api.llamar("core_enrol_get_users_courses", {"userid": info["userid"]})
        ids = [c["id"] for c in cursos or [] if isinstance(c, dict) and c.get("id")]
        if not ids:
            return []
        tareas = api.llamar("mod_assign_get_assignments", {"courseids": ids})
        estados = {}
        for entrega in extraer_atenea(tareas):
            horas = horas_restantes(entrega.plazo_iso, ahora)
            if horas is not None and horas > 0:
                estados[entrega.id] = api.llamar("mod_assign_get_submission_status",
                                                 {"assignid": int(entrega.id)})
    except Exception as exc:
        motivo = _es_sin_sesion(exc)
        if motivo:
            raise SinSesion(motivo) from None
        raise
    return extraer_atenea(tareas, estados)


# --- estado ------------------------------------------------------------------------


def estado_vacio() -> dict:
    return {"version": VERSION, "entregas": {}, "avisos_hito": {}, "ultimo_aviso_sesion": None,
            "fuentes_vistas": []}


def normalizar(estado) -> dict:
    base = estado_vacio()
    if not isinstance(estado, dict) or estado.get("version", VERSION) != VERSION:
        return base
    for clave in ("entregas", "avisos_hito"):
        if isinstance(estado.get(clave), dict):
            base[clave] = estado[clave]
    if isinstance(estado.get("ultimo_aviso_sesion"), str):
        base["ultimo_aviso_sesion"] = estado["ultimo_aviso_sesion"]
    if isinstance(estado.get("fuentes_vistas"), list):
        base["fuentes_vistas"] = [f for f in estado["fuentes_vistas"] if f in FUENTES]
    return base


def leer_estado(raiz: Path) -> dict:
    try:
        return normalizar(json.loads((Path(raiz) / FICHERO_ESTADO).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return estado_vacio()


def guardar_estado(raiz: Path, estado: dict) -> None:
    escribir_atomico(Path(raiz) / FICHERO_ESTADO,
                     json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True))


# --- el diff -----------------------------------------------------------------------


def _ordenar(hitos) -> list[str]:
    return [n for n, _ in ESCALONES if n in set(hitos)]


def _cruzados(horas: float | None) -> set[str]:
    if horas is None or horas <= 0:
        return set()
    return {n for n, umbral in ESCALONES if horas <= umbral}


def _pendiente(horas: float | None, hitos: list[str]) -> str | None:
    """El escalón más urgente cruzado y aún sin avisar."""
    for nombre, _ in reversed(ESCALONES):
        if nombre in _cruzados(horas) and nombre not in hitos:
            return nombre
    return None


def _cambio(tipo: str, entrega: Entrega, horas: float | None, **extra) -> dict:
    return {"tipo": tipo, "clave": entrega.clave, "entrega": entrega.como_dict(),
            "horas_restantes": round(horas, 2) if horas is not None else None,
            "plazo_confirmado": entrega.plazo_iso is not None, **extra}


def calcular_diff(previo, actuales: list[Entrega], ahora: datetime, *,
                  primera_pasada: bool = False, fuentes=None) -> tuple[list[dict], dict]:
    """Los cambios que merecen aviso y el estado nuevo. `fuentes`: las que se
    leyeron bien en esta pasada (por defecto, todas); lo de las demás se
    conserva tal cual."""
    previo = normalizar(previo)
    leidas = set(FUENTES if fuentes is None else fuentes)
    vistas = set(previo["fuentes_vistas"])
    entregas = {k: v for k, v in previo["entregas"].items() if v.get("fuente") not in leidas}
    avisos_hito = {k: list(v) for k, v in previo["avisos_hito"].items() if k in entregas}
    cambios: list[dict] = []

    for entrega in actuales:
        if entrega.fuente not in leidas:
            continue
        clave = entrega.clave
        antes = previo["entregas"].get(clave)
        if entrega.entregada is None and antes and antes.get("entregada") is True:
            # Que la fuente calle no deshace una entrega que ya constaba.
            entrega = replace(entrega, entregada=True)
        hitos = _ordenar(previo["avisos_hito"].get(clave, []))
        horas = horas_restantes(entrega.plazo_iso, ahora)
        futura = horas is not None and horas > 0
        cambio = None

        if antes is None:
            if entrega.entregada is not True and futura:
                if primera_pasada or entrega.fuente not in vistas:
                    escalon = _pendiente(horas, hitos)
                    if escalon:
                        cambio = _cambio(f"hito_{escalon}", entrega, horas)
                else:
                    cambio = _cambio("nueva", entrega, horas)
                hitos = _ordenar(set(hitos) | _cruzados(horas))
        elif entrega.entregada is True and antes.get("entregada") is not True:
            cambio = _cambio("entregada", entrega, horas)
        elif entrega.entregada is not True:
            anterior = antes.get("plazo_iso")
            movido = (entrega.plazo_iso is not None
                      and _fecha(entrega.plazo_iso) != _fecha(anterior))
            if movido:
                # Rearma lo que vuelve a quedar en el futuro; lo ya cruzado lo cubre este aviso.
                hitos = [h for h in hitos if horas is not None and horas <= UMBRAL[h]]
                cambio = _cambio("plazo_movido", entrega, horas, plazo_anterior=anterior,
                                 plazo_nuevo=entrega.plazo_iso)
                hitos = _ordenar(set(hitos) | _cruzados(horas))
            elif futura:
                escalon = _pendiente(horas, hitos)
                if escalon:
                    cambio = _cambio(f"hito_{escalon}", entrega, horas)
                    hitos = _ordenar(set(hitos) | _cruzados(horas))

        if cambio:
            cambios.append(cambio)
        entregas[clave] = entrega.como_dict()
        if hitos:
            avisos_hito[clave] = hitos

    estado = {"version": VERSION, "entregas": entregas, "avisos_hito": avisos_hito,
              "ultimo_aviso_sesion": previo["ultimo_aviso_sesion"],
              "fuentes_vistas": sorted(vistas | leidas)}
    return cambios, estado


def revisar_sesion(estado, sin_sesion: dict[str, str], ahora: datetime, *,
                   todas_ok: bool) -> tuple[dict | None, dict]:
    """Un aviso de «sin sesión» cada 24 h como mucho; se cierra cuando todas
    las fuentes vuelven a leerse bien."""
    estado = normalizar(estado)
    ultimo = _fecha(estado["ultimo_aviso_sesion"])
    if sin_sesion:
        if ultimo is not None and ahora - ultimo < AVISO_SESION_CADA:
            return None, estado
        estado["ultimo_aviso_sesion"] = ahora.isoformat()
        return {"tipo": "sin_sesion", "clave": CLAVE_SESION, "sin_sesion": dict(sorted(sin_sesion.items()))}, estado
    if todas_ok and ultimo is not None:
        estado["ultimo_aviso_sesion"] = None
        return {"tipo": "sesion_recuperada", "clave": CLAVE_SESION}, estado
    return None, estado


# --- eventos -------------------------------------------------------------------------


def _evento_sesion(cambio: dict) -> eventos.Evento:
    if cambio["tipo"] == "sesion_recuperada":
        return eventos.Evento(clave=CLAVE_SESION, origen=ORIGEN, grupo="cuentas", estado="resuelto",
                              titulo="El vigilante de entregas vuelve a leer el Racó y Atenea")
    detalle = ", ".join(f"{NOMBRE_DE.get(f, f)}: {m}" for f, m in cambio["sin_sesion"].items())
    return eventos.Evento(
        clave=CLAVE_SESION, origen=ORIGEN, grupo="cuentas", urgencia="normal",
        titulo="El vigilante de entregas no puede leer bústies ni plazos",
        resumen=(f"{detalle}. No entro por mi cuenta: hay que volver a autorizar la app "
                 "o renovar la clave. Mientras, no veo plazos nuevos ni cambios."),
        contexto={"sin_sesion": cambio["sin_sesion"], "tipo_cambio": "sin_sesion"})


def a_evento(cambio: dict) -> eventos.Evento:
    """El `Evento` del grupo `agenda` (o `cuentas`, si es de sesión) de un cambio."""
    if cambio["clave"] == CLAVE_SESION:
        return _evento_sesion(cambio)
    entrega = Entrega.desde_dict(cambio["entrega"])
    tipo, horas = cambio["tipo"], cambio.get("horas_restantes")
    que = f"{entrega.titulo} ({entrega.asignatura})"
    plazo = fecha_humana(entrega.plazo_iso)
    origen = NOMBRE_DE[entrega.fuente]
    contexto = {
        "plazo": {"vence": entrega.plazo_iso, "fuente": FUENTE_DE[entrega.fuente],
                  "plazo_confirmado": entrega.plazo_iso is not None},
        "asignatura": entrega.asignatura, "tipo_cambio": tipo, "url": entrega.url,
        "fuente": entrega.fuente,
        # Bandeja v3: el `origen` y el nombre que ve la app los pone el productor.
        "origen_app": entrega.fuente, "fuente_nombre": origen,
        "estado_entrega": "entregada" if tipo == "entregada" else entrega.estado_entrega,
        "grupo_digest": grupo_digest(entrega.fuente, entrega.asignatura),
    }
    estado, urgencia = "abierto", "normal"
    if tipo == "entregada":
        estado = "resuelto"
        titulo = f"Entregada: {que}"
        resumen = f"{origen} ya la da por entregada."
    elif tipo == "plazo_movido":
        urgencia = "alta"
        contexto["plazo_anterior"] = cambio.get("plazo_anterior")
        titulo = f"Cambia el plazo de {que}"
        resumen = (f"Antes: {fecha_humana(cambio.get('plazo_anterior'))}. Ahora: {plazo}"
                   + (f", vence {_quedan(horas)}" if horas and horas > 0 else "") + f". Fuente: {origen}.")
    elif tipo == "nueva":
        urgencia = "alta" if horas is not None and horas <= UMBRAL["6h"] else "normal"
        titulo = f"Bústia nueva en {entrega.asignatura}: {entrega.titulo}"
        resumen = f"Vence {plazo} ({_quedan(horas)}). Fuente: {origen}."
    else:  # hito_48h / hito_6h
        urgencia = "alta" if tipo == "hito_6h" else "normal"
        titulo = f"{que} vence {_quedan(horas)}"
        resumen = f"Vence {plazo}. Fuente: {origen}."
    return eventos.Evento(clave=entrega.clave, origen=ORIGEN, grupo="agenda", estado=estado,
                          urgencia=urgencia, titulo=titulo[:eventos.MAX_TITULO],
                          resumen=resumen[:eventos.MAX_RESUMEN], url_externa=entrega.url,
                          contexto=contexto)


def emitir_cambios(repartidor, cambios: list[dict]) -> dict[str, str]:
    """Reparte los cambios con `repartidor.emitir`. Si la clave ya tiene un
    aviso abierto, lo cierra antes: el libro sumaría «×N» y `avisos.nivel` deja
    mudo lo repetido, y un escalón nuevo (plazo movido, 48 h, 6 h) tiene que sonar."""
    resultados = {}
    for cambio in cambios:
        evento = a_evento(cambio)
        if evento.estado != "resuelto":
            fila = repartidor.libro.por_clave(evento.clave)
            if fila is not None and fila.estado != "resuelto":
                repartidor.emitir(eventos.como_evento(fila, estado="resuelto"))
        resultados[evento.clave] = repartidor.emitir(evento)
    return resultados


def lectores_reales(raiz: Path, ahora: datetime, fuentes=FUENTES) -> dict:
    def raco():
        from lasecre_upc.raco.api import NOMBRE_FICHERO, AlmacenToken, ApiRaco

        return leer_raco(ApiRaco(AlmacenToken(raiz / NOMBRE_FICHERO)))

    def atenea():
        from lasecre_upc.atenea import ApiAtenea, token_guardado

        return leer_atenea(ApiAtenea(token=lambda: token_guardado(raiz)), ahora)

    todos = {"raco": raco, "atenea": atenea}
    return {f: todos[f] for f in fuentes}


def pasada(raiz: Path, ahora: datetime, *, seco: bool = False, lectores: dict | None = None,
           repartidor=None, primera_pasada: bool = False) -> dict:
    lectores = lectores if lectores is not None else lectores_reales(raiz, ahora)
    previo = leer_estado(raiz)
    entregas, leidas, sin_sesion, errores = [], [], {}, {}
    for fuente, leer in lectores.items():
        try:
            entregas += leer()
            leidas.append(fuente)
        except SinSesion as exc:
            sin_sesion[fuente] = exc.motivo
        except Exception as exc:  # noqa: BLE001 — una fuente caída no para la otra
            errores[fuente] = f"{type(exc).__name__}: {exc}"[:200]
    cambios, estado = calcular_diff(previo, entregas, ahora, primera_pasada=primera_pasada,
                                       fuentes=leidas)
    sesion, estado = revisar_sesion(estado, sin_sesion, ahora,
                                       todas_ok=len(leidas) == len(lectores))
    if sesion:
        cambios.append(sesion)
    informe = {"ahora": ahora.isoformat(), "leidas": leidas, "sin_sesion": sin_sesion,
               "errores": errores, "entregas": len(estado["entregas"]),
               "cambios": cambios, "emitidos": {}}
    if seco:
        informe["eventos"] = [a_evento(c).como_dict() for c in cambios]
        return informe
    if cambios:
        if repartidor is None:
            from lasecre import avisos

            repartidor = avisos.Repartidor(raiz)
        informe["emitidos"] = emitir_cambios(repartidor, cambios)
    guardar_estado(raiz, estado)
    return informe


def leer_de_fondo(raiz: Path, ahora: datetime) -> dict | None:
    """La pasada que lanza `lasecre.lector` en una instancia normal: solo lo que la persona conectó
    desde el iPhone (`lasecre_upc.conectar`). None si no ha conectado nada (o si lo lleva, como en
    la instancia del autor, el timer de `scripts/secre-vigilante-raco.py`)."""
    from lasecre_upc.atenea import NOMBRE_FICHERO as TOKEN_ATENEA
    from lasecre_upc.raco.api import NOMBRE_FICHERO as TOKEN_RACO

    fuentes = []
    try:
        if json.loads((raiz / TOKEN_RACO).read_text(encoding="utf-8")).get("client_id"):
            fuentes.append("raco")
    except (OSError, ValueError, AttributeError):
        pass
    if (raiz / TOKEN_ATENEA).is_file():
        fuentes.append("atenea")
    if not fuentes:
        return None
    informe = pasada(raiz, ahora, lectores=lectores_reales(raiz, ahora, fuentes))
    leer_examenes(raiz, ahora, informe)
    return informe


def leer_examenes(raiz: Path, ahora: datetime, informe: dict) -> None:
    """Tras una pasada que ha leído el Racó: sus exámenes, para Plazos. Si fallan, las entregas
    ya están leídas y solo queda apuntado en el informe."""
    if "raco" not in informe["leidas"]:
        return
    from lasecre_upc import examenes
    from lasecre_upc.raco.api import NOMBRE_FICHERO, AlmacenToken, ApiRaco

    try:
        informe["examenes"] = len(examenes.refrescar(raiz, ApiRaco(AlmacenToken(raiz / NOMBRE_FICHERO)), ahora))
    except Exception as exc:  # noqa: BLE001
        informe["errores"]["examenes"] = f"{type(exc).__name__}: {exc}"[:200]


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def grupo_digest(fuente: str, asignatura: str) -> str:
    """Con qué se agrupa una entrega en el digest: la asignatura en el Racó; si no, `upc`."""
    asignatura = (asignatura or "").strip()
    return f"raco:{asignatura}" if fuente == "raco" and asignatura else "upc"


# --- el cruce Racó-Atenea ------------------------------------------------------------

# Margen para dar por la misma entrega un plazo del Racó y otro de Atenea.
MARGEN_CRUCE = timedelta(hours=24)


def _normal(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", plano.lower()))


def _como_entrega(valor) -> Entrega:
    return valor if isinstance(valor, Entrega) else Entrega.desde_dict(valor)


def cruzar_raco_atenea(entrega_raco, entregas_atenea: Iterable, *,
                       ahora: datetime | None = None) -> "ResultadoVerificacion":
    """El estado de una entrega del Racó según Atenea, si hay una sola tarea de
    Atenea de la misma asignatura y título (normalizados) con plazo a ±24 h.
    Si no, `desconocido`: un cruce dudoso no vale como evidencia."""
    from lasecre.enrutador import ResultadoVerificacion

    momento = (ahora or datetime.now(timezone.utc)).isoformat()
    raco = _como_entrega(entrega_raco)
    plazo = _fecha(raco.plazo_iso)
    candidatas = []
    for valor in entregas_atenea:
        atenea = _como_entrega(valor)
        otro = _fecha(atenea.plazo_iso)
        if (plazo is not None and otro is not None and abs(otro - plazo) <= MARGEN_CRUCE
                and _normal(atenea.asignatura) == _normal(raco.asignatura)
                and _normal(atenea.titulo) == _normal(raco.titulo)):
            candidatas.append(atenea)
    if len(candidatas) != 1:
        motivo = "sin tarea de Atenea que encaje" if not candidatas else "varias tareas de Atenea encajan"
        return ResultadoVerificacion("desconocido", motivo, "atenea", momento)
    [atenea] = candidatas
    estado = {True: "hecho", False: "pendiente"}.get(atenea.entregada, "desconocido")
    return ResultadoVerificacion(estado, f"Atenea: {atenea.titulo}", atenea.clave, momento)
