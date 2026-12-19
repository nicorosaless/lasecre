"""Búsqueda web de la secre con la herramienta `web_search` de OpenAI.

Hermes solo expone `web_search` y `web_extract` cuando hay un backend
configurado (Tavily, Exa, Firecrawl...). El perfil no tenía ninguno, así que
la secre raspaba Bing y DuckDuckGo con `requests` desde la terminal y se
topaba con captchas. Las cuentas de ChatGPT que ya pasan por CLIProxyAPI
traen la búsqueda nativa de la API Responses: aquí se le pide al modelo que
busque y devuelva los resultados en JSON con la forma que espera Hermes.

`extraer` no pasa por el modelo: descarga la página y la deja en texto.

Sin Hermes y sin dependencias: el adaptador está en `plugin/lasecre`.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from typing import Callable

from lasecre.util.http import abrir

MODELO = "gpt-6.1-terra"
ESFUERZO = "low"
TIEMPO = 120.0
MAX_TEXTO = 60_000

Post = Callable[[str, dict, dict, float], dict]

_JSON = re.compile(r"\{[\s\S]*\}")


def peticion(consulta: str, limite: int, modelo: str = MODELO,
             esfuerzo: str = ESFUERZO) -> dict:
    """Cuerpo para `POST /v1/responses` con la búsqueda nativa activada."""
    instrucciones = (
        "Usa la herramienta web_search para buscar la consulta de abajo. "
        "Abre las páginas que hagan falta para confirmar datos concretos "
        "(fechas, plazos, precios, enlaces de inscripción). Responde SOLO con "
        "un objeto JSON, sin texto alrededor ni bloques de código, con esta "
        'forma: {"results": [{"title": "...", "url": "https://...", '
        '"description": "..."}]}. En description pon en una o tres frases lo '
        "que dice esa página sobre la consulta, con los datos concretos que "
        f"hayas leído; no inventes nada. Como mucho {limite} resultados, del "
        'más útil al menos útil. Si no encuentras nada, {"results": []}.\n\n'
        f"Consulta: {consulta}"
    )
    return {
        "model": modelo,
        "input": [{"role": "user", "content": instrucciones}],
        "tools": [{"type": "web_search"}],
        "reasoning": {"effort": esfuerzo},
        "stream": False,
        "store": False,
    }


def _textos_y_citas(respuesta: dict) -> tuple[list[str], list[dict]]:
    textos: list[str] = []
    citas: list[dict] = []
    for item in respuesta.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for trozo in item.get("content") or []:
            if not isinstance(trozo, dict) or trozo.get("type") != "output_text":
                continue
            if isinstance(trozo.get("text"), str):
                textos.append(trozo["text"])
            citas.extend(a for a in trozo.get("annotations") or []
                         if isinstance(a, dict) and a.get("type") == "url_citation")
    return textos, citas


def _limpiar_url(url: str) -> str:
    """Quita el `utm_source=openai` que añade la búsqueda nativa."""
    url = re.sub(r"([?&])utm_source=openai(&|$)", lambda m: m.group(1) if m.group(2) else "", url)
    return url.rstrip("?&")


def _desde_json(texto: str, limite: int) -> list[dict] | None:
    candidatos = [texto.strip()]
    if m := _JSON.search(texto):
        candidatos.append(m.group(0))
    for candidato in candidatos:
        try:
            datos = json.loads(candidato)
        except (ValueError, TypeError):
            continue
        if not isinstance(datos, dict) or not isinstance(datos.get("results"), list):
            continue
        filas = []
        for r in datos["results"]:
            if not isinstance(r, dict):
                continue
            url = str(r.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            filas.append({
                "title": str(r.get("title") or "").strip(),
                "url": _limpiar_url(url),
                "description": str(r.get("description") or "").strip(),
                "position": len(filas) + 1,
            })
            if len(filas) >= limite:
                break
        return filas
    return None


def _desde_citas(citas: list[dict], texto: str, limite: int) -> list[dict]:
    filas: list[dict] = []
    vistas: set[str] = set()
    for cita in citas:
        url = _limpiar_url(str(cita.get("url") or ""))
        if not url or url in vistas:
            continue
        vistas.add(url)
        inicio, fin = cita.get("start_index"), cita.get("end_index")
        trozo = ""
        if isinstance(inicio, int) and isinstance(fin, int):
            trozo = texto[max(0, inicio - 300):inicio].strip()
        filas.append({"title": str(cita.get("title") or url), "url": url,
                      "description": trozo, "position": len(filas) + 1})
        if len(filas) >= limite:
            break
    return filas


def resultados(respuesta: dict, limite: int) -> list[dict]:
    """Filas `{title, url, description, position}` de una respuesta Responses."""
    textos, citas = _textos_y_citas(respuesta)
    for texto in textos:
        filas = _desde_json(texto, limite)
        if filas is not None:
            return filas
    return _desde_citas(citas, "\n".join(textos), limite)


def _post_urllib(url: str, cabeceras: dict, cuerpo: dict, tiempo: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(cuerpo).encode(),
                                 headers=cabeceras, method="POST")
    return json.loads(abrir(req, timeout=tiempo).cuerpo.decode())


def buscar(consulta: str, limite: int, *, base: str, clave: str,
           modelo: str = MODELO, esfuerzo: str = ESFUERZO,
           tiempo: float = TIEMPO, post: Post = _post_urllib) -> dict:
    """Busca en internet. Devuelve el contrato de los proveedores de Hermes."""
    if not clave:
        return {"success": False,
                "error": "Falta CLIPROXY_API_KEY en el .env del perfil."}
    try:
        limite = max(1, min(int(limite), 20))
    except (TypeError, ValueError):
        limite = 5
    cabeceras = {"Authorization": f"Bearer {clave}",
                 "Content-Type": "application/json"}
    try:
        datos = post(base.rstrip("/") + "/responses", cabeceras,
                     peticion(consulta, limite, modelo, esfuerzo), tiempo)
    except urllib.error.HTTPError as e:
        cuerpo = ""
        try:
            cuerpo = e.read().decode(errors="replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        return {"success": False,
                "error": f"La búsqueda por CLIProxyAPI dio HTTP {e.code}: {cuerpo}".rstrip()}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return {"success": False, "error": f"No se pudo buscar por CLIProxyAPI: {e}"}
    if isinstance(datos.get("error"), dict):
        error = datos["error"].get("message") or datos["error"].get("code")
        return {"success": False, "error": f"La búsqueda falló: {error}"}
    return {"success": True, "data": {"web": resultados(datos, limite)}}


class _Texto(HTMLParser):
    _OCULTOS = {"script", "style", "noscript", "svg", "template"}
    _BLOQUES = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5",
                "h6", "section", "article", "header", "footer", "table"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.titulo = ""
        self._oculto = 0
        self._en_titulo = False

    def handle_starttag(self, tag, attrs):
        if tag in self._OCULTOS:
            self._oculto += 1
        elif tag == "title":
            self._en_titulo = True
        elif tag in self._BLOQUES:
            self.partes.append("\n")

    def handle_endtag(self, tag):
        if tag in self._OCULTOS and self._oculto:
            self._oculto -= 1
        elif tag == "title":
            self._en_titulo = False
        elif tag in self._BLOQUES:
            self.partes.append("\n")

    def handle_data(self, data):
        if self._en_titulo:
            self.titulo += data
        elif not self._oculto:
            self.partes.append(data)


def html_a_texto(html: str) -> tuple[str, str]:
    """(título, texto) de una página HTML, sin scripts ni estilos."""
    p = _Texto()
    p.feed(html)
    texto = "".join(p.partes)
    texto = re.sub(r"[ \t\r\f\v]+", " ", texto)
    texto = re.sub(r" *\n[ \n]*", "\n", texto).strip()
    return p.titulo.strip(), texto


Get = Callable[[str, float], tuple[str, str]]

_NAVEGADOR = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")


def _get_urllib(url: str, tiempo: float) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": _NAVEGADOR,
                                               "Accept-Language": "es,ca;q=0.8,en;q=0.6"})
    with urllib.request.urlopen(req, timeout=tiempo) as r:
        tipo = r.headers.get("Content-Type", "")
        crudo = r.read(5_000_000)
        juego = r.headers.get_content_charset() or "utf-8"
    return tipo, crudo.decode(juego, errors="replace")


def extraer(urls: list[str], *, tiempo: float = 30.0, get: Get = _get_urllib) -> list[dict]:
    """Texto de cada URL: la lista que espera `web_extract` de Hermes."""
    filas = []
    for url in urls:
        try:
            tipo, cuerpo = get(url, tiempo)
        except Exception as e:  # noqa: BLE001
            filas.append({"url": url, "title": "", "content": "", "raw_content": "",
                          "error": str(e), "metadata": {"sourceURL": url}})
            continue
        if "html" in tipo or cuerpo.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
            titulo, texto = html_a_texto(cuerpo)
        else:
            titulo, texto = "", cuerpo
        texto = texto[:MAX_TEXTO]
        filas.append({"url": url, "title": titulo, "content": texto,
                      "raw_content": texto,
                      "metadata": {"sourceURL": url, "title": titulo}})
    return filas
