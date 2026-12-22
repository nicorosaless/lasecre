"""Qué trae cada módulo y qué está activo (contrato v1 §2, plan de reducción §3.2).

La frontera es este registro, no carpetas: el código sigue donde estaba y aquí
se declara de quién es cada herramienta del MCP. Un test exige que cada
herramienta sea del núcleo o de exactamente un módulo.

Sin `instancia.toml` (la caja de la persona) todo está activo y `activos` y
`herramientas_publicadas` devuelven None: el MCP publica lo de siempre. Con
él, el núcleo más los módulos de `[modulos].activos` y lo que estos
`requiere`n. Un pack (`packs/<slug>`) se activa con su slug y no trae
herramientas del MCP.

Decisiones del reparto (las que no dicta el contrato):

- `consultar_calendario` es de la caja (`caja`): nombra a personas concretas, y
  en una instancia lo cubre `calendario_buscar` (la tabla 3.3 de la reducción
  las funde). Hasta el miércoles 16 de diciembre de 2026 iba en el núcleo; salió
  para el margen de M24 y por §0 del plan de modelos.
- `correo_borrador`, al núcleo con el resto del correo hasta que exista
  `apps_ejecutar`.
- Los módulos de fuera del núcleo (`modulos/`) traen sus herramientas y su
  código; los que navegan con las sesiones del Chrome requieren `navegador`.
- `avisar_al_acabar` y `vigilancias` vigilan procesos de la caja: `caja`
  (plan §2.1, `vigilancias` es privado de la caja).
- `lazos_*`, al módulo `pendientes` (plan §2.1): sin los timers que abren y
  vencen lazos, solo son una lista.
- `casos_*`, al módulo `casos`: la biblioteca vive en el repo de la persona y el plan
  la aparca en el laboratorio.
- `cuotas`, `whatsapp` y `voz` no traen herramientas del MCP hoy; se activan
  por sus ganchos, timers y servicios. Un módulo puede traer solo un perfil de
  `web_abrir` (`Modulo.perfiles_web`).

Este módulo no importa nada pesado: lo leen `mcp_server` y `secre doctor` en
una máquina sin nada de la persona.
"""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from lasecre import instancia

RAIZ_PACKS = Path(__file__).resolve().parent.parent / "packs"
# Los módulos que no son del núcleo: un paquete por carpeta con `modulo()`
# (`modulos/lasecre_<nombre>/`). `lasecre/__init__.py` pone la carpeta en sys.path.
RAIZ_MODULOS = Path(__file__).resolve().parent.parent / "modulos"

Chequeo = dict  # {id, ok, nivel: "error"|"aviso", detalle, arreglo}


@dataclass(frozen=True)
class Modulo:
    nombre: str
    descripcion: str
    herramientas: frozenset[str]          # nombres del MCP que trae
    requiere: tuple[str, ...] = ()
    chequeos: Callable[[Path], list[Chequeo]] | None = None   # para `secre doctor`
    # Lo que la persona tiene que saber antes de activarlo. Con texto, `secre
    # setup modulos` no lo activa sin un sí explícito (plan-nucleo §6.3).
    riesgo: str = ""
    # Lo que trae un módulo de fuera del núcleo (plan-nucleo §3). Los del
    # núcleo que aún viven en `lasecre/` los dejan vacíos.
    esquemas: tuple[dict, ...] = ()        # las herramientas del MCP, con su inputSchema
    acciones: Callable[[Any], dict[str, Callable[..., dict]]] | None = None  # Servicio -> {nombre: función}
    escritorio: frozenset[str] = frozenset()  # las que toman el cerrojo del escritorio
    navegador: frozenset[str] = frozenset()   # las que mueven el Chrome de la secre (tareas en la app)
    # Filas de Conexiones: (id, nombre, servicio, categoría, para qué, cómo, ids del inventario).
    conexiones: tuple[tuple[str, str, str, str, str, str, tuple[str, ...]], ...] = ()
    # (nombre, tipo, cómo se arregla[, (nombre para la persona, qué tiene que hacer),
    #  (nombre en la app, servicio del logo, cuenta, clase)]).
    inventario: tuple[tuple, ...] = ()
    # Órdenes del CLI `secre`: (servicio, orden, argumentos) -> la salida, o None
    # si la orden no es suya. `uso` son sus líneas para la ayuda.
    ordenes: Callable[[Any, str, list[str]], dict | None] | None = None
    uso: tuple[str, ...] = ()
    # Filas de Plazos (`plazos_app.plazos`): raiz -> [(clave, prioridad, fila)].
    plazos: Callable[[Path], list[tuple[str, int, dict]]] | None = None
    # Sondas de `secre-conexiones sondear`: () -> {fila del inventario: sonda o None}.
    sondas: Callable[[], dict[str, Callable[[], None] | None]] | None = None
    # Fuentes de triggers (`lasecre.triggers.FuenteTrigger`): () -> [fuente]. Un
    # trigger `fuente` las nombra como `<módulo>.<id>` (plan-triggers §3.4).
    triggers: Callable[[], list] | None = None
    # Sus nodos del onboarding (`lasecre.onboarding.NodoModulo`, contratos-app §2.1):
    # Entorno de setup -> (nodo, …). El ordenador los publica; la app no conoce ninguno.
    onboarding: Callable[[Any], tuple] | None = None
    # Sus logos de «Tus herramientas» (`lasecre.onboarding_v2.Herramienta`): Entorno de setup ->
    # (herramienta, …). Solo las que funcionan aquí, estén o no activas: conectar activa el módulo.
    herramientas_onboarding: Callable[[Any], tuple] | None = None
    # Una pasada de lectura de fondo de lo suyo (`lasecre.lector`): (raiz, ahora) -> informe,
    # o None si la persona no lo ha conectado.
    lector: Callable[[Path, Any], dict | None] | None = None
    # Perfiles de `web_*` (`lasecre.web.Perfil`): () -> (perfil, …). Se importan al usarse.
    perfiles_web: Callable[[], tuple] | None = None
    # Cómo se cuentan sus pasos (`lasecre.narracion.de_modulos`): () -> dict.
    narracion: Callable[[], dict] | None = None
    # Sus webs (host, nombre con artículo: «el campus») para los botones y las
    # fuentes de los avisos; sus fuentes de plazos (id, nombre: «El campus»); la
    # categoría de Plazos de lo que viene de sus webs; y cómo se encabeza en el
    # digest un grupo suyo (grupo -> («En X», « en Y») o None).
    webs: tuple[tuple[str, str], ...] = ()
    fuentes: tuple[tuple[str, str], ...] = ()
    categoria_plazos: str = ""
    grupo_digest: Callable[[str], tuple[str, str] | None] | None = None
    # Para las guardas y los agentes: las que traen texto de otros (turno
    # contaminado), las que puede usar un subagente (solo leen), las que se
    # publican a los agentes de la caja (perfil `global`); los orígenes de sus
    # avisos que solo informan; y los slugs de sus packs propios.
    lecturas_externas: frozenset[str] = frozenset()
    solo_lectura: frozenset[str] = frozenset()
    globales: frozenset[str] = frozenset()
    origenes_info: tuple[str, ...] = ()
    packs: tuple[str, ...] = ()
    # Su trozo del SOUL de una instancia (`@SOUL_MODULOS@`): (Entorno de setup, dueño) -> texto.
    soul: Callable[[Any, str], str] | None = None
    # Su fachada para el núcleo y el plugin (`modulo.api(nombre)`): () -> objeto.
    api: Callable[[], Any] | None = None


NUCLEO: frozenset[str] = frozenset({
    # Correo y calendario (Composio).
    "correo_buscar", "correo_leer", "correo_borrador",
    "calendario_buscar", "calendario_crear",
    "calendario_modificar", "calendario_borrar",
    # Memoria.
    "memoria_buscar", "memoria_leer", "memoria_guardar", "memoria_olvidar",
    # Aprobaciones y secretos inline.
    "solicitar_aprobacion", "pedir_dato", "pedir_secreto", "secreto_estado",
    # Avisos.
    "eventos_recientes", "avisos_regla",
    # La Bandeja y los Plazos de Naru (los gestiona también la secre).
    "bandeja_listar", "bandeja_actuar", "bandeja_filtros", "bandeja_marcar",
    # Los cambios que hace la secre en la app, con «Deshacer», y el silencio.
    "cambios_deshacer", "silencio",
    # Los triggers v1 (`lasecre.triggers`): vigilar respuestas, remitentes, plazos…
    "vigilar",
    "plazos_listar", "plazos_guardar", "plazos_borrar",
    # El contrato del modelo (F6a del plan de modelos, lasecre/contrato_modelo.py).
    "consultar_experto", "memoria_proponer", "buscar_herramienta", "ver_esquema",
})


RIESGO_WHATSAPP = (
    "WhatsApp se lee con un cliente no oficial (whatsmeow), vinculado como un dispositivo más. "
    "WhatsApp puede bloquear la cuenta por usarlo. Los mensajes, también los de otras personas, "
    "se guardan en este ordenador, y lo que la secre lea de ellos llega al proveedor del modelo.")
RIESGO_ESCRITORIO = (
    "La secre podrá mover el ratón y escribir en el escritorio de este ordenador (Xorg). Ve y "
    "puede tocar todo lo que tengas abierto en él, con tus sesiones. Lo que vea en la pantalla "
    "llega al proveedor del modelo. Úsalo en un escritorio dedicado a la secre.")
# Lo que el transporte `diferido` deja a la vista en el array del modelo (M24, M27): el
# núcleo menos lo que se usa poco y se llama por el puente `usar_herramienta`
# (lasecre/puente.py). Sigue siendo del núcleo: se publica en toda instancia.
# Integración v1 (jueves 17 de diciembre de 2026): `bandeja_marcar`, `silencio` y
# `cambios_deshacer` (frente 4) también, para que el prefijo siga en 8K con `vigilar` a la vista.
BAJO_DEMANDA_NUCLEO: frozenset[str] = frozenset({
    "secreto_estado", "bandeja_filtros", "bandeja_marcar", "silencio", "cambios_deshacer"})
A_LA_VISTA: frozenset[str] = NUCLEO - BAJO_DEMANDA_NUCLEO


def _modulos(*modulos: Modulo) -> dict[str, Modulo]:
    return {m.nombre: m for m in modulos}


MODULOS: dict[str, Modulo] = _modulos(
    # Paso (docs/paso-router.md): `paso_ejecutar` y los gestos `cua_*` toman el
    # cerrojo del escritorio y traen texto de la pantalla (turno contaminado).
    Modulo("escritorio", "Reserva del escritorio compartido (Xorg, cua) y Paso", frozenset({
        "escritorio_tomar", "escritorio_soltar", "escritorio_estado",
        "cua_actuar", "cua_secuencia", "paso_ejecutar",
    }), riesgo=RIESGO_ESCRITORIO,
           escritorio=frozenset({"cua_actuar", "cua_secuencia", "paso_ejecutar"}),
           lecturas_externas=frozenset({"cua_actuar", "cua_secuencia", "paso_ejecutar"}),
           globales=frozenset({"cua_actuar", "cua_secuencia"})),
    Modulo("navegador", "Pestaña propia por CDP con sesiones (web_*) y descargas", frozenset({
        "web_abrir", "web_estado", "web_pulsar", "web_escribir", "web_elegir", "web_subir",
        "web_descargar", "web_login", "web_captura", "web_cerrar",
    })),
    Modulo("cuotas", "Cuotas de las cuentas de modelos", frozenset()),
    Modulo("caja", "Salud de la caja y avisos de «cuando acabe»", frozenset({
        "auditar_sesiones", "revisar_box", "avisar_al_acabar", "vigilancias", "consultar_calendario",
    })),
    Modulo("tareas", "Todoist", frozenset({
        "todoist_tareas", "todoist_crear", "todoist_actualizar", "todoist_cerrar",
        "todoist_borrar",
    })),
    Modulo("whatsapp", "WhatsApp", frozenset(), riesgo=RIESGO_WHATSAPP),
    Modulo("voz", "Llamadas de voz", frozenset()),
    Modulo("pendientes", "Lazos abiertos: correos sin respuesta, PRs y esperas", frozenset({
        "lazos_listar", "lazos_abrir", "lazos_cerrar",
    })),
    Modulo("casos", "Biblioteca de casos resueltos", frozenset({
        "casos_buscar", "casos_leer", "casos_guardar", "casos_resultado",
    })),
)


def descubrir(raiz: Path = RAIZ_MODULOS) -> tuple[dict[str, Modulo], dict[str, str]]:
    """Los módulos de `raiz/<paquete>/__init__.py` y los que no se pudieron
    cargar, con el porqué. Uno roto no impide cargar los demás.

    Cada paquete expone `modulo() -> Modulo`, que importa `lasecre.modulo`
    dentro: así da igual quién se importe primero (el registro o el paquete)."""
    encontrados: dict[str, Modulo] = {}
    rotos: dict[str, str] = {}
    if not raiz.is_dir():
        return encontrados, rotos
    if str(raiz) not in sys.path:
        sys.path.append(str(raiz))
    for carpeta in sorted(raiz.iterdir()):
        if not (carpeta / "__init__.py").is_file():
            continue
        try:
            fabrica = getattr(importlib.import_module(carpeta.name), "modulo", None)
            m = fabrica() if callable(fabrica) else None
            if not isinstance(m, Modulo):
                raise TypeError("no define modulo() -> Modulo")
            nombres = {e.get("name") for e in m.esquemas}
            if nombres != set(m.herramientas):
                raise ValueError(f"sus esquemas ({sorted(nombres)}) no son sus herramientas "
                                 f"({sorted(m.herramientas)})")
            if not m.escritorio <= m.herramientas:
                raise ValueError("escritorio nombra herramientas que no trae")
            if m.nombre in encontrados or m.nombre in _INTEGRADOS:
                raise ValueError(f"el nombre {m.nombre} ya está cogido")
        except Exception as error:  # noqa: BLE001 — un módulo roto no tumba al resto
            rotos[carpeta.name] = f"{type(error).__name__}: {error}"
            continue
        encontrados[m.nombre] = m
    return encontrados, rotos


_INTEGRADOS = frozenset(MODULOS)
EXTERNOS, ROTOS = descubrir()
MODULOS.update(EXTERNOS)


def api(nombre: str) -> Any | None:
    """La fachada de un módulo instalado (`Modulo.api`), o None si no está.

    Para lo opcional que el núcleo o el plugin usan si el módulo existe (los
    hilos de T3 en la Bandeja, p. ej.), sin importar su paquete por nombre."""
    m = MODULOS.get(nombre)
    return m.api() if m is not None and m.api is not None else None


def union(campo: str) -> frozenset:
    """La unión del campo `campo` (un conjunto o una tupla) de todos los módulos."""
    return frozenset().union(*(getattr(m, campo) for m in MODULOS.values()))


def webs() -> tuple[tuple[str, str, str], ...]:
    """(host, nombre con artículo, categoría de plazos) de las webs de los módulos."""
    return tuple((h, n, m.categoria_plazos) for m in MODULOS.values() for h, n in m.webs)


def fuentes() -> dict[str, str]:
    """Id de fuente de plazos -> nombre visible, de los módulos."""
    return {i: n for m in MODULOS.values() for i, n in m.fuentes}


def web_de(texto: str) -> tuple[str, str, str] | None:
    """La web de un módulo cuyo host sale en `texto` (una URL o una fuente)."""
    texto = (texto or "").lower()
    return next((w for w in webs() if w[0] in texto), None)


def modulo_de(herramienta: str) -> str | None:
    """El módulo que trae una herramienta; None si es del núcleo o no existe."""
    for m in MODULOS.values():
        if herramienta in m.herramientas:
            return m.nombre
    return None


def packs() -> frozenset[str]:
    """Slugs de los packs del repo (`packs/<slug>/manifest.toml`)."""
    if not RAIZ_PACKS.is_dir():
        return frozenset()
    return frozenset(p.parent.name for p in RAIZ_PACKS.glob("*/manifest.toml"))


def activos(raiz: Path) -> frozenset[str] | None:
    """Los nombres de `instancia.toml` tal cual (módulos y packs). None: legado, todo."""
    return instancia.modulos_activos(raiz)


def _con_requisitos(nombres: frozenset[str]) -> frozenset[str]:
    """Los módulos conocidos de `nombres` más lo que requieren, transitivamente."""
    pendientes = [n for n in nombres if n in MODULOS]
    cierre: set[str] = set()
    while pendientes:
        nombre = pendientes.pop()
        if nombre not in cierre:
            cierre.add(nombre)
            pendientes.extend(r for r in MODULOS[nombre].requiere if r in MODULOS)
    return frozenset(cierre)


def modulos_activos(raiz: Path) -> frozenset[str] | None:
    """Los módulos activos de la instancia con lo que requieren; None: legado, todos."""
    nombres = activos(raiz)
    return None if nombres is None else _con_requisitos(nombres)


def herramientas_publicadas(raiz: Path) -> frozenset[str] | None:
    """None: todas (legado). Si no, el núcleo y las de los módulos activos.

    Un `instancia.toml` ilegible lanza `instancia.InstanciaRota`: decide quien
    llama (el MCP se queda con el núcleo; `doctor` lo cuenta como error)."""
    nombres = activos(raiz)
    if nombres is None:
        return None
    herramientas = set(NUCLEO)
    for nombre in _con_requisitos(nombres):
        herramientas |= MODULOS[nombre].herramientas
    return frozenset(herramientas)


def _fallo(id_: str, nivel: str, detalle: str, arreglo: str) -> Chequeo:
    return {"id": id_, "ok": False, "nivel": nivel, "detalle": detalle, "arreglo": arreglo}


def chequeos(raiz: Path) -> list[Chequeo]:
    """Los chequeos de `secre doctor` de los módulos activos (todos, sin instancia)."""
    try:
        nombres = activos(raiz)
    except instancia.InstanciaRota as error:
        return [_fallo("instancia", "error", str(error),
                       f"corrige o borra {instancia.ruta(raiz)} y vuelve a `secre setup`")]
    salida: list[Chequeo] = [
        _fallo(f"modulo.{paquete}", "error", f"modulos/{paquete} no carga: {motivo}",
               f"arregla o quita modulos/{paquete}") for paquete, motivo in sorted(ROTOS.items())]
    if nombres is None:
        elegidos = list(MODULOS)
    else:
        conocidos = set(MODULOS) | packs()
        for nombre in sorted(nombres - conocidos):
            salida.append(_fallo(
                f"modulo.{nombre}", "aviso", f"{nombre}: no es un módulo ni un pack conocido",
                f"secre setup modulos --desactivar {nombre}"))
        elegidos = sorted(_con_requisitos(nombres))
    for nombre in elegidos:
        chequear = MODULOS[nombre].chequeos
        if chequear is None:
            continue
        try:
            salida.extend(chequear(raiz))
        except Exception as error:  # noqa: BLE001 — un módulo roto no tumba el doctor
            salida.append(_fallo(f"modulo.{nombre}", "error",
                                 f"el chequeo de {nombre} falló: {type(error).__name__}: {error}",
                                 f"secre setup modulos --desactivar {nombre}"))
    return salida
