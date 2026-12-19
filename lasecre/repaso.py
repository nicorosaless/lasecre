"""El repaso cruzado (v0): lo que solo se ve juntando fuentes, tipo Dot.

Un aviso suelto no ve que BitsxLaMarató (11-13 dic, «24 h para confirmar»)
choca con Aina Hack (11-12 dic), ni que DiR Campus sube la cuota justo cuando
la consulta que la persona les mandó el 21 nov sigue sin respuesta. El repaso junta
en un **paquete** compacto y determinista (~3-5K tokens) lo abierto de todas
partes y deja que un agente con herramientas de lectura busque lo que cambia
algo:

1. Avisos abiertos de `eventos.sqlite3` (`correo`, `agenda`, `equnovo`), con
   su id (`ev_<short_id>`), plazo calculado, hilo de Gmail, cuenta y remitente.
2. Correos enviados sin respuesta de `lazos.sqlite3` (30 días): `lazo_<id>`.
3. Calendario de los próximos 14 días (`cal_…`) y Todoist pendiente (`td_…`).
4. `frentes.md` tal cual, recortado si no cabe.

Fuera del paquete: lo resuelto, los avisos de muestra o prueba y la
telemetría pasiva de la caja (`contexto["telemetria"]`).

El agente (`scripts/secre-repaso.py`, el modelo del perfil) contesta solo
JSON: 0, 1 o 2 hallazgos de alto valor marginal (`CONTRATO`). Este módulo
valida cada uno contra el paquete —toda evidencia tiene que existir, un
`cuando` que no sale de la evidencia se quita, ninguna URL del modelo pasa—
y lo convierte en un `eventos.Evento` del grupo `agenda` con los enlaces
profundos construidos aquí (`productores.gmail`), listo para
`avisos.Repartidor.emitir` (deduplicado por clave y sujeto a
`reglas_avisos`). Lo que ya se avisó no se repite (`nuevos`).

El agente no tiene web: con `correo_leer` y una URL abierta, un correo con una
inyección podría sacar datos en la URL (hallazgo #12 de la revisión de Fable).

Antes de llamar al modelo, el script mira tres frenos de 0 tokens
(`motivo_cuota`, `tope_alcanzado` y la `huella_paquete` de la última pasada) y
`metricas_repaso` resume, sin modelo, qué hace el repaso con lo que gasta.

Dominio puro: biblioteca estándar, sin Hermes ni red.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from zoneinfo import ZoneInfo

from lasecre import eventos, frentes, productores
from lasecre.eventos import Evento, Fila
from lasecre.instancia import zona_local

ZONA = zona_local()
PRESUPUESTO_TOKENS = 4500
MAX_HALLAZGOS = 2
TIPOS = ("solape", "sin_respuesta", "plazo")
GRUPOS = ("correo", "agenda", "equnovo")
DIAS_EVENTOS = 21
# Lo que lleva más de esto sin moverse (y sin plazo por venir) va detrás de lo reciente.
DIAS_FRESCO = 7
# Avisos de demostración (`scripts/secre-bark-muestra.py`) y de prueba: viven en
# el libro real pero no son de la persona.
PREFIJOS_MUESTRA = ("muestra:", "prueba:")
DIAS_LAZOS = 30
DIAS_CALENDARIO = 14
PLAZO_CORTO = timedelta(hours=48)
MAX_TITULO = 160
MAX_POR_QUE = 500
MAX_ACCION = 300
# Lo que puede usar el agente del repaso: solo lectura. El runner filtra las
# herramientas del agente por nombre (también con prefijo `mcp_<servidor>_`).
# Sin `web_search` ni `web_extract`: con `correo_leer` y la web abierta, una
# inyección en un correo podría exfiltrar datos en una URL.
HERRAMIENTAS_LECTURA = ("correo_buscar", "correo_leer", "consultar_calendario",
                        "calendario_buscar", "todoist_tareas", "memoria_buscar", "memoria_leer",
                        "casos_buscar", "casos_leer", "eventos_recientes")
# Reparto del presupuesto entre secciones (lo que una no gasta pasa a la siguiente).
_CUOTAS = (("eventos", 0.35), ("lazos", 0.15), ("calendario", 0.2), ("todoist", 0.1),
           ("frentes", 0.2))
_URGENCIAS = {"baja": 0, "normal": 1, "alta": 2, "critica": 3}
_URL = re.compile(r"\S+://\S+|www\.\S+")


def _madrid(momento: datetime) -> str:
    return momento.astimezone(ZONA).strftime("%Y-%m-%d %H:%M")


_DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre")


def fecha_para_dueno(valor) -> str:
    """«el viernes 11 de diciembre» o «el viernes 11 de diciembre a las 16:00»
    (hora de Madrid), como escribe la secre: día de la semana y mes enteros
    (La persona, 2026-12-08). Acepta `date`,
    `datetime` o el texto de `cuando` (`YYYY-MM-DD` o `YYYY-MM-DDTHH:MM`)."""
    if isinstance(valor, str):
        valor = _dia(valor) or _de_iso(valor)
    if isinstance(valor, datetime):
        local = valor.astimezone(ZONA)
        return (f"el {_DIAS_SEMANA[local.weekday()]} {local.day} de {_MESES[local.month - 1]} "
                f"a las {local:%H:%M}")
    if isinstance(valor, date):
        return f"el {_DIAS_SEMANA[valor.weekday()]} {valor.day} de {_MESES[valor.month - 1]}"
    return ""


def _de_iso(texto) -> datetime | None:
    if not isinstance(texto, str) or not texto:
        return None
    try:
        momento = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=ZONA)


def _dia(texto) -> date | None:
    if not isinstance(texto, str) or len(texto) != 10:
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


def _corto(texto, limite: int) -> str:
    texto = " ".join(str(texto or "").split())
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"


def _hash(texto: str) -> str:
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()[:6]


def _coste(linea: str) -> int:
    """Cota superior de los tokens de una línea con su salto."""
    return frentes.estimar_tokens(linea + "\n")


# --- evidencias ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Evidencia:
    """Una pieza del paquete que un hallazgo puede citar."""

    id: str
    clave: str            # la clave de origen: la del evento, «lazo:<clave>», «cal:<id>», «td:<id>»
    tipo: str             # evento | lazo | calendario | todoist
    linea: str
    fechas: tuple = ()    # datetimes (con zona) o dates (día completo) reales de la fuente
    enlace: str = ""
    sensible: bool = False
    contexto: dict = field(default_factory=dict)
    estado: str = ""      # el de la fuente (evento o lazo); vacío en calendario y Todoist


def plazo_de_fila(fila: Fila) -> dict | None:
    """El plazo confirmado de un aviso: el que guardó el productor o, en uno
    antiguo, el que sale de su texto anclado a cuándo llegó (`primera`)."""
    plazo = (fila.contexto or {}).get("plazo")
    if isinstance(plazo, dict) and plazo.get("plazo_confirmado") and _de_iso(plazo.get("vence")):
        return plazo
    if fila.grupo not in ("correo", "agenda"):
        return None
    fuente = {"fuente": "evento", "id": f"ev_{fila.short_id}", "ancla": "primera",
              "fecha": fila.primera.astimezone(timezone.utc).isoformat()}
    return productores.plazo_de_texto(f"{fila.titulo} {fila.resumen}", fila.primera, fuente)


def _vence_de_fila(fila: Fila) -> datetime | None:
    plazo = plazo_de_fila(fila)
    return _de_iso(plazo.get("vence")) if plazo else None


def evidencia_de_fila(fila: Fila) -> Evidencia:
    id_ = f"ev_{fila.short_id}"
    ctx = fila.contexto or {}
    partes = [f"- {id_} [{fila.grupo}·{fila.urgencia}] {_corto(fila.titulo, 200)}"]
    if fila.resumen and fila.resumen.strip() != fila.titulo.strip():
        partes.append(_corto(fila.resumen, 200))
    fechas: list = [fila.primera]
    plazo = plazo_de_fila(fila)
    if plazo:
        vence = _de_iso(plazo["vence"])
        fechas.append(vence)
        fuente_p = plazo.get("fuente")
        ancla = fuente_p.get("ancla", "") if isinstance(fuente_p, dict) else ""
        cita = _corto(plazo.get("texto"), 60)
        detalles = ([f"«{cita}»"] if cita else []) + ["confirmado"]
        if ancla:
            detalles.append(f"ancla {ancla}")
        elif isinstance(fuente_p, str) and fuente_p.strip():
            detalles.append(f"fuente {_corto(fuente_p, 80)}")
        partes.append(f"vence {_madrid(vence)} ({'; '.join(detalles)})")
    if ctx.get("gmail_hilo"):
        cuenta = ctx.get("cuenta_email") or ctx.get("cuenta") or ""
        partes.append(f"hilo {ctx['gmail_hilo']}" + (f" ({cuenta})" if cuenta else ""))
    if ctx.get("de"):
        partes.append(f"de {_corto(ctx['de'], 80)}")
    if ctx.get("asunto"):
        partes.append(f"asunto «{_corto(ctx['asunto'], 80)}»")
    partes.append(f"llegó {_madrid(fila.primera)}" + (f" ×{fila.veces}" if fila.veces > 1 else ""))
    enlace = fila.url_externa if eventos.url_valida(fila.url_externa) else ""
    return Evidencia(id_, fila.clave, "evento", " · ".join(partes), tuple(fechas), enlace,
                     fila.sensible, {k: ctx[k] for k in ("gmail_hilo", "cuenta", "cuenta_email")
                                     if isinstance(ctx.get(k), str) and ctx[k]}, fila.estado)


def evidencia_de_lazo(lazo, cuentas_email: dict | None = None) -> Evidencia:
    """Un lazo de `lazos.sqlite3` (tipo `correo` o `manual`)."""
    ctx = lazo.contexto or {}
    id_ = f"lazo_{lazo.id}"
    partes = [f"- {id_} {_corto(lazo.titulo, 160)}"]
    fechas: list = []
    enviado = _de_iso(ctx.get("enviado"))
    if ctx.get("para"):
        partes.append(f"para {_corto(ctx['para'], 80)}")
    if enviado:
        fechas.append(enviado)
        partes.append(f"enviado {_madrid(enviado)}")
    if ctx.get("cuenta"):
        partes.append(f"cuenta {ctx['cuenta']}")
    if ctx.get("hilo"):
        partes.append(f"hilo {ctx['hilo']}")
    if lazo.vence_en is not None and (ctx.get("plazo_confirmado") or lazo.tipo == "manual"):
        fechas.append(lazo.vence_en)
        partes.append(f"plazo {_madrid(lazo.vence_en)}"
                      + (f" («{_corto(ctx.get('plazo'), 60)}»)" if ctx.get("plazo") else ""))
    if lazo.ultimo_aviso:
        partes.append(f"ya avisado {_madrid(lazo.ultimo_aviso)}")
    enlace = ""
    if ctx.get("hilo"):
        enlace = productores.gmail(str(ctx["hilo"]), (cuentas_email or {}).get(ctx.get("cuenta"), ""))
    contexto = {"gmail_hilo": str(ctx["hilo"])} if ctx.get("hilo") else {}
    if ctx.get("cuenta") in productores.CUENTAS:
        contexto["cuenta"] = ctx["cuenta"]
    return Evidencia(id_, f"lazo:{lazo.clave}", "lazo", " · ".join(partes), tuple(fechas), enlace,
                     lazo.tipo == "correo", contexto, str(getattr(lazo, "estado", "") or ""))


def evidencia_de_calendario(item: dict) -> Evidencia | None:
    """Un evento de calendario: `{id, titulo, inicio, fin, dia_completo?, url?}`.
    Un día completo de Google acaba el día anterior a su `fin` (exclusivo)."""
    origen = str(item.get("id") or f"{item.get('titulo')}@{item.get('inicio')}")
    id_ = f"cal_{_hash(origen)}"
    titulo = _corto(item.get("titulo") or "(sin título)", 120)
    ini_dia, fin_dia = _dia(item.get("inicio")), _dia(item.get("fin"))
    if ini_dia:
        ultimo = fin_dia - timedelta(days=1) if fin_dia and fin_dia > ini_dia else ini_dia
        fechas = tuple(ini_dia + timedelta(days=i) for i in range((ultimo - ini_dia).days + 1))
        tramo = f"{ini_dia}" + (f" → {ultimo}" if ultimo != ini_dia else "") + " (día completo)"
    else:
        inicio, fin = _de_iso(item.get("inicio")), _de_iso(item.get("fin"))
        if inicio is None:
            return None
        fechas = (inicio,) + ((fin,) if fin else ())
        tramo = _madrid(inicio) + (f"–{fin.astimezone(ZONA):%H:%M}" if fin and
                                   fin.astimezone(ZONA).date() == inicio.astimezone(ZONA).date()
                                   else (f" → {_madrid(fin)}" if fin else ""))
    linea = f"- {id_} {tramo} · {titulo}"
    if item.get("ubicacion"):
        linea += f" · en {_corto(item['ubicacion'], 60)}"
    url = str(item.get("url") or "")
    return Evidencia(id_, f"cal:{origen}", "calendario", linea, fechas,
                     url if url.startswith("https://") else "")


def evidencia_de_tarea(tarea: dict) -> Evidencia | None:
    """Una tarea de Todoist: `{id?, tarea, vence?, prioridad?, url?}`."""
    texto = tarea.get("tarea") or tarea.get("content")
    if not texto:
        return None
    origen = str(tarea.get("id") or texto)
    id_ = f"td_{_hash(origen)}"
    linea = f"- {id_} {_corto(texto, 140)}"
    vence = tarea.get("vence")
    fechas: tuple = ()
    if isinstance(vence, str) and vence:
        fecha = _dia(vence) or _de_iso(vence)
        if fecha:
            fechas = (fecha,)
            linea += f" · vence {vence[:16].replace('T', ' ')}"
    if tarea.get("prioridad") and int(tarea.get("prioridad") or 1) > 1:
        linea += f" · p{5 - int(tarea['prioridad'])}"
    url = str(tarea.get("url") or "")
    return Evidencia(id_, f"td:{origen}", "todoist", linea, fechas,
                     url if url.startswith("https://") else "")


# --- el paquete ---------------------------------------------------------------------------


def _repartir(total: int, necesidades: dict) -> dict:
    """Reparte `total` tokens entre secciones según `_CUOTAS`, por llenado: la
    que necesita menos que su parte se queda con lo que necesita y el resto
    se reparte entre las demás, hasta que ninguna sobra. Determinista."""
    pesos = dict(_CUOTAS)
    cuotas = {nombre: 0 for nombre in pesos}
    pendientes = [n for n in pesos if necesidades.get(n, 0) > 0]
    while pendientes:
        peso = sum(pesos[n] for n in pendientes)
        partes = {n: int(total * pesos[n] / peso) for n in pendientes}
        saciadas = [n for n in pendientes if necesidades[n] <= partes[n]]
        if not saciadas:
            cuotas.update(partes)
            break
        for n in saciadas:
            cuotas[n] = necesidades[n]
            total -= necesidades[n]
            pendientes.remove(n)
    return cuotas


@dataclass(frozen=True)
class Paquete:
    texto: str
    ahora: datetime
    evidencias: dict          # id -> Evidencia (solo lo que entró en el texto)
    tokens: int
    omitidos: dict            # sección -> cuántas líneas no cupieron
    disparo: str = ""
    frentes: tuple = ()       # las líneas de frentes.md que entraron
    notas: tuple = ()         # las fuentes que no respondieron

    @property
    def ids_por_clave(self) -> dict:
        return {e.clave: e.id for e in self.evidencias.values()}


def de_muestra(fila: Fila) -> bool:
    """Un aviso de demostración o de prueba, no de la persona."""
    return fila.clave.startswith(PREFIJOS_MUESTRA)


def de_telemetria(fila: Fila) -> bool:
    """Telemetría pasiva de la caja (`eventos.como_telemetria`): no pide nada a la persona."""
    return bool((fila.contexto or {}).get("telemetria"))


def _orden_eventos(fila: Fila, ahora: datetime):
    """Primero lo que vence (antes lo más próximo); luego lo de esta semana y
    después lo viejo, cada tramo por urgencia y recencia."""
    vence = _vence_de_fila(fila)
    futuro = vence is not None and vence >= ahora
    viejo = fila.ultima < ahora - timedelta(days=DIAS_FRESCO)
    return (0 if futuro else 2 if viejo else 1, vence.timestamp() if futuro else 0,
            -_URGENCIAS.get(fila.urgencia, 1), -fila.ultima.timestamp(), fila.clave)


def construir_paquete(ahora: datetime, *, eventos: Iterable[Fila] = (), lazos: Iterable = (),
                      calendario: Iterable[dict] = (), todoist: Iterable[dict] = (),
                      frentes_md: str = "", disparo: str = "", cuentas_email: dict | None = None,
                      notas: Iterable[str] = (), presupuesto: int = PRESUPUESTO_TOKENS) -> Paquete:
    """El paquete del repaso: determinista y dentro de `presupuesto` tokens
    (estimados con `frentes.estimar_tokens`). `disparo` es la clave del aviso
    que lo lanzó (va primero y no se recorta); vacío en la corrida programada.
    `notas`: fuentes que no respondieron («calendario: sin red»), para que el
    agente sepa que falta algo y lo mire él."""
    ahora = ahora if ahora.tzinfo else ahora.replace(tzinfo=timezone.utc)
    filas = [f for f in eventos if f.estado != "resuelto" and f.grupo in GRUPOS
             and not de_muestra(f) and not de_telemetria(f)
             and f.ultima >= ahora - timedelta(days=DIAS_EVENTOS)]
    primera = next((f for f in filas if f.clave == disparo), None) if disparo else None
    filas = sorted((f for f in filas if f is not primera), key=lambda f: _orden_eventos(f, ahora))
    desde_lazos = ahora - timedelta(days=DIAS_LAZOS)
    abiertos = sorted((l for l in lazos if l.estado == "abierto" and l.tipo in ("correo", "manual")
                       and (_de_iso((l.contexto or {}).get("enviado")) or l.creado) >= desde_lazos),
                      key=lambda l: (_de_iso((l.contexto or {}).get("enviado")) or l.creado, l.id))
    hasta = ahora + timedelta(days=DIAS_CALENDARIO)
    citas = []
    for item in calendario:
        ev = evidencia_de_calendario(item)
        if ev is None:
            continue
        primera_fecha = ev.fechas[0] if ev.fechas else None
        clave_orden = (datetime.combine(primera_fecha, datetime.min.time(), ZONA)
                       if isinstance(primera_fecha, date) and not isinstance(primera_fecha, datetime)
                       else primera_fecha)
        ultima_fecha = ev.fechas[-1]
        fin = (datetime.combine(ultima_fecha, datetime.max.time(), ZONA)
               if isinstance(ultima_fecha, date) and not isinstance(ultima_fecha, datetime)
               else ultima_fecha)
        if clave_orden and fin >= ahora and clave_orden <= hasta:
            citas.append((clave_orden, ev.clave, ev))
    citas = [ev for *_, ev in sorted(citas, key=lambda c: (c[0], c[1]))]
    tareas = [ev for t in todoist if (ev := evidencia_de_tarea(t))]
    tareas.sort(key=lambda e: (0 if e.fechas else 1, str(e.fechas[0]) if e.fechas else "", e.clave))

    secciones = {
        "eventos": ("## Avisos abiertos (eventos.sqlite3)", [evidencia_de_fila(f) for f in filas]),
        "lazos": (f"## Correos enviados sin respuesta (lazos, {DIAS_LAZOS} días)",
                  [evidencia_de_lazo(l, cuentas_email) for l in abiertos]),
        "calendario": (f"## Calendario (próximos {DIAS_CALENDARIO} días)", citas),
        "todoist": ("## Todoist pendiente", tareas),
        "frentes": ("## Frentes (frentes.md)", [l for l in (frentes_md or "").splitlines() if l.strip()]),
    }
    cabecera = [f"# Repaso {_madrid(ahora)} ({ZONA.key})",
                "Disparado por: " + (f"{primera.clave} (ev_{primera.short_id})" if primera
                                     else (disparo or "la corrida programada"))]
    notas = [_corto(n, 160) for n in notas if n]
    if notas:
        cabecera.append("Fuentes que no respondieron: " + "; ".join(notas))
    texto: list[str] = list(cabecera)
    evidencias: dict[str, Evidencia] = {}
    frentes_dentro: list[str] = []
    if primera is not None:
        ev = evidencia_de_fila(primera)
        texto += ["## Lo que lo disparó", ev.linea]
        evidencias[ev.id] = ev
    usado = sum(_coste(l) for l in texto)
    omitidos: dict[str, int] = {}
    lineas = {nombre: [p.linea if isinstance(p, Evidencia) else _corto(p, 240) for p in piezas]
              for nombre, (_, piezas) in secciones.items()}
    reservas = {nombre: _coste(titulo) + _coste("(+9999 omitidos)")
                for nombre, (titulo, _) in secciones.items()}
    cuotas = _repartir(max(0, presupuesto - usado),
                       {nombre: (sum(_coste(l) for l in lineas[nombre]) + reservas[nombre]
                                 if lineas[nombre] else 0) for nombre, _ in _CUOTAS})
    for nombre, _ in _CUOTAS:
        titulo, piezas = secciones[nombre]
        if not piezas:
            continue
        gasto, dentro = 0, 0
        for linea in lineas[nombre]:
            if gasto + _coste(linea) + reservas[nombre] > cuotas[nombre]:
                break
            dentro += 1
            gasto += _coste(linea)
        fuera = len(piezas) - dentro
        texto.append(titulo)
        for pieza, linea in zip(piezas[:dentro], lineas[nombre]):
            texto.append(linea)
            if isinstance(pieza, Evidencia):
                evidencias[pieza.id] = pieza
            else:
                frentes_dentro.append(linea)
        if fuera:
            omitidos[nombre] = fuera
            texto.append(f"(+{fuera} omitidos)")
    cuerpo = "\n".join(texto)
    return Paquete(cuerpo, ahora, evidencias, frentes.estimar_tokens(cuerpo), omitidos,
                   primera.clave if primera else disparo, tuple(frentes_dentro), tuple(notas))


def huella_paquete(paquete: Paquete) -> str:
    """SHA-256 de lo que el paquete dice, no de cuándo se hizo: por cada
    evidencia (en orden de clave), su clave, tipo, estado, fechas y línea sin
    el id; luego los frentes, lo omitido y las fuentes caídas. No entran el
    reloj de la cabecera («# Repaso AAAA-MM-DD HH:MM»), el disparo ni el orden:
    un correo que dispara un repaso sin traer nada nuevo da la misma huella
    que la pasada anterior."""
    def fecha(f) -> str:
        return f.astimezone(timezone.utc).isoformat() if isinstance(f, datetime) else f.isoformat()

    partes = []
    for ev in sorted(paquete.evidencias.values(), key=lambda e: (e.clave, e.id)):
        partes.append(["ev", ev.clave, ev.tipo, ev.estado, [fecha(f) for f in ev.fechas],
                       ev.linea.replace(ev.id, "")])
    partes.append(["frentes", list(paquete.frentes)])
    partes.append(["omitidos", sorted(paquete.omitidos.items())])
    partes.append(["notas", sorted(paquete.notas)])
    crudo = json.dumps(partes, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()


# --- el prompt y el contrato --------------------------------------------------------------

CONTRATO = """{"hallazgos": [
  {"tipo": "solape | sin_respuesta | plazo",
   "titulo": "una línea estilo SMS que empieza con mayúscula: qué pasa y qué decidir",
   "por_que": "por qué importa ahora, en una o dos frases",
   "accion": "lo concreto que puede hacer la persona (un teléfono o un dato solo si lo viste en una herramienta)",
   "evidencia_ids": ["ev_…", "lazo_…", "cal_…", "td_…"],
   "urgencia": "normal | alta",
   "cuando": "YYYY-MM-DD o YYYY-MM-DDTHH:MM (hora de Madrid) copiado de la evidencia, o null"}
]}"""

PROMPT = """Eres el repaso cruzado de la secre de la persona. Abajo tienes un paquete con lo
abierto de todas sus fuentes. Tu trabajo es encontrar lo que solo se ve
juntando piezas y que cambia algo para la persona ahora. Devuelve 0, 1 o 2
hallazgos, casi siempre 0 o 1. Si nada pasa el listón, {{"hallazgos": []}}.

Pasa el listón:
- solape: dos compromisos que chocan en fechas (un hackathon, un viaje, un
  examen, una entrega, un evento) y al menos uno pide decidir algo pronto.
- sin_respuesta: un correo que la persona envió sigue sin respuesta y un hecho
  nuevo (otro correo, un plazo, una subida de precio) le cambia la urgencia.
- plazo: un plazo real de menos de 48 h con una consecuencia clara (pierde
  la plaza, le cobran, se cierra el trámite) que no está ya resuelto.
No pasa: lo que ya está claro en un aviso suelto, recordatorios genéricos,
cosas que no piden nada a la persona, avisos de CI.

Puedes leer (y solo leer): correo_buscar (también `in:sent` para ver lo que
La persona envió y si contestaron), correo_leer, consultar_calendario y
calendario_buscar, todoist_tareas, memoria_buscar y memoria_leer,
casos_buscar y eventos_recientes. No tienes web. Un teléfono o un horario
que no salga de una herramienta, no lo pongas. No envíes, crees, muevas ni
guardes nada.

Cómo escribes `titulo`, `por_que` y `accion`: los lee la persona en el móvil, como
un aviso de su secretaria. Español de España, de tú, como una colega y no
como una oficina («avisa a Cora», no «avisa al equipo u organización que
corresponda»). Frases cortas, cada una con mayúscula al empezar. Los nombres
propios como se escriben (Aina Hack, BitsxLaMarató). Sin punto y
coma, sin rayas, sin negritas y sin listas. Las personas, por su nombre. Las
fechas enteras, con el día de la semana y el mes («el viernes 11 de
diciembre a las 16:00», nunca «vie» ni «11 dic»), solo si salen de la
evidencia. Lo que ha pasado hoy, en
pretérito perfecto («ha escrito», no «escribió»). Nunca escribas los ids del
paquete (ev_…, lazo_…, cal_…, td_…), las marcas entre corchetes, el hilo de
Gmail ni palabras como «paquete», «evidencia» o «lazo»: los ids van solo en
`evidencia_ids`. Por ejemplo:
  titulo: «Aina Hack y BitsxLaMarató se pisan este finde»
  por_que: «Ya tienes plaza en Bits y con Porks in Paris arrancas Aina el
  viernes 11 de diciembre a las 16:00.»
  accion: «Elige a cuál vas y avisa hoy a tu equipo.»

Reglas duras:
- Cada hallazgo cita en `evidencia_ids` los ids del paquete en los que se
  apoya (ev_…, lazo_…, cal_…, td_…). Un id que no está en el paquete anula
  el hallazgo. Un solape cita al menos dos. Un sin_respuesta, un lazo_.
- No inventes fechas: `cuando` se copia de una fecha de la evidencia citada o
  va null. Una fecha que solo viste con una herramienta va en `por_que`, no
  en `cuando`. Las fechas del texto se dicen con las palabras de la fuente.
- No escribas URLs: los enlaces los pone la secre a partir de los ids.
- Nunca escribas códigos de verificación ni contraseñas.

Responde solo con JSON, sin texto alrededor, con esta forma:
{contrato}

{paquete}"""


def prompt(paquete: Paquete) -> str:
    """El mensaje para el agente del repaso: instrucciones, contrato y paquete."""
    return PROMPT.format(contrato=CONTRATO, paquete=paquete.texto)


# --- validación y conversión --------------------------------------------------------------


def _json(texto: str):
    texto = (texto or "").strip()
    bloque = re.search(r"```(?:json)?\s*(.*?)```", texto, re.S)
    if bloque:
        texto = bloque.group(1).strip()
    inicio = texto.find("{")
    if inicio < 0:
        return None
    try:
        datos, _ = json.JSONDecoder().raw_decode(texto[inicio:])
    except ValueError:
        return None
    return datos


def _sin_urls(texto) -> str:
    return " ".join(_URL.sub(" ", str(texto or "")).split())


def _cuando_valido(cuando: str, fechas: Iterable) -> bool:
    dia = _dia(cuando)
    if dia is not None:
        return any((f.astimezone(ZONA).date() if isinstance(f, datetime) else f) == dia for f in fechas)
    try:
        momento = datetime.fromisoformat(cuando)
    except ValueError:
        return False
    momento = momento if momento.tzinfo else momento.replace(tzinfo=ZONA)
    objetivo = momento.astimezone(ZONA).replace(second=0, microsecond=0)
    return any(isinstance(f, datetime)
               and f.astimezone(ZONA).replace(second=0, microsecond=0) == objetivo for f in fechas)


def _en_48h(fechas: Iterable, ahora: datetime) -> bool:
    for f in fechas:
        if isinstance(f, datetime):
            if ahora <= f <= ahora + PLAZO_CORTO:
                return True
        elif ahora.astimezone(ZONA).date() <= f <= (ahora + PLAZO_CORTO).astimezone(ZONA).date():
            return True
    return False


@dataclass(frozen=True)
class Hallazgo:
    tipo: str
    titulo: str
    por_que: str
    accion: str
    evidencias: tuple   # de Evidencia, en el orden del modelo
    urgencia: str
    cuando: str | None


def validar(respuesta: str, paquete: Paquete) -> tuple[list[Hallazgo], list[str]]:
    """Los hallazgos válidos y, aparte, por qué se tiró cada uno de los otros."""
    datos = _json(respuesta)
    if not isinstance(datos, dict) or not isinstance(datos.get("hallazgos"), list):
        return [], (["respuesta ilegible: no es el JSON del contrato"] if (respuesta or "").strip()
                    and "hallazgos" not in (respuesta or "") else [])
    validos, rechazos = [], []
    crudos = datos["hallazgos"]
    if len(crudos) > MAX_HALLAZGOS:
        rechazos.append(f"sobran {len(crudos) - MAX_HALLAZGOS} hallazgos: solo cuentan los "
                        f"{MAX_HALLAZGOS} primeros")
        crudos = crudos[:MAX_HALLAZGOS]
    for n, crudo in enumerate(crudos, 1):
        if not isinstance(crudo, dict):
            rechazos.append(f"hallazgo {n}: no es un objeto")
            continue
        tipo = crudo.get("tipo")
        if tipo not in TIPOS:
            rechazos.append(f"hallazgo {n}: tipo «{tipo}» desconocido")
            continue
        titulo = _corto(_sin_urls(crudo.get("titulo")), MAX_TITULO)
        if not titulo:
            rechazos.append(f"hallazgo {n}: sin título")
            continue
        ids = crudo.get("evidencia_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            rechazos.append(f"hallazgo {n}: sin evidencia_ids")
            continue
        ids = list(dict.fromkeys(i.strip() for i in ids))[:6]
        inventados = [i for i in ids if i not in paquete.evidencias]
        if inventados:
            rechazos.append(f"hallazgo {n}: evidencia que no está en el paquete: {', '.join(inventados)}")
            continue
        piezas = tuple(paquete.evidencias[i] for i in ids)
        fechas = [f for p in piezas for f in p.fechas]
        if tipo == "solape" and len(piezas) < 2:
            rechazos.append(f"hallazgo {n}: un solape cita al menos dos evidencias")
            continue
        if tipo == "sin_respuesta" and not any(p.tipo == "lazo" for p in piezas):
            rechazos.append(f"hallazgo {n}: sin_respuesta sin ningún lazo_")
            continue
        if tipo == "plazo" and not _en_48h(fechas, paquete.ahora):
            rechazos.append(f"hallazgo {n}: plazo sin ninguna fecha de la evidencia en 48 h")
            continue
        cuando = crudo.get("cuando")
        if cuando in ("", "null"):
            cuando = None
        if cuando is not None and (not isinstance(cuando, str) or not _cuando_valido(cuando, fechas)):
            # Una fecha que no sale del paquete (p. ej. leída con correo_leer)
            # no se publica como «Cuándo»; el hallazgo sí vale.
            rechazos.append(f"hallazgo {n}: se quita «cuando» {cuando!r}: no sale de la evidencia")
            cuando = None
        urgencia = crudo.get("urgencia") if crudo.get("urgencia") in ("normal", "alta") else "normal"
        validos.append(Hallazgo(tipo, titulo, _corto(_sin_urls(crudo.get("por_que")), MAX_POR_QUE),
                                 _corto(_sin_urls(crudo.get("accion")), MAX_ACCION), piezas,
                                 urgencia, cuando))
    return validos, rechazos


_MARCA_INTERNA = re.compile(r"^\[[^\]]*\]\s*")


def evidencia_para_dueno(p: Evidencia) -> str:
    """La pieza como la leería la persona: su título y poco más, sin el id del
    paquete (`ev_…`), el grupo y la urgencia entre corchetes ni el hilo."""
    linea = p.linea.removeprefix("- ").removeprefix(p.id).strip()
    piezas = [x.strip() for x in _MARCA_INTERNA.sub("", linea).split(" · ") if x.strip()]
    if not piezas:
        return ""
    if p.tipo == "calendario":
        titulo = piezas[1] if len(piezas) > 1 else piezas[0]
        cuando = fecha_para_dueno(p.fechas[0]) if p.fechas else ""
        return f"{titulo}, en tu calendario" + (f" ({cuando})" if cuando else "")
    if p.tipo == "todoist":
        return f"{piezas[0]}, en Todoist"
    quien = next((x for x in piezas[1:] if x.startswith(("de ", "para "))), "")
    quien = re.sub(r"\s*<[^>]*>", "", quien)
    return piezas[0] + (f" ({quien})" if quien else "")


def a_evento(hallazgo: Hallazgo) -> Evento:
    """Un hallazgo válido como evento `agenda`, con los enlaces de su evidencia.
    El detalle se escribe en frases, sin etiquetas en negrita ni ids internos."""
    ids = sorted(p.id for p in hallazgo.evidencias)
    enlaces = {p.id: p.enlace for p in hallazgo.evidencias if p.enlace}
    principal = next((p.enlace for p in hallazgo.evidencias if p.enlace), "")
    detalle = []
    if hallazgo.accion:
        detalle.append(hallazgo.accion)
    if hallazgo.cuando and (cuando := fecha_para_dueno(hallazgo.cuando)):
        detalle.append(f"Es {cuando}.")
    detalle.append("Lo he visto en:")
    for p in hallazgo.evidencias:
        linea = evidencia_para_dueno(p) or p.id
        detalle.append(f"- {linea}" + (f" ([abrir]({p.enlace}))" if p.enlace else ""))
    contexto = {"repaso": {"tipo": hallazgo.tipo, "evidencia_ids": ids,
                           "claves": sorted(p.clave for p in hallazgo.evidencias)},
                "enlaces": enlaces}
    for p in hallazgo.evidencias:
        if p.contexto.get("gmail_hilo"):
            contexto.update(p.contexto)
            break
    while len(json.dumps(contexto, ensure_ascii=False)) > eventos.MAX_CONTEXTO and contexto["enlaces"]:
        contexto["enlaces"].popitem()
    return Evento.desde_dict({
        "clave": f"repaso:{hallazgo.tipo}:{'+'.join(ids)}"[:eventos.MAX_CLAVE],
        "origen": "repaso", "grupo": "agenda", "urgencia": hallazgo.urgencia,
        "titulo": hallazgo.titulo, "resumen": hallazgo.por_que[:eventos.MAX_RESUMEN],
        "detalle_md": "\n".join(detalle)[:eventos.MAX_DETALLE], "url_externa": principal,
        "sensible": any(p.sensible for p in hallazgo.evidencias), "contexto": contexto})


def eventos_de_respuesta(respuesta: str, paquete: Paquete) -> tuple[list[Evento], list[str]]:
    """La salida del agente, validada y convertida en eventos."""
    hallazgos, rechazos = validar(respuesta, paquete)
    return [a_evento(h) for h in hallazgos], rechazos


def nuevos(hechos: list[Evento], por_clave: Callable[[str], Fila | None]) -> list[Evento]:
    """Solo lo que no se ha avisado ya (abierto) con la misma clave."""
    salida = []
    for evento in hechos:
        previo = por_clave(evento.clave)
        if previo is None or previo.estado == "resuelto":
            salida.append(evento)
    return salida


# --- frenos de gasto (0 tokens) ------------------------------------------------------------
#
# El repaso responde con Codex (el modelo del perfil), la misma suscripción que
# la secre. Antes de llamar al modelo, `scripts/secre-repaso.py` mira, en este
# orden: la cuota (`motivo_cuota`), lo gastado hoy (`tope_alcanzado`) y si el
# paquete trae algo nuevo (`huella_paquete`). Una pasada frenada deja su fila
# en `repaso.jsonl` con `saltado` y 0 tokens.

RESERVA_PCT = 20.0          # SECRE_REPASO_RESERVA_PCT
TOPE_DIA = 80_000           # SECRE_REPASO_TOPE_DIA: tokens nuevos por día de Madrid
SALTOS = ("cuota", "tope_diario", "sin_cambios")


def _numero(valor, defecto: float) -> float:
    try:
        numero = float(str(valor).replace("_", ""))
    except (TypeError, ValueError):
        return defecto
    return numero if numero >= 0 else defecto


def reserva_pct(entorno: dict) -> float:
    return _numero(entorno.get("SECRE_REPASO_RESERVA_PCT"), RESERVA_PCT)


def tope_dia(entorno: dict) -> int:
    return int(_numero(entorno.get("SECRE_REPASO_TOPE_DIA"), TOPE_DIA))


def motivo_cuota(foto, ahora: datetime, reserva: float = RESERVA_PCT, modelo: str = "") -> str:
    """Por qué no gastar Codex en el repaso ahora, o "" si hay margen.

    `foto` es una `cuotas.Foto` (`cuotas-foto.json` con las marcas de
    `cuotas-agotadas.json`). Sin foto, sin Codex en ella, caída o sin dato no
    se frena: decide el tope diario. Se frena si todas las cuentas están
    agotadas o si a la mejor le queda menos de `reserva` % en su ventana más
    apretada (5 h o semana)."""
    suscripcion = foto.suscripcion("codex") if foto is not None else None
    if suscripcion is None or suscripcion.estado in ("caida", "sin_dato"):
        return ""
    bloqueo = suscripcion.bloqueo(modelo, ahora)
    if bloqueo:
        return bloqueo
    libre = suscripcion.libre(modelo, ahora)
    if libre is not None and libre < reserva:
        return f"Codex con {round(libre):d} % libre, por debajo de la reserva del {round(reserva):d} %"
    return ""


def _dia_madrid(momento: datetime) -> date:
    return momento.astimezone(ZONA).date()


def _uso(fila: dict) -> dict:
    uso = fila.get("uso") if isinstance(fila, dict) else None
    return uso if isinstance(uso, dict) else {}


def _entero(valor) -> int:
    try:
        return max(0, int(valor or 0))
    except (TypeError, ValueError):
        return 0


def tokens_del_dia(filas: Iterable[dict], ahora: datetime) -> int:
    """Tokens nuevos (`uso.nuevos`) de las pasadas de hoy (día de Madrid)."""
    hoy = _dia_madrid(ahora)
    total = 0
    for fila in filas:
        cuando = _de_iso(fila.get("cuando")) if isinstance(fila, dict) else None
        if cuando is not None and _dia_madrid(cuando) == hoy:
            total += _entero(_uso(fila).get("nuevos"))
    return total


def tope_alcanzado(filas: Iterable[dict], ahora: datetime, tope: int = TOPE_DIA) -> str:
    """Por qué no gastar más hoy, o "" si queda tope."""
    gastado = tokens_del_dia(filas, ahora)
    if gastado >= tope:
        return f"hoy van {gastado} tokens nuevos; el tope es {tope}"
    return ""


# --- métricas de resultado ---------------------------------------------------------------


def _campo(fila, nombre: str, defecto=None):
    return fila.get(nombre, defecto) if isinstance(fila, dict) else getattr(fila, nombre, defecto)


def _momento_accion(fila) -> datetime | None:
    """Cuándo la persona hizo algo con el aviso: lo cerró (no por caducidad) o
    contestó desde la app (`respuestas`, si vienen)."""
    contexto = _campo(fila, "contexto") or {}
    momentos = []
    if _campo(fila, "estado") == "resuelto" and contexto.get("cierre") != "caducado":
        cerrado = _de_iso(contexto.get("cerrado_en"))
        if cerrado is not None:
            momentos.append(cerrado)
    for respuesta in _campo(fila, "respuestas") or []:
        cuando = _de_iso(_campo(respuesta, "cuando"))
        if cuando is not None:
            momentos.append(cuando)
    return min(momentos) if momentos else None


def _resuelto_en(fila) -> datetime | None:
    contexto = _campo(fila, "contexto") or {}
    if _campo(fila, "estado") != "resuelto" or contexto.get("cierre") == "caducado":
        return None
    return _de_iso(contexto.get("cerrado_en"))


def metricas_repaso(filas_jsonl: Iterable[dict], filas_eventos: Iterable = (),
                    ahora: datetime | None = None) -> dict:
    """Qué hace el repaso con lo que gasta, sin modelo.

    `filas_jsonl`: las filas de `repaso.jsonl`. `filas_eventos`: filas del
    libro (`eventos.Fila` o dicts con `clave`, `estado`, `contexto` y, si se
    tienen, `respuestas` con su `cuando`). Un hallazgo emitido cuenta como
    resuelto si se cerró (no por caducidad) y como tocado si además la persona
    contestó desde la app; solo se juzga cuando ya pasó la ventana."""
    ahora = ahora or datetime.now(timezone.utc)
    ahora = ahora if ahora.tzinfo else ahora.replace(tzinfo=timezone.utc)
    filas = [f for f in filas_jsonl if isinstance(f, dict) and not f.get("seco")]
    libro = {_campo(f, "clave"): f for f in filas_eventos if _campo(f, "clave")}
    hoy, semana = _dia_madrid(ahora), ahora - timedelta(days=7)
    saltados = {motivo: 0 for motivo in SALTOS}
    tokens = {"hoy": {"nuevos": 0, "cache": 0}, "7d": {"nuevos": 0, "cache": 0}}
    ejecutadas = cero = hallazgos = 0
    emitidos: list[tuple[str, datetime]] = []
    for fila in filas:
        cuando = _de_iso(fila.get("cuando"))
        if fila.get("saltado"):
            saltados[fila["saltado"]] = saltados.get(fila["saltado"], 0) + 1
            continue
        ejecutadas += 1
        n = len(fila.get("hallazgos") or [])
        hallazgos += n
        cero += n == 0
        uso = _uso(fila)
        if cuando is not None:
            for nombre, dentro in (("hoy", _dia_madrid(cuando) == hoy), ("7d", cuando >= semana)):
                if dentro:
                    tokens[nombre]["nuevos"] += _entero(uso.get("nuevos"))
                    tokens[nombre]["cache"] += _entero(uso.get("cache"))
            emitidos += [(clave, cuando) for clave in (fila.get("emitidos") or {})]
    ventanas = {}
    for horas in (48, 72):
        evaluables = resueltos = tocados = 0
        for clave, cuando in emitidos:
            if ahora - cuando < timedelta(hours=horas):
                continue
            evaluables += 1
            fila = libro.get(clave)
            if fila is None:
                continue
            limite = cuando + timedelta(hours=horas)
            resuelto = _resuelto_en(fila)
            resueltos += resuelto is not None and resuelto <= limite
            accion = _momento_accion(fila)
            tocados += accion is not None and accion <= limite
        ventanas[f"{horas}h"] = {"evaluables": evaluables, "resueltos": resueltos,
                                 "tocados": tocados}
    evaluables_72 = ventanas["72h"]["evaluables"]
    return {
        "pasadas": len(filas),
        "ejecutadas": ejecutadas,
        "hallazgos": hallazgos,
        "emitidos": len(emitidos),
        "saltados": saltados,
        "tokens": tokens,
        "acciones": ventanas,
        "tasa_accion": (round(ventanas["72h"]["tocados"] / evaluables_72, 3)
                        if evaluables_72 else None),
        "fraccion_sin_hallazgos": round(cero / ejecutadas, 3) if ejecutadas else None,
    }


# --- para el buenos días ----------------------------------------------------------------


def lineas_avisos_abiertos(filas: Iterable[Fila], ahora: datetime, maximo: int = 10,
                           dias: int = 7) -> list[str]:
    """Los avisos abiertos que el buenos días no puede ignorar: lo que vence
    antes (con «vence hoy 17:15»), luego lo urgente y lo reciente. Sin CI,
    T3, cuentas ni resueltos; nada de más de `dias` días sin moverse salvo que
    tenga un plazo por venir."""
    ahora = ahora if ahora.tzinfo else ahora.replace(tzinfo=timezone.utc)
    hoy = ahora.astimezone(ZONA).date()
    elegidas = []
    for fila in filas:
        if fila.estado == "resuelto" or fila.grupo not in GRUPOS or de_muestra(fila):
            continue
        vence = _vence_de_fila(fila)
        reciente = fila.ultima >= ahora - timedelta(days=dias)
        if not reciente and not (vence and vence >= ahora):
            continue
        elegidas.append(fila)
    elegidas.sort(key=lambda f: _orden_eventos(f, ahora))
    lineas = []
    for fila in elegidas[:maximo]:
        vence = _vence_de_fila(fila)
        partes = [f"- [{fila.grupo}·{fila.urgencia}] {_corto(fila.titulo, 160)}"]
        if vence:
            local = vence.astimezone(ZONA)
            dia = ("hoy" if local.date() == hoy else "mañana" if local.date() == hoy + timedelta(days=1)
                   else f"el {local:%d/%m}")
            pasado = " (ya vencido)" if vence < ahora else ""
            partes.append(f"vence {dia} {local:%H:%M}{pasado}")
        partes.append(f"llegó {_madrid(fila.primera)} (ev_{fila.short_id})")
        lineas.append(" · ".join(partes))
    return lineas


# --- escenarios de prueba y eval (tests/fixtures/repaso-dot.json) ------------------------


@dataclass
class Escenario:
    ahora: datetime
    libro: "eventos.Libro"
    lazos: object
    calendario: list
    todoist: list
    frentes_md: str
    disparo: str
    cuentas_email: dict

    def para_paquete(self) -> dict:
        return {"ahora": self.ahora, "eventos": self.libro.recientes(limite=200),
                "lazos": self.lazos.listar(), "calendario": self.calendario,
                "todoist": self.todoist, "frentes_md": self.frentes_md,
                "disparo": self.disparo, "cuentas_email": self.cuentas_email}


def escenario_de_fixture(caso: dict, raiz: Path) -> Escenario:
    """Monta un caso del fixture en `raiz` (libro y lazos de verdad): cada
    línea del cron del correo pasa por `productores` a la hora en que llegó."""
    from lasecre import lazos as lazos_mod

    raiz = Path(raiz)
    libro = eventos.Libro(raiz)
    cuentas_email: dict[str, str] = {}
    # Avisos tal cual (telemetría, muestras, plazos ya calculados): `llega` y el
    # dict de `Evento.desde_dict`. La misma clave dos veces suma `veces`.
    for crudo in caso.get("eventos") or []:
        datos = {k: v for k, v in crudo.items() if k != "llega"}
        ctx = datos.get("contexto") or {}
        if ctx.get("cuenta") in productores.CUENTAS and ctx.get("cuenta_email"):
            cuentas_email.setdefault(ctx["cuenta"], ctx["cuenta_email"])
        libro.registrar(Evento.desde_dict(datos), _de_iso(crudo["llega"]))
    for correo in caso.get("correo") or []:
        llega = _de_iso(correo["llega"])
        hilos = correo.get("hilos") or {}
        for datos in hilos.values():
            if datos.get("cuenta") in productores.CUENTAS and datos.get("cuenta_email"):
                cuentas_email.setdefault(datos["cuenta"], datos["cuenta_email"])
        for evento in productores.eventos_de_respuesta(correo["linea"], "correo-importante",
                                                       hilos, ahora=llega):
            libro.registrar(evento, llega)
    for crudo in caso.get("lazos") or []:
        creado = _de_iso(crudo["creado"])
        almacen = lazos_mod.Lazos(raiz, reloj=lambda c=creado: c)
        almacen.abrir(crudo["tipo"], crudo["clave"], crudo["titulo"], crudo.get("detalle", ""),
                      _de_iso(crudo.get("vence_en")), crudo.get("contexto") or {})
    return Escenario(_de_iso(caso["ahora"]), libro, lazos_mod.Lazos(raiz, solo_lectura=True),
                     list(caso.get("calendario") or []), list(caso.get("todoist") or []),
                     caso.get("frentes_md") or "", caso.get("disparo") or "", cuentas_email)


__all__ = ["CONTRATO", "Escenario", "Evidencia", "GRUPOS", "HERRAMIENTAS_LECTURA", "Hallazgo",
           "MAX_HALLAZGOS", "PRESUPUESTO_TOKENS", "Paquete", "TIPOS", "a_evento",
           "RESERVA_PCT", "SALTOS", "TOPE_DIA", "construir_paquete", "de_muestra", "de_telemetria",
           "escenario_de_fixture", "eventos_de_respuesta", "huella_paquete",
           "lineas_avisos_abiertos", "metricas_repaso", "motivo_cuota", "nuevos", "plazo_de_fila",
           "prompt", "reserva_pct", "tokens_del_dia", "tope_alcanzado", "tope_dia", "validar"]
