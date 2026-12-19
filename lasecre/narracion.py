"""La secre cuenta lo que hace mientras trabaja y deja el rastro plegado.

Fase E (2026-12-07): producto para desarrolladores, de momento se enseña todo.

- `frase_de_herramienta` traduce una llamada a una frase de móvil, con los
  datos del paso («busco en tu correo "Bits" desde el 1 de diciembre»), sin nombres de
  herramientas. Lo interno también se cuenta (memoria, fichas, aprobaciones).
  Devuelve `None` si no la sabe; `frase_o_nombre` pone entonces el nombre y
  deja un aviso en el log para escribirle una.
- `pintar` hace el HTML de la Bot API y su respaldo en texto plano: en curso,
  un paso por línea; al cerrar, «8 pasos · 14 s» y debajo una cita plegable
  (`<blockquote expandable>`) con los pasos y la línea del modelo (modelo ·
  tiempo · tokens · reintentos). Nunca pasa de 4096 caracteres y todo pasa
  por `avisos.sin_codigos`.
- `Narrador` mantiene **un** mensaje por turno: lo crea el primer paso (o
  adopta el «en ello…» del acuse), lo edita como mucho cada
  `intervalo_edicion` segundos y, al cerrar el turno, lo deja plegado encima
  de la respuesta en vez de borrarlo.

Los hooks del agente solo encolan (`abrir`, `empezar`, `acabar`, `modelo`,
`reintento`, `cerrar`) y vuelven: la red la toca un hilo de fondo que llama a
`tick`. Un fallo de Telegram se apunta en el log y nunca sube al turno.

Solo un paso puede **crear** el mensaje: las herramientas corren entre
llamadas al modelo, y así ningún mensaje nuevo cae en medio del borrador con
el que Telegram escribe la respuesta final.
"""

from __future__ import annotations

import html as _html
import json
import logging
import re
import shlex
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Callable, Protocol

logger = logging.getLogger(__name__)

_LARGO_FICHERO = 40
_LARGO_DATO = 40
_LARGO_ERROR = 80
LIMITE = 4096  # caracteres de un mensaje de Telegram, ya sin etiquetas
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre")

_DIRECTAS = {
    "mcp__secretaria__descargar_fichero": "bajo el fichero",
    "mcp__secretaria__revisar_box": "reviso la máquina",
    "mcp__t3__t3_thread_launch": "lanzo un hilo en T3",
    "mcp__t3__t3_thread_read": "miro el hilo de T3",
    "mcp__t3__t3_thread_list": "miro los hilos de T3",
    "mcp__t3__t3_thread_send": "le escribo al hilo de T3",
    "vision_analyze": "miro la imagen",
    "image_generate": "hago la imagen",
    "cronjob": "preparo el aviso",
    "send_message": "mando el mensaje",
    # Lo interno (fase E): también se enseña.
    "skills_list": "miro mis fichas",
    "skill_manage": "retoco una ficha",
    "todo": "apunto los pasos",
    "clarify": "te pregunto",
    "mcp__secretaria__memoria_guardar": "guardo en tu memoria",
    "mcp__secretaria__memoria_olvidar": "quito algo de tu memoria",
    "mcp__secretaria__casos_buscar": "busco casos parecidos",
    "mcp__secretaria__casos_leer": "leo un caso",
    "mcp__secretaria__casos_guardar": "apunto lo aprendido",
    "mcp__secretaria__casos_resultado": "apunto cómo salió",
    "mcp__secretaria__solicitar_aprobacion": "te pido permiso",
    "mcp__secretaria__pedir_dato": "te pido un dato",
    "mcp__secretaria__eventos_recientes": "miro los avisos recientes",
    "mcp__secretaria__avisos_regla": "apunto cómo quieres los avisos",
    # Las que se quedaban sin frase (state.db, 30 días hasta el 2026-12-07).
    "mcp__secretaria__escritorio_soltar": "suelto el escritorio",
    "mcp__secretaria__todoist_tareas": "miro tu Todoist",
    "mcp__secretaria__calendario_modificar": "cambio un evento del calendario",
    "mcp__secretaria__auditar_sesiones": "reviso tus sesiones abiertas",
    "mcp__whatsapp__list_messages": "leo un chat de WhatsApp",
    "mcp__whatsapp__download_media": "bajo un adjunto de WhatsApp",
    "mcp__whatsapp__get_group_info": "miro un grupo de WhatsApp",
    "tool_describe": "miro cómo se usa una herramienta",
    "execute_code": "hago una cuenta con código",
}

# Las que llevan un dato: (frase, argumento, enlace).
_CON_DATO = {
    "mcp__secretaria__correo_buscar": ("busco en tu correo", "consulta", ""),
    "mcp__secretaria__todoist_crear": ("apunto en Todoist", "contenido", ""),
    "mcp__secretaria__calendario_crear": ("pongo en el calendario", "titulo", ""),
    "mcp__secretaria__calendario_buscar": ("busco en tu calendario", "consulta", ""),
    "mcp__whatsapp__list_chats": ("busco en WhatsApp", "query", ""),
    "mcp__whatsapp__search_contacts": ("busco un contacto", "query", ""),
}

def de_modulos() -> dict:
    """Lo que narran los módulos (`Modulo.narracion`): `herramienta` (funciones
    `(nombre sin prefijo, args) -> frase o None`), `app` ({herramienta:
    etiqueta}), `terminal` ((palabra, frase), …) y `rutas` ((trozo, frase), …)."""
    from lasecre import modulo

    salida: dict = {"herramienta": [], "app": {}, "terminal": [], "rutas": []}
    for m in modulo.MODULOS.values():
        if m.narracion is None:
            continue
        d = m.narracion()
        salida["herramienta"] += [d["herramienta"]] if d.get("herramienta") else []
        salida["app"].update(d.get("app") or {})
        salida["terminal"] += list(d.get("terminal") or ())
        salida["rutas"] += list(d.get("rutas") or ())
    return salida


_CALENDARIO_ESCRIBE = ("_create", "_patch", "_update", "_delete", "_quick_add", "_move")
_CORREO_ESCRIBE = ("gmail_send", "gmail_reply", "gmail_create_email_draft", "gmail_forward")

# (palabra en el comando, frase). Gana la primera que aparece.
_TERMINAL = (
    ("todoist_", "miro tu Todoist"),
    ("pdftotext", "leo los PDFs"),
    (".pdf", "leo los PDFs"),
    ("linear ", "miro Linear"),
    ("gh ", "miro GitHub"),
    ("git ", "miro el repo"),
)


def frase_de_herramienta(nombre: str, args: dict | None) -> str | None:
    """La frase para la persona, con los datos del paso. `None` si no se sabe."""
    args = args if isinstance(args, dict) else {}
    if nombre == "tool_call" and isinstance(args.get("name"), str):
        # Hermes envuelve a veces la llamada: se narra la de dentro.
        return frase_de_herramienta(args["name"], args.get("arguments"))
    if nombre in _DIRECTAS:
        return _DIRECTAS[nombre]
    if nombre in _CON_DATO:
        frase, clave, enlace = _CON_DATO[nombre]
        return _con_dato(frase, args.get(clave), enlace)
    if nombre == "mcp__secretaria__correo_leer":
        ids = args.get("mensaje_ids")
        cuantos = f"{len(ids)} correos" if isinstance(ids, list) and len(ids) > 1 else "un correo"
        return f"leo {cuantos}"
    if nombre.startswith("mcp__secretaria__"):
        for frase_de in de_modulos()["herramienta"]:
            frase = frase_de(nombre[len("mcp__secretaria__"):], args)
            if frase:
                return frase
    if nombre == "mcp__secretaria__escritorio_tomar":
        motivo = args.get("motivo")
        if isinstance(motivo, str) and motivo.strip():
            m = motivo.strip()[:_LARGO_DATO]
            return f"cojo el escritorio para {m[0].lower() + m[1:]}"
        return "cojo el escritorio"
    if nombre.startswith("mcp__secretaria__web_"):
        return _frase_de_pestana(nombre[len("mcp__secretaria__web_"):], args)
    if nombre == "mcp__secretaria__consultar_calendario":
        persona = str(args.get("persona", "")).lower()
        if persona == "otra":
            return "miro el otro calendario"
        if persona == "ambos":
            return "miro vuestros calendarios"
        return "miro tu calendario"
    if nombre == "terminal":
        return _frase_de_comando(args.get("command"))
    if nombre in ("write_file", "patch"):
        return _frase_de_guardar(args.get("path"))
    if nombre in ("read_file", "search_files"):
        return _frase_de_leer(nombre, args)
    if nombre == "web_search":
        return _con_dato("busco en internet", args.get("query"))
    if nombre == "web_extract":
        urls = args.get("urls")
        host = _host(urls[0] if isinstance(urls, list) and urls else args.get("url"))
        return f"leo {host}" if host else "leo una web"
    if nombre == "session_search":
        return _con_dato("repaso lo que hablamos", args.get("query"), "de ")
    if nombre == "skill_view":
        ficha = args.get("name")
        if isinstance(ficha, str) and ficha.strip():
            return f"leo la ficha de {ficha.strip()[:_LARGO_DATO]}"
        return "leo una ficha"
    if nombre == "memory":
        if args.get("action") in ("add", "replace", "remove"):
            return "apunto en mi memoria"
        return "repaso mi memoria"
    if nombre == "mcp__secretaria__memoria_buscar":
        return _con_dato("busco en tu memoria", args.get("consulta"))
    if nombre == "mcp__secretaria__memoria_leer":
        return _con_dato("leo tu memoria", args.get("tema"))
    if nombre.startswith("mcp__secretaria__tarea_"):
        return "anoto el encargo"
    if nombre.startswith("browser_"):
        return "miro una web"
    if nombre.startswith("mcp__cua__"):
        return "miro el escritorio"
    if nombre.startswith("mcp__t3__"):
        return "miro T3"
    return None


def frase_o_nombre(nombre: str, args: dict | None) -> str:
    """La frase o, si no la hay, el nombre de la herramienta y un aviso en el
    log para escribirle una."""
    try:
        frase = frase_de_herramienta(nombre or "", args)
    except Exception:  # noqa: BLE001 — un traductor roto no calla el paso
        logger.warning("secretaria: el traductor falló con %s", nombre, exc_info=True)
        frase = None
    if frase:
        return frase
    logger.warning("secretaria: la herramienta %s no tiene frase en narracion.py", nombre)
    return nombre or "paso sin nombre"


# --- la etiqueta de la app ----------------------------------------------------------
#
# La app no lleva las frases de Telegram («busco en internet…», en primera
# persona y minúscula): lleva una etiqueta cerrada, en gerundio con mayúscula,
# con el dato solo cuando aporta y es seguro (la consulta de una búsqueda, el
# host de una web). Lo que no está en la tabla es «Trabajando»: nunca el nombre
# crudo de la herramienta. Las claves son el nombre sin `mcp__<servidor>__`.

FALLBACK_APP = "Trabajando"
_LARGO_DATO_APP = 40

_ETIQUETAS_APP = {
    "correo_buscar": "Buscando en tu correo",
    "correo_leer": "Leyendo un correo",
    "consultar_calendario": "Mirando tu calendario",
    "calendario_buscar": "Mirando tu calendario",
    "calendario_crear": "Cambiando tu calendario",
    "calendario_modificar": "Cambiando tu calendario",
    "terminal": "Usando la terminal",
    "Bash": "Usando la terminal",
    "execute_code": "Ejecutando código",
    "read_file": "Leyendo un archivo",
    "Read": "Leyendo un archivo",
    "search_files": "Buscando en tus archivos",
    "write_file": "Guardando un archivo",
    "patch": "Guardando un archivo",
    "descargar_fichero": "Descargando un archivo",
    "web_search": "Buscando en internet",
    "WebSearch": "Buscando en internet",
    "web_fetch": "Leyendo una web",
    "WebFetch": "Leyendo una web",
    "web_extract": "Leyendo una web",
    "web_abrir": "Leyendo una web",
    "web_estado": "Navegando por una web",
    "web_actuar": "Navegando por una web",
    "web_cerrar": "Navegando por una web",
    "tool_search": "Buscando herramientas",
    "tool_describe": "Consultando una herramienta",
    "memoria_buscar": "Mirando tu memoria",
    "memoria_leer": "Mirando tu memoria",
    "memoria_guardar": "Guardando en tu memoria",
    "memoria_olvidar": "Guardando en tu memoria",
    "solicitar_aprobacion": "Pidiendo tu aprobación",
    "pedir_dato": "Pidiendo un dato",
    "clarify": "Esperando tu respuesta",
    "todoist_tareas": "Mirando tu Todoist",
    "todoist_crear": "Apuntando en Todoist",
    "session_search": "Repasando la conversación",
    "skill_view": "Consultando una ficha",
    "skills_list": "Consultando las fichas",
    "vision_analyze": "Mirando una imagen",
    "image_generate": "Generando una imagen",
    "cronjob": "Programando un aviso",
    "send_message": "Enviando un mensaje",
    "todo": "Organizando los pasos",
    "delegate_task": "Delegando una tarea",
    "escritorio_tomar": "Usando el escritorio",
    "escritorio_soltar": "Usando el escritorio",
    "eventos_recientes": "Mirando tus avisos",
    "estudio_estado": "Mirando tu plan de estudio",
}
# (prefijo del nombre sin servidor, etiqueta) y (servidor MCP, etiqueta).
_PREFIJOS_APP = (
    ("browser_", "Navegando por una web"),
    ("todoist_", "Mirando tu Todoist"),
    ("tarea_", "Anotando el encargo"),
    ("casos_", "Consultando casos parecidos"),
)
_SERVIDORES_APP = {
    "t3": "Revisando tus hilos de T3",
    "cua": "Usando el escritorio",
    "whatsapp": "Mirando WhatsApp",
}
_BUSCA_WEB = frozenset({"web_search", "WebSearch"})
_LEE_WEB = frozenset({"web_fetch", "WebFetch", "web_extract", "web_abrir"})


def _partir_mcp(nombre: str) -> tuple[str, str]:
    """`(servidor, nombre)`: `mcp__t3__t3_panorama` → `("t3", "t3_panorama")`."""
    if nombre.startswith("mcp__"):
        servidor, _, resto = nombre[5:].partition("__")
        if resto:
            return servidor, resto
    return "", nombre


def _dato_app(valor) -> str:
    """El dato entre comillas angulares, en una línea, sin códigos y recortado."""
    if not isinstance(valor, str) or not valor.strip():
        return ""
    from lasecre.chat_app import tapar_tokens

    texto = " ".join(tapar_tokens(_tapar(valor)).split())
    if len(texto) > _LARGO_DATO_APP:
        texto = texto[: _LARGO_DATO_APP - 1].rstrip() + "…"
    return f"«{texto}»" if texto else ""


def etiqueta_app(nombre, args) -> str:
    """La etiqueta del paso en curso para la app. Nunca lanza ni devuelve el
    nombre de la herramienta: lo que no conoce es `FALLBACK_APP`."""
    try:
        return _etiqueta_app(str(nombre or ""), args if isinstance(args, dict) else {})
    except Exception:  # noqa: BLE001 — la etiqueta nunca rompe un turno
        logger.warning("secretaria: la etiqueta de la app falló con %s", nombre, exc_info=True)
        return FALLBACK_APP


def _etiqueta_app(nombre: str, args: dict) -> str:
    if nombre == "tool_call" and isinstance(args.get("name"), str):
        return etiqueta_app(args["name"], args.get("arguments"))
    servidor, base = _partir_mcp(nombre)
    if base in _BUSCA_WEB:
        dato = _dato_app(args.get("query"))
        return f"Buscando en internet: {dato}" if dato else "Buscando en internet"
    if base in _LEE_WEB:
        urls = args.get("urls")
        host = _host(urls[0] if isinstance(urls, list) and urls else args.get("url"))
        return f"Leyendo {host[:_LARGO_DATO_APP]}" if host else "Leyendo una web"
    if base == "correo_buscar":
        dato = _dato_app(args.get("consulta"))
        return f"Buscando en tu correo: {dato}" if dato else "Buscando en tu correo"
    if base == "correo_leer":
        ids = args.get("mensaje_ids")
        return f"Leyendo {len(ids)} correos" if isinstance(ids, list) and len(ids) > 1 else "Leyendo un correo"
    if base == "memory":
        if args.get("action") in ("add", "replace", "remove"):
            return "Guardando en tu memoria"
        return "Mirando tu memoria"
    if "gmail" in base:
        return "Preparando un correo" if base in _CORREO_ESCRIBE else "Mirando tu correo"
    if base in _ETIQUETAS_APP:
        return _ETIQUETAS_APP[base]
    if base in de_modulos()["app"]:
        return de_modulos()["app"][base]
    for prefijo, etiqueta in _PREFIJOS_APP:
        if base.startswith(prefijo):
            return etiqueta
    if servidor in _SERVIDORES_APP:
        return _SERVIDORES_APP[servidor]
    if nombre:
        logger.info("secretaria: la herramienta %s no tiene etiqueta para la app", nombre)
    return FALLBACK_APP


def _dato(valor) -> str:
    """Un dato del paso entre comillas y recortado, o vacío."""
    if not isinstance(valor, str) or not valor.strip():
        return ""
    texto = " ".join(valor.split())
    if len(texto) > _LARGO_DATO:
        texto = texto[: _LARGO_DATO - 1].rstrip() + "…"
    return f'"{texto}"'


def _con_dato(frase: str, valor, enlace: str = "") -> str:
    dato = _dato(valor)
    return f"{frase} {enlace}{dato}" if dato else frase


def _host(url) -> str:
    if not isinstance(url, str) or "://" not in url:
        return ""
    host = re.split(r"[/?#]", url.split("://", 1)[1], maxsplit=1)[0].rsplit("@", 1)[-1].lower()
    return host[4:] if host.startswith("www.") else host


def _nombre_corto(ruta: str) -> str:
    nombre = PurePath(ruta).name
    if len(nombre) > _LARGO_FICHERO:
        nombre = nombre[: _LARGO_FICHERO - 1] + "…"
    return nombre


def _frase_de_leer(nombre: str, args: dict) -> str:
    ruta = args.get("path")
    ruta = ruta if isinstance(ruta, str) else ""
    if ruta.lower().endswith(".pdf"):
        return "leo los PDFs"
    for trozo, frase in de_modulos()["rutas"]:
        if trozo in ruta:
            return frase
    if nombre == "read_file":
        return f"leo {_nombre_corto(ruta)}" if ruta.strip() else "leo un fichero"
    patron = _dato(args.get("pattern"))
    return f"busco {patron} en los ficheros" if patron else "busco en los ficheros"


# La pestaña propia (`lasecre/web.py`). Nunca lo escrito: puede ser un dato de la persona.
_PESTANA = {
    "estado": "leo la página", "pulsar": "pulso en la página", "elegir": "elijo una opción",
    "descargar": "descargo un archivo", "login": "inicio sesión",
    "captura": "hago una captura de la página", "cerrar": "cierro la pestaña",
}


def _frase_de_pestana(accion: str, args: dict) -> str | None:
    if accion == "abrir":
        host = _host(args.get("url"))
        return f"abro {host}" if host else "abro una web"
    if accion == "escribir":
        return "escribo en un campo y lo envío" if args.get("enter") is True \
            else "escribo en un campo"
    if accion == "subir":
        ruta = args.get("ruta")
        return f"adjunto {_nombre_corto(ruta)}" if isinstance(ruta, str) and ruta.strip() \
            else "adjunto un archivo"
    return _PESTANA.get(accion)


def _frase_de_comando(comando) -> str:
    if not isinstance(comando, str):
        return "uso la terminal"
    texto = comando.lower()
    if "googlecalendar_" in texto:
        trozo = texto[texto.index("googlecalendar_"):].split()[0]
        if any(verbo in trozo for verbo in _CALENDARIO_ESCRIBE):
            return "toco tu calendario"
        return "miro tu calendario"
    if "gmail_" in texto:
        if any(verbo in texto for verbo in _CORREO_ESCRIBE):
            return "preparo el correo"
        consulta = _consulta_de_correo(comando)
        return f"busco en tu correo {consulta}" if consulta else "miro tu correo"
    for palabra, frase in (*_TERMINAL, *de_modulos()["terminal"]):
        if palabra in texto:
            return frase
    programa = _programa(comando)
    return f"uso la terminal ({programa})" if programa else "uso la terminal"


_ENVOLTORIOS = {"sudo", "-n", "env", "nohup", "time", "timeout", "exec", "nice"}


def _programa(comando: str) -> str:
    """El programa del último tramo tras `cd … &&`, sin variables ni
    envoltorios. Solo el nombre: el comando puede llevar claves."""
    tramo = comando.split("&&")[-1].split("|")[0]
    for palabra in tramo.split():
        if "=" in palabra or palabra in _ENVOLTORIOS or palabra.isdigit():
            continue
        nombre = PurePath(palabra).name
        return nombre[:20] if re.fullmatch(r"[\w.+-]+", nombre) else ""
    return ""


def _frase_de_guardar(ruta) -> str:
    if not isinstance(ruta, str) or not ruta.strip():
        return "guardo un archivo"
    return f"guardo {_nombre_corto(ruta)}"


_OPERADOR = re.compile(r"^-?[a-z_]+:\S*$")


def _consulta_de_correo(comando: str) -> str:
    """«"Bits" desde el 1 de diciembre» de un `composio execute GMAIL_FETCH_EMAILS -d
    '{"query": …}'`. Vacío si no hay consulta legible. Los operadores de
    Gmail que no dicen nada a la persona (`in:`, `category:`, `-from:`…) se callan."""
    try:
        partes = shlex.split(comando)
    except ValueError:
        return ""
    consulta = ""
    for previo, parte in zip(partes, partes[1:]):
        if previo in ("-d", "--data") and parte.strip().startswith("{"):
            try:
                consulta = str(json.loads(parte).get("query") or "")
            except (ValueError, AttributeError):
                return ""
    palabras, de, cuando = [], "", []
    for trozo in consulta.split():
        clave, _, valor = trozo.partition(":")
        if not _OPERADOR.match(trozo):
            palabras.append(trozo.strip('"'))
        elif clave == "after" and _fecha(valor):
            cuando.append(f"desde el {_fecha(valor)}")
        elif clave == "before" and _fecha(valor):
            cuando.append(f"hasta el {_fecha(valor)}")
        elif clave == "newer_than" and re.fullmatch(r"\d+d", valor):
            dias = int(valor[:-1])
            cuando.append("del último día" if dias == 1 else f"de los últimos {dias} días")
        elif clave == "from" and valor:
            de = f"de {valor}"
    buscado = _dato(" ".join(p for p in palabras if p))
    return " ".join(t for t in [buscado, de, *cuando] if t)


def _fecha(valor: str) -> str:
    """«1 de diciembre» de un «2026/12/01» de Gmail."""
    encontrado = re.fullmatch(r"\d{4}[/-](\d{1,2})[/-](\d{1,2})", valor)
    if not encontrado or not 1 <= int(encontrado.group(1)) <= 12:
        return ""
    return f"{int(encontrado.group(2))} de {MESES[int(encontrado.group(1)) - 1]}"


# --- pintar el rastro -------------------------------------------------------

# Un paso pintable: (frase, segundos o None si sigue en marcha, error o None).
PasoPintable = tuple[str, "float | None", "str | None"]


def duracion(segundos: float) -> str:
    """«0,4 s», «14 s», «2 min 5 s»."""
    segundos = max(0.0, float(segundos))
    if segundos < 10:
        return f"{segundos:.1f} s".replace(".", ",")
    if segundos < 60:
        return f"{round(segundos)} s"
    minutos, resto = divmod(round(segundos), 60)
    return f"{minutos} min {resto} s" if resto else f"{minutos} min"


def _miles(numero: int) -> str:
    return f"{int(numero):,}".replace(",", ".")


def _linea(frase: str, segundos, error, cerrado: bool) -> str:
    texto = _mayuscula(" ".join(str(frase).split()))
    if segundos is None:
        return texto + (" · sin acabar" if cerrado else "…")
    texto += f" · {duracion(segundos)}"
    if error:
        motivo = " ".join(str(error).split())
        if len(motivo) > _LARGO_ERROR:
            motivo = motivo[: _LARGO_ERROR - 1].rstrip() + "…"
        texto += f" · ha fallado: {motivo}"
    return texto


def _mayuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _tapar(texto: str) -> str:
    from lasecre.avisos import sin_codigos

    return sin_codigos(texto)


def pintar(pasos: list[PasoPintable], *, cerrado: bool, total_s: float = 0.0,
           cierre: str = "") -> tuple[str, str]:
    """`(html, plano)` del rastro. En curso, un paso por línea; cerrado, la
    cabecera «N pasos · T» y la cita plegable con los pasos y `cierre`.
    Si no cabe en 4096 caracteres, se quitan los pasos más viejos."""
    lineas = [_tapar(_linea(f, s, e, cerrado)) for f, s, e in pasos]
    cierre = _tapar(cierre)
    cabecera = f"{len(pasos)} {'paso' if len(pasos) == 1 else 'pasos'} · {duracion(total_s)}"
    quitados = 0
    while True:
        visibles = lineas[quitados:]
        if quitados:
            visibles = [f"({quitados} pasos más arriba que no caben)"] + visibles
        cuerpo = visibles + ([cierre] if cerrado and cierre else [])
        plano = "\n".join(([cabecera] if cerrado else []) + cuerpo)
        if len(plano) <= LIMITE or quitados >= len(lineas):
            break
        quitados += max(1, (len(plano) - LIMITE) // 80)
        quitados = min(quitados, len(lineas))
    plano = plano[:LIMITE]
    if not cerrado:
        return "\n".join(_html.escape(linea, quote=True) for linea in cuerpo), plano
    citado = _html.escape("\n".join(cuerpo), quote=True)
    return f"{_html.escape(cabecera)}\n<blockquote expandable>{citado}</blockquote>", plano


# --- el mensaje del turno ---------------------------------------------------


class ApiDeEstado(Protocol):
    def enviar_estado(self, texto: str, html: bool = False) -> int: ...
    def editar_estado(self, message_id: int, texto: str, html: bool = False) -> None: ...
    def escribiendo(self) -> None: ...


@dataclass
class _Paso:
    frase: str
    empezado: float
    segundos: float | None = None
    error: str | None = None


@dataclass
class _Turno:
    abierto: float
    actividad: float
    pasos: dict[str, _Paso] = field(default_factory=dict)
    modelos: list[str] = field(default_factory=list)
    tokens: int = 0
    segundos_modelo: float = 0.0
    reintentos: int = 0
    mensaje: int | None = None
    mostrado: str = ""
    ultimo_envio: float | None = None
    cerrado: float | None = None
    intentos_cierre: int = 0


_INTENTOS_CIERRE = 3


class Narrador:
    """Un mensaje de estado por turno. Los hooks encolan; `tick` hace la red.

    `adoptar`, si se da, devuelve el id del «en ello…» del acuse para editarlo
    en vez de mandar otro mensaje (None si no hay acuse que adoptar)."""

    def __init__(
        self,
        api: ApiDeEstado,
        reloj: Callable[[], float] = time.monotonic,
        *,
        intervalo_edicion: float = 1.5,
        caducidad: float = 20 * 60.0,
        adoptar: Callable[[], int | None] | None = None,
    ) -> None:
        self.api = api
        self.reloj = reloj
        self.intervalo_edicion = intervalo_edicion
        self.caducidad = caducidad
        self.adoptar = adoptar
        self._cola: deque[tuple] = deque()
        self._turnos: dict[str, _Turno] = {}
        self._despertar = threading.Event()
        self._parada = threading.Event()
        self._hilo: threading.Thread | None = None

    # --- lo que llaman los hooks (no bloquea) ---------------------------------

    def abrir(self, turno: str) -> None:
        self._encolar("abrir", turno)

    def empezar(self, turno: str, paso: str, frase: str) -> None:
        self._encolar("empezar", turno, paso, frase)

    def acabar(self, turno: str, paso: str, frase: str, duracion_ms, error: str = "") -> None:
        self._encolar("acabar", turno, paso, frase, duracion_ms, error)

    def modelo(self, turno: str, nombre: str, uso: dict | None, segundos) -> None:
        self._encolar("modelo", turno, nombre, uso, segundos)

    def reintento(self, turno: str) -> None:
        self._encolar("reintento", turno)

    def cerrar(self, turno: str) -> None:
        self._encolar("cerrar", turno)

    def abierto(self, turno: str) -> bool:
        actual = self._turnos.get(turno)
        return any(c[1] == turno for c in list(self._cola)) or (
            actual is not None and actual.cerrado is None)

    def _encolar(self, que: str, turno: str, *datos) -> None:
        self._cola.append((que, turno, self.reloj(), datos))
        self._despertar.set()

    # --- hilo de fondo ----------------------------------------------------------

    def arrancar(self) -> None:
        if self._hilo is not None and self._hilo.is_alive():
            return
        self._parada.clear()
        self._hilo = threading.Thread(target=self._bucle, name="secre-narrador", daemon=True)
        self._hilo.start()

    def parar(self) -> None:
        self._parada.set()
        self._despertar.set()
        if self._hilo is not None:
            self._hilo.join(timeout=5)

    def _bucle(self) -> None:
        while not self._parada.is_set():
            self._despertar.wait(timeout=0.5)
            self._despertar.clear()
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — el hilo no puede morir
                logger.exception("secretaria: fallo en el narrador")

    # --- estado ---------------------------------------------------------------

    def tick(self) -> None:
        while self._cola:
            self._aplicar(*self._cola.popleft())
        ahora = self.reloj()
        for clave in list(self._turnos):
            if self._atender(self._turnos[clave], ahora):
                del self._turnos[clave]

    def _aplicar(self, que: str, clave: str, cuando: float, datos: tuple) -> None:
        if que == "abrir":
            for otro in self._turnos.values():
                if otro.cerrado is None:
                    otro.cerrado = cuando
            self._turnos.setdefault(clave, _Turno(cuando, cuando))
            return
        turno = self._turnos.get(clave)
        if turno is None or turno.cerrado is not None:
            return
        turno.actividad = cuando
        if que == "cerrar":
            turno.cerrado = cuando
        elif que == "empezar":
            paso, frase = datos
            turno.pasos.setdefault(str(paso) or f"p{len(turno.pasos)}", _Paso(frase, cuando))
        elif que == "acabar":
            paso, frase, duracion_ms, error = datos
            actual = turno.pasos.get(str(paso)) if paso else None
            if actual is None:
                actual = turno.pasos.setdefault(str(paso) or f"p{len(turno.pasos)}",
                                                _Paso(frase, cuando))
            try:
                actual.segundos = float(duracion_ms) / 1000.0
            except (TypeError, ValueError):
                actual.segundos = max(0.0, cuando - actual.empezado)
            actual.error = str(error) if error else None
        elif que == "modelo":
            nombre, uso, segundos = datos
            if nombre and nombre not in turno.modelos:
                turno.modelos.append(str(nombre))
            if isinstance(uso, dict):
                try:
                    turno.tokens += int(uso.get("total_tokens") or 0)
                except (TypeError, ValueError):
                    pass
            try:
                turno.segundos_modelo += float(segundos or 0)
            except (TypeError, ValueError):
                pass
        elif que == "reintento":
            turno.reintentos += 1

    def _pintar(self, turno: _Turno, ahora: float) -> tuple[str, str]:
        pasos = [(p.frase, p.segundos, p.error) for p in turno.pasos.values()]
        if turno.cerrado is None:
            return pintar(pasos, cerrado=False)
        return pintar(pasos, cerrado=True, total_s=turno.cerrado - turno.abierto,
                      cierre=_cierre(turno))

    def _atender(self, turno: _Turno, ahora: float) -> bool:
        """Hace la red que toque. Devuelve True si el turno ya no hace falta."""
        if turno.cerrado is None and ahora - turno.actividad > self.caducidad:
            turno.cerrado = ahora
        if turno.cerrado is not None:
            if turno.mensaje is None:
                return True
            html, plano = self._pintar(turno, ahora)
            turno.intentos_cierre += 1
            if self._editar(turno, html, plano):
                return True
            return turno.intentos_cierre >= _INTENTOS_CIERRE
        if not turno.pasos:
            return False
        html, plano = self._pintar(turno, ahora)
        if html == turno.mostrado:
            return False
        if turno.ultimo_envio is not None and ahora - turno.ultimo_envio < self.intervalo_edicion:
            return False
        turno.ultimo_envio = ahora
        if turno.mensaje is None:
            adoptado = None
            if self.adoptar is not None:
                try:
                    adoptado = self.adoptar()
                except Exception:  # noqa: BLE001 — sin acuse, mensaje propio
                    adoptado = None
            if adoptado is not None:
                turno.mensaje = int(adoptado)
                self._editar(turno, html, plano)
                return False
            try:
                turno.mensaje = self.api.enviar_estado(html, html=True)
            except Exception as exc:  # noqa: BLE001 — el turno sigue sin estado
                logger.warning("secretaria: no se pudo crear el rastro (%s)", type(exc).__name__)
                return False
            turno.mostrado = html
            # Telegram apaga «escribiendo…» al llegar un mensaje nuevo.
            self._escribiendo()
            return False
        self._editar(turno, html, plano)
        return False

    def _editar(self, turno: _Turno, html: str, plano: str) -> bool:
        from lasecre.render import es_error_de_formato

        try:
            self.api.editar_estado(turno.mensaje, html, html=True)
        except Exception as exc:  # noqa: BLE001
            if "not modified" in str(exc).lower():
                turno.mostrado = html
                return True
            if not es_error_de_formato(exc):
                logger.warning("secretaria: no se pudo editar el rastro (%s)",
                               type(exc).__name__)
                return False
            try:
                self.api.editar_estado(turno.mensaje, plano, html=False)
            except Exception as otra:  # noqa: BLE001
                logger.warning("secretaria: no se pudo editar el rastro (%s)",
                               type(otra).__name__)
                return False
        turno.mostrado = html
        return True

    def _escribiendo(self) -> None:
        escribir = getattr(self.api, "escribiendo", None)
        if escribir is None:
            return
        try:
            escribir()
        except Exception:  # noqa: BLE001 — sin «escribiendo…», igual
            pass


# Compatibilidad: `evals/estilo/muestra.py` (fase C, en paralelo) aún pinta las
# muestras con estos dos. Cuando pase a `pintar`, se quitan.
SIGO = "sigo con ello"


def _texto(lineas: list[str]) -> str:
    if not lineas:
        return ""
    return pintar([(f, None, None) for f in lineas], cerrado=False)[1]


def _cierre(turno: _Turno) -> str:
    """«gpt-6.2-sol · 9,1 s de modelo · 12.345 tokens · 1 reintento»."""
    if not turno.modelos and not turno.tokens:
        return ""
    reintentos = ("sin reintentos" if not turno.reintentos else "1 reintento"
                  if turno.reintentos == 1 else f"{turno.reintentos} reintentos")
    partes = [" + ".join(turno.modelos) or "modelo",
              f"{duracion(turno.segundos_modelo)} de modelo",
              f"{_miles(turno.tokens)} tokens", reintentos]
    return " · ".join(partes)
