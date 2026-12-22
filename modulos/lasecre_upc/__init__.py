"""La UPC como conexión: el Racó (API de la FIB y sesión web) y Atenea.

Un módulo de fuera del núcleo (docs/lasecre/plan-nucleo.md §3): trae sus
herramientas del MCP, sus filas en Conexiones y en el inventario de
`conexiones.json`, y su código, que se importa al usarlo (`acciones`). El
núcleo no lo nombra: lo descubre en `modulos/`.

Este fichero solo importa la biblioteca estándar en su nivel superior: lo lee
el registro en cualquier máquina. `modulo()` construye la declaración cuando
el registro la pide, así no hay import circular con `lasecre.modulo`.
"""

from __future__ import annotations

_TEXTO = {"type": "string"}


def _tool(nombre: str, descripcion: str, propiedades: dict, obligatorios: list[str]) -> dict:
    return {"name": nombre, "description": descripcion,
            "inputSchema": {"type": "object", "properties": propiedades, "required": obligatorios,
                            "additionalProperties": False}}


ESQUEMAS: tuple[dict, ...] = (
    _tool("asegurar_sesion_raco", "Abre el Racó en el Chrome de la secre e inicia sesión si hace falta, sin mostrar secretos. Solo da éxito en la portada privada.", {}, []),
    _tool("capturar_raco", "Captura la página abierta en el Chrome de la secre, se la manda a {dueno} por Telegram y borra el fichero. Nunca captura logins ni códigos.", {"caption": _TEXTO}, ["caption"]),
    _tool("leer_raco", "Texto y enlaces de la pestaña abierta en el Chrome de la secre (Racó, Atenea, webs UPC, Google Sites/Drive/Docs). No devuelve páginas de login.", {}, []),
    _tool("raco_api", "API v2 de la FIB con la cuenta de {dueno}, solo GET y sin navegador. ruta relativa a https://api.fib.upc.edu/v2/ o URL completa. Privado: jo, jo/avisos (con adjunts), jo/assignatures, jo/classes (horario), jo/practiques, jo/projectes, jo/examens (sus próximos exámenes, con aula). Público: assignatures/<codi>[/guia], quadrimestres/actual, aules. parametros: filtros de la query. Adjuntos con descargar_fichero; lo que no está en la API (Documentació exàmens, fòrums), con navegar_raco.", {"ruta": _TEXTO, "parametros": {"type": "object"}}, ["ruta"]),
    _tool("atenea_api", "Moodle de Atenea con la clave de {dueno}, sin navegador. Solo lectura *_get_*: core_webservice_get_site_info (userid), core_enrol_get_users_courses {userid}, core_course_get_contents {courseid}, mod_assign_get_assignments {courseids:[..]}, mod_assign_get_submission_status {assignid}, core_calendar_get_action_events_by_timesort {timesortfrom}, gradereport_user_get_grade_items {courseid}, mod_forum_get_forum_discussions {forumid}. Los pluginfile.php, con descargar_fichero.", {"funcion": _TEXTO, "parametros": {"type": "object"}}, ["funcion"]),
    _tool("navegar_raco", "Abre y lee, solo GET, una página con la cuenta UPC de {dueno}: raco.fib.upc.edu, atenea.upc.edu, cualquier *.upc.edu y sites/drive/docs.google.com. Completa sola el login de la UPC, de Atenea o de Google. No envía formularios. Si falla, dice el estado real.", {"url": _TEXTO}, ["url"]),
    _tool("descargar_fichero", "Descarga con la sesión del Chrome de la secre un fichero académico (adjunto del Racó, recurso de Atenea, UPCommons, Drive; un Doc sale en PDF) a ~/src/upc/<carpeta>, p. ej. Q5/APRNS/examens; sin carpeta, a _descargas/<host>. No pisa ficheros.", {"url": _TEXTO, "carpeta": _TEXTO}, ["url"]),
    _tool(
        "estudio_estado",
        (
            "Estudio de {dueno}: tramo del plan con su gate, lista de la semana, foco de "
            "la app, repasos vencidos, minutos de hoy y de la semana (meta 840), días "
            "seguidos a cero, bloques 📚 y huecos de los próximos dias (1-14)."
        ),
        {"dias": {"type": "integer"}},
        [],
    ),
)


def _acciones(servicio):
    from lasecre_upc.acciones import acciones

    return acciones(servicio)


def _plazos(raiz):
    from lasecre_upc.plazos import plazos

    return plazos(raiz)


def _sondas():
    from lasecre_upc.sondas import sondas

    return sondas()


def _perfiles_web():
    from lasecre_upc.web import perfiles

    return perfiles()


def _narracion():
    from lasecre_upc.narracion import narracion

    return narracion()


def _grupo_digest(grupo: str):
    """Los grupos de las entregas (`vigilante_raco.grupo_digest`): por asignatura o la UPC."""
    if grupo.startswith("raco:") and grupo[5:].strip():
        return f"En {grupo[5:].strip()}", " en el Racó"
    if grupo == "upc":
        return "En la UPC", ""
    return None


def _ordenes(servicio, orden: str, resto: list[str]):
    if orden not in ("ver", "api", "atenea", "get"):
        return None
    from lasecre_upc.acciones import orden as atender

    return atender(servicio, orden, resto)


def _triggers():
    from lasecre_upc.triggers import fuentes

    return fuentes()


# Las filas del inventario (`lasecre.conexiones`) que solo tienen un ok si hay credenciales de verdad.
FILAS_CREDENCIALES = ("raco_api", "raco_web", "atenea")


def _estado_credenciales(filas: dict) -> tuple[str, str]:
    """`(estado, detalle)` del nodo según lo que han visto las sondas: encendido solo
    con un ok real del Racó o de Atenea; un fallo de clase conocida es error."""
    nuestras = {n: filas[n] for n in FILAS_CREDENCIALES if isinstance(filas.get(n), dict)}
    rotas = [e for e in nuestras.values() if e.get("clase_error")]
    if rotas:
        return "error", "El Racó o Atenea piden entrar otra vez"
    if any(e.get("ultimo_ok") for e in nuestras.values()):
        return "encendido", "Racó y Atenea"
    return "apagado", "Aún no has entrado en el Racó ni en Atenea"


def _onboarding(ent):
    """Su nodo del onboarding (contratos-app §2.1), solo si el módulo está activo en
    `instancia.toml` (`[modulos]`; la caja de antes, sin el fichero, lo tiene todo)."""
    from lasecre import instancia, setup
    from lasecre.onboarding import NodoModulo

    activos = instancia.modulos_activos(ent.raiz)
    if activos is not None and "upc" not in activos:
        return ()

    def sonda():
        from lasecre import conexiones
        from lasecre import modulo as mod

        chequeos = mod.chequeos(ent.raiz)
        malos = [c for c in chequeos if str(c.get("id", "")).startswith(("upc", "raco", "atenea")) and not c.get("ok")]
        if malos:
            return "error", malos[0].get("detalle", "Racó sin sesión")
        return _estado_credenciales(conexiones.leer())

    def conectar():
        setup.modulos(ent, activar=["upc"])
        return "Entra en el Racó desde tu ordenador"

    return (NodoModulo(
        "upc", "Racó y Atenea", "upc", sonda, conectar, icono="uni",
        espera="Esperando a que entres en el Racó…",
        ficha={"resumen": "Leo tus asignaturas y tus entregas de la UPC para avisarte antes de cada plazo.",
               "lee": "Avisos del Racó, entregas y plazos de Atenea.",
               "pie": "Te abro tu ordenador para entrar en el Racó. Cuando entres, la pieza se enciende sola."},
        para=("estudio", "las_dos")),)


def _herramientas_onboarding(ent):
    from lasecre_upc.conectar import herramientas

    return herramientas(ent)


def _lector(raiz, ahora):
    from lasecre_upc.vigilante_raco import leer_de_fondo

    return leer_de_fondo(raiz, ahora)


def modulo():
    from lasecre.modulo import Modulo

    return Modulo(
        "upc", "Racó, Atenea y estudio de la UPC",
        frozenset(e["name"] for e in ESQUEMAS),
        requiere=("navegador",),
        esquemas=ESQUEMAS,
        acciones=_acciones,
        ordenes=_ordenes,
        plazos=_plazos,
        sondas=_sondas,
        triggers=_triggers,
        onboarding=_onboarding,
        herramientas_onboarding=_herramientas_onboarding,
        lector=_lector,
        perfiles_web=_perfiles_web,
        narracion=_narracion,
        webs=(("fib.upc.edu", "el Racó"), ("atenea.upc.edu", "Atenea")),
        fuentes=(("raco", "El Racó"), ("atenea", "Atenea")),
        categoria_plazos="universidad",
        grupo_digest=_grupo_digest,
        lecturas_externas=frozenset({"leer_raco", "navegar_raco", "raco_api", "atenea_api",
                                     "descargar_fichero"}),
        solo_lectura=frozenset({"raco_api", "atenea_api", "estudio_estado"}),
        globales=frozenset({"raco_api", "atenea_api", "navegar_raco", "leer_raco", "descargar_fichero",
                            "capturar_raco", "asegurar_sesion_raco"}),
        origenes_info=("vigilante-raco",),
        packs=("upc-raco-atenea",),
        uso=("secre ver <url>                 # lee una página (Racó, Atenea, Aprèn…)",
             "secre api <ruta> [json]         # API de la FIB: jo/avisos, jo/classes…",
             "secre atenea <funcion> [json]   # servicio web de Atenea, solo lectura",
             "secre get <url> [carpeta]       # baja un fichero a ~/src/upc/<carpeta>"),
        navegador=frozenset({"navegar_raco"}),
        escritorio=frozenset({"asegurar_sesion_raco", "capturar_raco", "leer_raco", "navegar_raco",
                              "descargar_fichero"}),
        conexiones=(
            ("raco", "El Racó", "raco", "Universidad", "Sigue tus entregas, notas y avisos de la FIB.",
             "Se autoriza en tu ordenador con tu cuenta de la UPC.", ("raco_api", "raco_web")),
            ("atenea", "Atenea", "atenea", "Universidad", "Mira las tareas y los plazos de tus asignaturas.",
             "Se conecta en tu ordenador con una clave de Atenea.", ("atenea",)),
        ),
        inventario=(
            ("raco_api", "oauth", "Autoriza otra vez la app de la FIB y siembra el refresh token: "
                                  "`python -m lasecre_upc.raco.api sembrar < refresh_token`.",
             ("el Racó", "Hay que volver a autorizar la app de la FIB."),
             ("El Racó", "raco", None, "app")),
            ("raco_web", "sesion_web", "La secre la renueva con `asegurar_sesion_raco`; si pide 2FA, apruébalo.",
             ("la web del Racó", "Si pide 2FA, que lo apruebe."),
             ("El Racó", "raco", None, "app")),
            ("atenea", "api", "Reinicia la clave en https://atenea.upc.edu/user/managetoken.php y guárdala "
                              "en `pw` como `atenea-ws-token`.",
             ("Atenea", "Hay que sacar una clave nueva en Atenea y guardarla."),
             ("Atenea", "atenea", None, "app")),
        ),
    )
