"""El Chrome propio de la secre, por CDP (`scripts/secre-cdp.mjs`), sin SSH.

Una pestaña registrada por su id en la raíz de estado. Lo usan `web_*` (por
`PestanaCdp`), `pedir_dato` (rellenar un campo sin que el valor pase por el
modelo), los fotogramas de `tareas_navegador` y los módulos que navegan con
sus sesiones (cada uno con su subclase). Qué páginas se pueden
leer o enseñar lo decide quien lo usa, no esta clase.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PUENTE = Path(__file__).resolve().parents[1] / "scripts/secre-cdp.mjs"
# El registro de la pestaña de la secre en la raíz de estado.
REGISTRO_PESTANA = "chrome-secre-tab"

# Parámetros que llevan credenciales de sesión de vida corta: se quitan de
# cualquier URL que vuelva al modelo. También los de retos anti-bots
# (`__goaway_*`), que solo son ruido.
_SENSIBLES = frozenset({
    "authentication-token", "token", "access_token", "id_token", "sesskey",
    "ticket", "code", "samlresponse", "samlrequest", "session_state", "state",
})


class AccesoError(Exception):
    """El navegador no está o no hizo lo pedido. No cita scripts, salidas externas ni secretos."""


def redactar(url: str) -> str:
    """Quita de la query los parámetros que son credenciales de sesión."""
    try:
        partes = urlsplit(url)
        pares = parse_qsl(partes.query, keep_blank_values=True)
    except ValueError:
        return url
    limpios = [(k, v) for k, v in pares if k.lower() not in _SENSIBLES and not k.startswith("__goaway")]
    if len(limpios) == len(pares):
        return url
    return urlunsplit(partes._replace(query=urlencode(limpios)))


class ChromeLocal:
    nombre = "Chrome"

    def __init__(self, raiz=None, registro=REGISTRO_PESTANA, inicio="about:blank"):
        from lasecre.rutas import Rutas

        self.raiz = Path(raiz) if raiz else Rutas().raiz_estado
        self.registro = self.raiz / registro
        self.inicio = inicio
        self.tab = self.registro.read_text().strip() if self.registro.exists() else None

    def _llamar(self, action, timeout=60, **datos):
        fallo = False
        try:
            p = subprocess.run(['node', str(PUENTE)], input=json.dumps({'action':action,'tab':self.tab,**datos}), capture_output=True, text=True, timeout=timeout)
            fallo = p.returncode != 0
            resultado = json.loads(p.stdout) if not fallo else None
            fallo = fallo or not isinstance(resultado, dict)
        except (OSError, subprocess.SubprocessError, ValueError):
            fallo = True
        if fallo:
            raise AccesoError('El Chrome de la secre no está disponible')
        return resultado

    def abrir(self):
        r = self._llamar('abrir', url=self.inicio)
        self.tab = r['tab']
        self.raiz.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.registro, os.O_WRONLY|os.O_CREAT|os.O_TRUNC, 0o600)
        with os.fdopen(fd,'w') as f:f.write(self.tab)
        time.sleep(1)

    def js(self, javascript):
        return self._llamar('js', javascript=javascript)

    def _en_pestana(self, action, **datos):
        """Usa la pestaña registrada; si no existe o se cerró, abre una y reintenta."""
        if self.tab is None:
            self.abrir()
            return self._llamar(action, **datos)
        try:
            return self._llamar(action, **datos)
        except AccesoError:
            self.abrir()
            return self._llamar(action, **datos)

    def ir(self, url):
        # Navega con el UA sin «Headless» y espera a que acaben redirecciones y
        # retos anti-bots; no hace falta dormir después.
        self._en_pestana('navegar', url=url)

    def gesto(self, action, **datos):
        """clic, clic_descarga, teclear o subir sobre el `[data-secre-ref]` marcado."""
        return self._llamar(action, timeout=120 if action == 'clic_descarga' else 60, **datos)

    def accionar(self, javascript):
        return self._llamar('navegar', javascript=javascript).get('resultado') or {}

    def descargar(self, url, permitidos):
        return self._en_pestana('descargar', timeout=120, url=url, permitidos=permitidos)

    def png(self):
        """Captura de la pestaña sin comprobar qué enseña: lo decide quien llama."""
        r = self._llamar('capturar')
        try:
            return base64.b64decode(r['png'],validate=True)
        except (KeyError,ValueError,TypeError):
            raise AccesoError('Chrome no devolvió una captura válida') from None

    def rellenar(self, selector, texto, enter=False):
        """Escribe `texto` en el campo `selector` de la pestaña, sin reabrirla.

        Para `pedir_dato`: el valor viaja por stdin al puente y entra con
        `Input.insertText`, nunca dentro del JavaScript que se evalúa.
        """
        if self.tab is None:
            return {'ok': False, 'estado': 'sin_pestana'}
        return self._llamar('rellenar', selector=selector, texto=texto, enter=bool(enter))

    def tiene_campo(self, selector):
        """¿La pestaña tiene un elemento `selector` (también en shadow roots)?"""
        if self.tab is None:
            return False
        buscar = ('(s=>{const rs=[document];for(let i=0;i<rs.length;i++){const e=rs[i].querySelector(s);'
                  'if(e)return e;for(const x of rs[i].querySelectorAll("*"))if(x.shadowRoot)'
                  'rs.push(x.shadowRoot)}return null})(' + json.dumps(str(selector)) + ')')
        try:
            r = self._llamar('js', javascript='JSON.stringify({ok:!!' + buscar + '})')
        except AccesoError:
            return False
        return bool(r.get('ok'))
