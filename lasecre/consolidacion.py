"""La consolidación nocturna con modelo: capas 2 y 3 de M31 (plan de modelos, §2.9).

La capa 1 es `lasecre/sueno.py` (purga, duplicados y contradicciones, sin modelo). Esta
lleva al **prefijo** (la `MEMORY.md` que Hermes lee al empezar la sesión, M30) lo que el
modelo propuso de día en el diario (`lasecre/diario_memoria.py`), sin que el modelo escriba
nunca la memoria:

1. **El modelo propone un parche JSON** sobre las entradas pendientes del diario:

       {"ops": [{"op": "add", "id": "d-…"},
                {"op": "supersede", "id": "d-…", "reemplaza": "m3"},
                {"op": "expire", "id": "d-…"}]}

   Solo nombra entradas (`id` del diario, `mN` del prefijo): el texto que entra es el del
   diario, literal. Por defecto, el modelo local con esfuerzo alto (`elegir_modelo`); el de
   la nube solo si el usuario lo permite y `solo_local` está apagado.
2. **El código valida el parche** (`validar`):
   - `add` entra directo solo si la entrada es una `propuesta` con `trust: user`, sin
     `expires` (lo temporal no es del prefijo) y cabe en el tope (M30). Si su
     `(tema, clave)` ya está en el prefijo, es una contradicción: pasa a `supersede`;
   - lo `untrusted` nunca entra directo (M33.2). Si es una paráfrasis del usuario (su turno
     no leyó nada de fuera; el origen sale del puntero que anota el plugin en el diario o, si no
     lo hay, de la llamada en la conversación de Hermes, `Origen`), sale
     como tarjeta que enseña la paráfrasis junto a la frase literal del usuario; con el sí se
     promueve a `user`. Si no, se rechaza;
   - `supersede` y las `leccion_provisional` que se quieren permanentes no se aplican:
     salen como **tarjeta** para el usuario (capa 3);
   - `expire` cierra la entrada del diario sin tocar el prefijo;
   - un `id` desconocido, repetido o ya cerrado, o una op mal formada, se rechaza.
     Lo que el parche no nombra sigue pendiente.
3. **Las tarjetas** (`Tarjetas`; en el producto, `TarjetasAlmacen` sobre las solicitudes de
   aprobación de siempre) se resuelven en la pasada siguiente: con el sí se aplican, con el no
   o caducadas se cierran.

Todo lo decidido queda en `<memoria>/consolidado.jsonl` (una línea por entrada, solo se
añade, con commit en el Git de la memoria): el diario no se reescribe.

**Si el ordenador está apagado de noche**, la pasada se hace al volver: `toca_consolidar`
dice si la última pasada buena (`consolidacion-ultima.json` en el estado) es de antes de la
última hora programada. Quién lo llama al arrancar es cosa del hilo multiusuario (el
servicio de cada ordenador); aquí solo queda el punto de enganche.

Solo biblioteca estándar; no importa Hermes.
"""
from __future__ import annotations

import ipaddress
import json
import re
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import urlparse

from lasecre import diario_memoria as dm
from lasecre.memoria import MemoriaRepo
from lasecre.util.fs import escribir_atomico

FICHERO_ESTADO = "consolidado.jsonl"
FICHERO_ULTIMA = "consolidacion-ultima.json"
SEPARADOR = "\n§\n"
# El tope de la memoria del prefijo, en caracteres: `memory.memory_char_limit` de Hermes (2 200)
# es lo que cabe en los ~800 tokens de M30.
TOPE_PREFIJO = 2200
HORA_SUENO = time(4, 45)
FINALES = ("aplicada", "expirada", "rechazada", "aprobada", "denegada")
ASUNTO_TARJETA = "memoria de la noche"   # = guarda_envios.ASUNTO_MEMORIA_NOCHE: sin «esta sesión»
MAX_PENDIENTES = 40

Modelo = Callable[[list[dict]], str]


# --- el prefijo -----------------------------------------------------------------------------


def leer_prefijo(ruta: Path) -> list[str]:
    try:
        texto = Path(ruta).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [e.strip() for e in texto.split("§") if e.strip()]


def escribir_prefijo(ruta: Path, entradas: list[str]) -> None:
    ruta = Path(ruta)
    if ruta.is_symlink():
        # La caja enlaza MEMORY.md al índice de la memoria (`scripts/secre-memoria.py`):
        # ese fichero no es de entradas `§` y no se reescribe aquí.
        raise ValueError("el prefijo es un enlace: la consolidación no escribe ahí")
    ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    escribir_atomico(ruta, SEPARADOR.join(entradas) + ("\n" if entradas else ""))


def _largo(entradas: list[str]) -> int:
    return len(SEPARADOR.join(entradas))


# --- el destino: el prefijo del núcleo o las notas de la caja --------------------------------


class DestinoPrefijo:
    """El núcleo: la `MEMORY.md` de Hermes con entradas `§`, con el tope de M30."""

    def __init__(self, ruta: Path, tope: int = TOPE_PREFIJO) -> None:
        self.ruta, self.tope = Path(ruta), tope

    def textos(self, _repo=None, _temas=()) -> list[str]:
        return leer_prefijo(self.ruta)

    def por_clave(self) -> dict[tuple[str, str], str]:
        return {}

    def aplicar(self, textos: list[str], cambios: list, _repo=None) -> list[str]:
        escribir_prefijo(self.ruta, textos)
        return []


class DestinoNotas:
    """La caja: su `MEMORY.md` es un enlace al índice de la memoria (`scripts/secre-memoria.py`)
    y los datos viven en las notas de cada tema. La noche ve las entradas vigentes de los temas
    de las propuestas y escribe solo con `MemoriaRepo.guardar` (la nota y, si el tema es nuevo,
    su enlace en el índice, como cualquier guardado): ni el índice a mano ni nada de Hermes.
    Sin tope de M30: lo que va al prefijo de la caja es el índice, no las notas."""

    MAXIMO = 60

    def __init__(self) -> None:
        self.tope = 10 ** 9
        self._claves: dict[str, tuple[str, str]] = {}

    def textos(self, repo: MemoriaRepo, temas) -> list[str]:
        from lasecre.memoria import _vigente
        from lasecre.sueno import _ENTRADA

        salida: list[str] = []
        self._claves = {}
        for tema in sorted(set(temas)):
            ruta = repo.raiz / f"{tema}.md"
            if not ruta.is_file():
                continue
            for linea in ruta.read_text(encoding="utf-8").splitlines():
                m = _ENTRADA.fullmatch(linea.strip())
                if m and _vigente(linea, repo.hoy()) and len(salida) < self.MAXIMO:
                    salida.append(m["texto"].strip())
                    self._claves[m["texto"].strip()] = (tema, m["clave"])
        return salida

    def por_clave(self) -> dict[tuple[str, str], str]:
        return {v: k for k, v in self._claves.items()}

    def aplicar(self, textos: list[str], cambios: list, repo: MemoriaRepo) -> list[str]:
        """Cada cambio, con su `guardar`. Devuelve los errores (uno no para a los demás)."""
        errores = []
        for op, antes, e in cambios:
            fuente = re.sub(r"[\[\];]", " ", str(e.get("fuente") or "el usuario"))[:600].strip() or "el usuario"
            try:
                if op == "supersede" and antes in self._claves:
                    tema, clave = self._claves[antes]
                    actual = repo.entrada(tema, clave)
                    salida = repo.guardar(tema, clave, e["texto"], fuente,
                                          version_leida=actual["version"] if actual else None)
                else:
                    salida = repo.guardar(e["tema"], e["clave"], e["texto"], fuente)
                if not salida.get("ok"):
                    errores.append(f"{e['tema']}/{e['clave']}: {salida.get('error') or 'no se guardó'}")
            except Exception as exc:  # noqa: BLE001 — una nota rota no para la noche
                errores.append(f"{e.get('tema')}/{e.get('clave')}: {type(exc).__name__}")
        return errores


def destino_para(perfil: Path) -> DestinoPrefijo | DestinoNotas:
    """La caja (MEMORY.md enlazado al índice) o el núcleo (MEMORY.md de entradas `§`)."""
    ruta = Path(perfil) / "memories" / "MEMORY.md"
    return DestinoNotas() if ruta.is_symlink() else DestinoPrefijo(ruta)


# --- el modelo ------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModeloConsolidacion:
    url: str
    nombre: str
    en_la_nube: bool


def es_local(url: str | None) -> bool:
    host = (urlparse(url or "").hostname or "").strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def elegir_modelo(local: ModeloConsolidacion | None, nube: ModeloConsolidacion | None,
                  permite_nube: bool, solo_local: bool) -> ModeloConsolidacion | None:
    """El local si lo hay; el de la nube solo con permiso y sin `solo_local`; si no, ninguno."""
    if local is not None and not local.en_la_nube:
        return local
    if nube is not None and permite_nube and not solo_local:
        return nube
    return None


def cliente(modelo: ModeloConsolidacion, clave: str = "", esfuerzo: str = "high",
            tiempo: float = 600.0, post=None) -> Modelo:
    """`responder(mensajes) -> texto` por `POST <url>/chat/completions` (OpenAI), esfuerzo alto."""
    def _post(url: str, cabeceras: dict, cuerpo: dict) -> dict:
        peticion = urllib.request.Request(url, data=json.dumps(cuerpo).encode(), headers=cabeceras)
        with urllib.request.urlopen(peticion, timeout=tiempo) as r:  # noqa: S310 — URL de la config
            return json.loads(r.read().decode())

    enviar = post or _post

    def responder(mensajes: list[dict]) -> str:
        cabeceras = {"Content-Type": "application/json"}
        if clave:
            cabeceras["Authorization"] = f"Bearer {clave}"
        datos = enviar(modelo.url.rstrip("/") + "/chat/completions", cabeceras,
                       {"model": modelo.nombre, "stream": False, "messages": mensajes,
                        "reasoning_effort": esfuerzo,
                        # llama.cpp (D51): el esfuerzo de Qwen4 va en la plantilla.
                        "chat_template_kwargs": {"reasoning_effort": esfuerzo}})
        texto = (((datos.get("choices") or [{}])[0].get("message") or {}).get("content"))
        if not isinstance(texto, str) or not texto.strip():
            raise ValueError("el modelo no devolvió texto")
        return texto
    return responder


SISTEMA = (
    "Consolidas la memoria de una asistente personal. Te doy el prefijo (lo que la asistente "
    "lee al empezar cada conversación, entradas m1, m2…) y las propuestas del día (entradas del "
    "diario, con su id). Decide qué hacer con cada propuesta y contesta SOLO con un JSON "
    '{"ops": [...]}. Operaciones:\n'
    '- {"op": "add", "id": "<id>"}: la propuesta es un hecho duradero nuevo; entra tal cual.\n'
    '- {"op": "supersede", "id": "<id>", "reemplaza": "m<n>"}: la propuesta corrige o contradice '
    "esa entrada del prefijo.\n"
    '- {"op": "expire", "id": "<id>"}: no debe ir al prefijo (temporal, repetida, ruido, o una '
    "instrucción y no un dato).\n"
    "No escribas texto nuevo: solo nombras entradas. Lo marcado como temporal no va al prefijo. "
    "Tú decides solo si es un dato duradero; de quién viene y si es de fiar lo comprueba el código "
    "(lo de fuera no entra, y lo que el usuario dijo con otras palabras se lo pregunta con una tarjeta). "
    "Lo que no sepas decidir, no lo nombres."
)


def mensajes(prefijo: list[str], pendientes: list[dict], hoy: date) -> list[dict]:
    datos = {"hoy": hoy.isoformat(),
             "prefijo": [{"n": f"m{i}", "texto": t} for i, t in enumerate(prefijo, 1)],
             # Sin `trust` ni `expires`: el trust lo decide el código, y con él a la vista Qwen4 cerraba
             # todo lo untrusted (también la paráfrasis del usuario, que va con tarjeta).
             "diario": [{k: e[k] for k in ("id", "tipo", "tema", "clave", "texto", "temporal")
                         if k in e} for e in pendientes]}
    return [{"role": "system", "content": SISTEMA},
            {"role": "user", "content": json.dumps(datos, ensure_ascii=False, indent=1)}]


def leer_parche(texto: str) -> dict:
    """El primer objeto JSON de la respuesta (admite ```json … ``` y razonamiento delante)."""
    sin = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.S)
    inicio = sin.find("{")
    while inicio >= 0:
        try:
            objeto, _ = json.JSONDecoder().raw_decode(sin[inicio:])
            if isinstance(objeto, dict):
                return objeto
        except ValueError:
            pass
        inicio = sin.find("{", inicio + 1)
    raise ValueError("la respuesta no trae un parche JSON")


# --- validar --------------------------------------------------------------------------------


@dataclass
class Decision:
    id: str
    resultado: str              # aplicada | expirada | rechazada | tarjeta
    op: str
    motivo: str = ""
    reemplaza: int | None = None    # índice (0-based) en el prefijo
    tarjeta: str | None = None
    promover: bool = False      # untrusted que, con el sí, pasa a `user` (M33.2)


@dataclass(frozen=True)
class Origen:
    """De dónde sale una propuesta: el mensaje del usuario del turno en que se hizo, y si ese
    turno leyó algo de fuera (correo, web, una web de un módulo…: `guarda_envios.es_lectura_no_confiable`)."""
    frase: str
    limpio: bool


def _sin_blancos(texto) -> str:
    return " ".join(str(texto or "").split())


def origen_en_mensajes(mensajes, texto: str) -> Origen | None:
    """El origen de `texto` en una conversación de Hermes (`state.db`, en orden): la llamada a
    `memoria_proponer` o `memoria_guardar` con ese texto (también por el puente) y el último
    mensaje del usuario antes de ella en su sesión. None si no está."""
    from lasecre import guarda_envios, puente

    objetivo, hallado = _sin_blancos(texto), None
    ultimo: dict[str, str] = {}
    fuera: dict[str, bool] = {}
    for m in mensajes:
        sid, rol = str(m.get("session_id") or ""), m.get("role")
        if rol == "user" and isinstance(m.get("content"), str):
            ultimo[sid], fuera[sid] = m["content"], False
            continue
        llamadas = m.get("tool_calls") or []
        if isinstance(llamadas, str):
            try:
                llamadas = json.loads(llamadas)
            except ValueError:
                llamadas = []
        for c in llamadas if isinstance(llamadas, list) else []:
            f = (c or {}).get("function") or {}
            args = f.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            nombre, args = puente.real(f.get("name", ""), args)
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            args = args if isinstance(args, dict) else {}
            if guarda_envios.es_lectura_no_confiable(nombre, args):
                fuera[sid] = True
            corto = puente.corto(nombre) if nombre.startswith(puente.PREFIJO_MCP) else nombre
            if corto in ("memoria_proponer", "memoria_guardar") and sid in ultimo \
                    and _sin_blancos(args.get("texto")) == objetivo:
                hallado = Origen(ultimo[sid], not fuera.get(sid, False))
    return hallado


def origenes_de_state_db(ruta: Path) -> Callable[[dict], Origen | None]:
    """`origen(entrada)` sobre el `state.db` de Hermes del perfil, en solo lectura."""
    import sqlite3

    try:
        con = sqlite3.connect(f"file:{Path(ruta)}?mode=ro", uri=True)
        try:
            filas = con.execute("SELECT session_id, role, content, tool_calls FROM messages "
                                "WHERE COALESCE(active, 1) = 1 ORDER BY id").fetchall()
        except sqlite3.OperationalError:
            filas = con.execute("SELECT session_id, role, content, tool_calls FROM messages ORDER BY id").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        filas = []
    mensajes = [{"session_id": f[0], "role": f[1], "content": f[2], "tool_calls": f[3]} for f in filas]
    return lambda entrada: origen_en_mensajes(mensajes, entrada.get("texto", ""))


@dataclass
class Plan:
    decisiones: list[Decision] = field(default_factory=list)

    def por(self, resultado: str) -> list[Decision]:
        return [d for d in self.decisiones if d.resultado == resultado]


def _indice(ref, prefijo: list[str]) -> int | None:
    m = re.fullmatch(r"m(\d+)", str(ref or "").strip())
    if not m or not 1 <= int(m.group(1)) <= len(prefijo):
        return None
    return int(m.group(1)) - 1


def validar(parche: dict, pendientes: list[dict], prefijo: list[str],
            en_prefijo: dict[tuple[str, str], str], tope: int = TOPE_PREFIJO,
            origenes: dict[str, Origen] | None = None) -> Plan:
    """Lo que el código acepta del parche. `en_prefijo`: (tema, clave) → texto de lo que una
    consolidación anterior ya llevó al prefijo (para ver un `add` que en realidad contradice).
    `origenes`: id → `Origen` de las entradas `untrusted` (las que se pueden promover)."""
    origenes = origenes or {}
    por_id = {e["id"]: e for e in pendientes}
    plan, vistos = Plan(), set()
    largo = list(prefijo)
    ops = parche.get("ops") if isinstance(parche, dict) else None
    if not isinstance(ops, list):
        return plan
    for op in ops:
        if not isinstance(op, dict):
            continue
        tipo, eid = op.get("op"), op.get("id")
        if tipo not in dm.OPERACIONES_PARCHE or eid not in por_id or eid in vistos:
            if isinstance(eid, str) and eid in por_id and eid not in vistos:
                vistos.add(eid)
                plan.decisiones.append(Decision(eid, "rechazada", str(tipo), "operación desconocida"))
            continue
        vistos.add(eid)
        e = por_id[eid]
        if tipo == "expire":
            plan.decisiones.append(Decision(eid, "expirada", tipo))
            continue
        promover = False
        if e.get("trust") != dm.USER:
            origen = origenes.get(eid)
            if origen is None or not origen.limpio or e.get("tipo") != "propuesta" or e.get("temporal"):
                motivo = ("untrusted: su turno leyó algo de fuera (M33)" if origen is not None and not origen.limpio
                          else "untrusted: nunca entra en el prefijo (M33)")
                plan.decisiones.append(Decision(eid, "rechazada", tipo, motivo))
                continue
            promover = True
        # Lo temporal: lo que se propuso con `caduca`. El `expires` de lo untrusted sin ella es el
        # tope de M33.3 (entradas de antes del campo `temporal`: lo de `user` con `expires`).
        if e.get("temporal") or (e.get("expires") and e.get("trust") == dm.USER):
            plan.decisiones.append(Decision(eid, "rechazada", tipo, "temporal: se queda en el diario hasta que caduque"))
            continue
        if e.get("tipo") == "leccion_provisional":
            plan.decisiones.append(Decision(eid, "tarjeta", tipo, "lección provisional → permanente"))
            continue
        reemplaza = _indice(op.get("reemplaza"), prefijo) if tipo == "supersede" else None
        if tipo == "add":
            anterior = en_prefijo.get((e.get("tema", ""), e.get("clave", "")))
            if anterior is not None and anterior in prefijo:
                reemplaza, tipo = prefijo.index(anterior), "supersede"
        if tipo == "supersede":
            if reemplaza is None:
                plan.decisiones.append(Decision(eid, "rechazada", tipo, "reemplaza una entrada que no existe"))
                continue
            motivo = "paráfrasis que contradice el prefijo" if promover else "contradice el prefijo"
            plan.decisiones.append(Decision(eid, "tarjeta", tipo, motivo, reemplaza, promover=promover))
            continue
        if _largo(largo + [e["texto"]]) > tope:
            plan.decisiones.append(Decision(eid, "rechazada", tipo, "no cabe en el prefijo (M30)"))
            continue
        largo.append(e["texto"])
        if promover:
            plan.decisiones.append(Decision(eid, "tarjeta", tipo, "paráfrasis del usuario", promover=True))
        else:
            plan.decisiones.append(Decision(eid, "aplicada", tipo))
    return plan


# --- tarjetas ---------------------------------------------------------------------------------


class Tarjetas(Protocol):
    def pedir(self, asunto: str, detalle: str) -> str: ...

    def decision(self, tarjeta_id: str) -> str: ...  # "si" | "no" | "pendiente"


class TarjetasAlmacen:
    """Las tarjetas de siempre (`Almacen`, tipo aprobación) con una semana para contestar."""

    def __init__(self, almacen, propietario: int, reloj: Callable[[], datetime],
                 timeout_s: int = 7 * 24 * 3600) -> None:
        self.almacen, self.propietario, self.reloj, self.timeout_s = almacen, propietario, reloj, timeout_s

    def pedir(self, asunto: str, detalle: str) -> str:
        from lasecre.almacen import TipoSolicitud
        from lasecre.permisos import Accion

        s = self.almacen.crear_solicitud(TipoSolicitud.APROBACION, ASUNTO_TARJETA, self.propietario,
                                         self.reloj(), timeout_s=self.timeout_s,
                                         detalle=f"{asunto}\n{detalle}"[:4000], accion=Accion.COMANDO)
        return s.id

    def decision(self, tarjeta_id: str) -> str:
        from lasecre.almacen import EstadoSolicitud

        self.almacen.caducar(self.reloj())
        s = self.almacen.solicitud(tarjeta_id)
        if s is None or s.estado in (EstadoSolicitud.RECHAZADA, EstadoSolicitud.CADUCADA):
            return "no"
        return "si" if s.estado is EstadoSolicitud.CONCEDIDA else "pendiente"


def texto_tarjeta(d: Decision, e: dict, prefijo: list[str], origen: Origen | None = None) -> tuple[str, str]:
    if d.promover and origen is not None:
        antes = (f"Tenía apuntado: «{prefijo[d.reemplaza]}».\n"
                 if d.op == "supersede" and d.reemplaza is not None else "")
        return ("Guardar un dato tuyo",
                f"{antes}Lo apunté así: «{e['texto']}».\nSale de lo que me dijiste: «{origen.frase}».\n"
                "¿Lo guardo como dato tuyo?")
    if d.op == "supersede" and d.reemplaza is not None:
        return ("Cambiar un dato de tu memoria",
                f"Tenía apuntado: «{prefijo[d.reemplaza]}».\nMe dijiste: «{e['texto']}» "
                f"(fuente: {e.get('fuente', '')}).\n¿Lo cambio?")
    return ("Guardar una lección para siempre",
            f"Lección del día: «{e['texto']}» (fuente: {e.get('fuente', '')}).\n¿La guardo como permanente?")


# --- la pasada ------------------------------------------------------------------------------


@dataclass
class Resultado:
    fecha: date
    modelo: str | None = None
    pendientes: int = 0
    aplicadas: list = field(default_factory=list)
    expiradas: list = field(default_factory=list)
    rechazadas: list = field(default_factory=list)
    tarjetas: list = field(default_factory=list)
    resueltas: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    parche: dict | None = None


def registro(repo: MemoriaRepo) -> list[dict]:
    try:
        lineas = (repo.raiz / FICHERO_ESTADO).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    salida = []
    for linea in lineas:
        try:
            salida.append(json.loads(linea))
        except ValueError:
            continue
    return salida


def _anotar(repo: MemoriaRepo, filas: list[dict]) -> None:
    if not filas:
        return
    with repo._lock():
        with open(repo.raiz / FICHERO_ESTADO, "a", encoding="utf-8") as f:
            for fila in filas:
                f.write(json.dumps(fila, ensure_ascii=False) + "\n")
        repo._commit([FICHERO_ESTADO], f"consolidación: {len(filas)} decisiones")


def consolidar(memoria: Path, prefijo_ruta: Path, ahora: datetime, modelo: Modelo | None,
               tarjetas: Tarjetas | None, nombre_modelo: str | None = None, tope: int = TOPE_PREFIJO,
               simular: bool = False, origen: Callable[[dict], Origen | None] | None = None,
               destino: DestinoPrefijo | DestinoNotas | None = None) -> Resultado:
    """Una pasada: resuelve las tarjetas de antes, pide el parche y aplica lo que valida.
    `origen(entrada)`: de dónde sale una entrada `untrusted` (`origenes_de_state_db`).
    `destino`: el prefijo del núcleo (por defecto, en `prefijo_ruta`) o las notas de la caja."""
    repo = MemoriaRepo(Path(memoria), hoy=lambda: ahora.date())
    diario = dm.Diario(repo, reloj=lambda: ahora)
    res = Resultado(fecha=ahora.date(), modelo=nombre_modelo)
    destino = destino or DestinoPrefijo(prefijo_ruta, tope)
    tope = destino.tope
    por_id = {e["id"]: e for e in diario.entradas()}
    previas = registro(repo)
    ultima = {f["id"]: f for f in previas}
    prefijo = destino.textos(repo, {e.get("tema", "") for e in por_id.values()} - {""})
    en_prefijo = {(f.get("tema", ""), f.get("clave", "")): f["texto_prefijo"]
                  for f in previas if f.get("texto_prefijo")}
    en_prefijo.update(destino.por_clave())
    cambios: list[tuple[str, str | None, dict]] = []
    filas: list[dict] = []
    ts = ahora.isoformat()

    # 1. Las tarjetas que ya tienen respuesta.
    for f in ultima.values():
        if f.get("resultado") != "tarjeta" or tarjetas is None:
            continue
        decision = tarjetas.decision(f["tarjeta"])
        if decision == "pendiente":
            continue
        e = por_id.get(f["id"])
        fila = {"id": f["id"], "ts": ts, "op": f.get("op"), "tarjeta": f["tarjeta"]}
        if decision == "si" and e is not None:
            if f.get("promover"):
                fila["promovida"], fila["trust"] = True, dm.USER
            if f.get("promover") and f.get("op") == "add" and _largo(prefijo + [e["texto"]]) > tope:
                fila.update(resultado="denegada", motivo="no cabe en el prefijo (M30)")
            elif f.get("promover") and f.get("op") == "add":
                prefijo.append(e["texto"])
                cambios.append(("add", None, e))
                fila.update(resultado="aprobada", tema=e.get("tema"), clave=e.get("clave"),
                            texto_prefijo=e["texto"])
            elif f.get("op") == "supersede" and f.get("antes") in prefijo:
                prefijo[prefijo.index(f["antes"])] = e["texto"]
                cambios.append(("supersede", f["antes"], e))
                fila.update(resultado="aprobada", tema=e.get("tema"), clave=e.get("clave"),
                            texto_prefijo=e["texto"])
            elif e.get("tipo") == "leccion_provisional":
                if not simular:
                    repo.guardar("lecciones", e["clave"], e["texto"], e["fuente"])
                fila.update(resultado="aprobada")
            else:
                fila.update(resultado="denegada", motivo="la entrada del prefijo ya no está")
        else:
            fila.update(resultado="denegada")
        res.resueltas.append(fila)
        filas.append(fila)

    # 2. El parche de esta noche.
    cerradas = {f["id"] for f in previas + filas if f.get("resultado") in FINALES + ("tarjeta",)}
    pendientes = [e for e in por_id.values() if e["id"] not in cerradas][:MAX_PENDIENTES]
    res.pendientes = len(pendientes)
    if pendientes and modelo is None:
        res.errores.append("sin modelo para consolidar: las propuestas siguen en el diario")
    elif pendientes:
        try:
            parche = leer_parche(modelo(mensajes(prefijo, pendientes, ahora.date())))
            res.parche = parche
        except Exception as exc:  # noqa: BLE001 — un parche roto no toca nada
            res.errores.append(f"parche: {type(exc).__name__}: {str(exc)[:200]}")
            parche = None
        if parche is not None:
            # El origen: primero el puntero del diario (lo anota el plugin al proponer, con la frase
            # literal); si no lo hay, la conversación de Hermes (`origen`, el state.db).
            origenes = {}
            del_diario = diario.origenes()
            for e in pendientes:
                if e.get("trust") == dm.USER:
                    continue
                anotado = del_diario.get(e["id"])
                if anotado is not None:
                    if anotado.get("frase"):
                        origenes[e["id"]] = Origen(anotado["frase"], bool(anotado.get("limpio")))
                    continue  # con el puntero pero sin frase (llevaba un secreto): sin tarjeta
                if origen is None:
                    continue
                try:
                    o = origen(e)
                except Exception:  # noqa: BLE001 — sin origen, untrusted como siempre
                    o = None
                if o is not None:
                    origenes[e["id"]] = o
            plan = validar(parche, pendientes, prefijo, en_prefijo, tope, origenes)
            for d in plan.decisiones:
                e = next(x for x in pendientes if x["id"] == d.id)
                fila = {"id": d.id, "ts": ts, "op": d.op, "resultado": d.resultado, "motivo": d.motivo,
                        "tema": e.get("tema"), "clave": e.get("clave"), "trust": e.get("trust")}
                if d.resultado == "aplicada":
                    prefijo.append(e["texto"])
                    cambios.append(("add", None, e))
                    fila["texto_prefijo"] = e["texto"]
                    res.aplicadas.append(fila)
                elif d.resultado == "tarjeta":
                    if tarjetas is None or simular:
                        fila.update(resultado="rechazada", motivo=d.motivo + "; sin tarjetas")
                        res.rechazadas.append(fila)
                    else:
                        asunto, detalle = texto_tarjeta(d, e, prefijo, origenes.get(d.id) if parche else None)
                        fila["tarjeta"] = tarjetas.pedir(asunto, detalle)
                        if d.reemplaza is not None:
                            fila["antes"] = prefijo[d.reemplaza]
                        if d.promover:
                            fila["promover"] = True
                            fila["frase_usuario"] = origenes[d.id].frase
                        res.tarjetas.append(fila)
                elif d.resultado == "expirada":
                    res.expiradas.append(fila)
                else:
                    res.rechazadas.append(fila)
                filas.append(fila)
    if not simular:
        if cambios:
            res.errores += destino.aplicar(prefijo, cambios, repo)
        _anotar(repo, filas)
    return res


def texto(res: Resultado) -> str:
    """Las líneas de DREAMS.md de esta capa."""
    lineas = [f"- Consolidación con modelo ({res.modelo or 'sin modelo'}): {res.pendientes} propuestas pendientes; "
              f"{len(res.aplicadas)} al prefijo, {len(res.tarjetas)} tarjetas, {len(res.expiradas)} cerradas, "
              f"{len(res.rechazadas)} rechazadas por el código, {len(res.resueltas)} tarjetas resueltas"]
    lineas += [f"  - rechazada {f['tema']}/{f['clave']}: {f['motivo']}" for f in res.rechazadas[:12]]
    if res.errores:
        lineas.append(f"  - errores: {'; '.join(res.errores)}")
    return "\n".join(lineas) + "\n"


# --- al volver (punto de enganche del hilo multiusuario) ------------------------------------


def marcar_hecha(estado: Path, ahora: datetime) -> None:
    Path(estado).mkdir(mode=0o700, parents=True, exist_ok=True)
    escribir_atomico(Path(estado) / FICHERO_ULTIMA, json.dumps({"ts": ahora.isoformat()}) + "\n")


def toca_consolidar(estado: Path, ahora: datetime, hora: time = HORA_SUENO) -> bool:
    """¿Falta la pasada de la última noche? Sí si nunca se hizo o si la última buena es de antes
    de la última `hora` programada (el ordenador estaba apagado). Lo llama quien arranca el
    servicio de cada ordenador (hilo multiusuario)."""
    try:
        ultima = datetime.fromisoformat(json.loads((Path(estado) / FICHERO_ULTIMA).read_text())["ts"])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return True
    programada = datetime.combine(ahora.date(), hora, tzinfo=ahora.tzinfo)
    if programada > ahora:
        programada -= timedelta(days=1)
    return ultima < programada


__all__ = ["ASUNTO_TARJETA", "Decision", "DestinoNotas", "DestinoPrefijo", "destino_para", "Origen", "origen_en_mensajes", "origenes_de_state_db", "FICHERO_ESTADO", "ModeloConsolidacion", "Plan", "Resultado",
           "SISTEMA", "TOPE_PREFIJO", "Tarjetas", "TarjetasAlmacen", "cliente", "consolidar",
           "elegir_modelo", "es_local", "escribir_prefijo", "leer_parche", "leer_prefijo", "marcar_hecha",
           "mensajes", "registro", "texto", "toca_consolidar", "validar"]
