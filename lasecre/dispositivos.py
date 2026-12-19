"""Los dispositivos emparejados con la instancia (contrato v1, §3).

Una **oferta** vale para un dispositivo, 10 minutos y un solo uso. Se canjea
con su código largo (32 bytes en base64url, el del enlace y el QR) o con el
corto (8 símbolos de Crockford base32, mostrados `XXXX-XXXX`). El canje da un
token de dispositivo (32 bytes en base64url) que la app manda como
`Authorization: Bearer`. Caduca a los 30 días sin uso; cada uso lo renueva,
pero se escribe como mucho una vez por hora.

Todo vive en `<raiz>/dispositivos.json` (0600). En disco solo van los SHA-256
de los códigos y de los tokens, nunca ellos. Las escrituras son atómicas y
van bajo cerrojo: el enlace atiende en varios hilos y `secre setup` ofrece
desde otro proceso.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from lasecre.util.fs import cerrojo, escribir_atomico

FICHERO = "dispositivos.json"
DURACION_OFERTA = timedelta(minutes=10)
CADUCIDAD = timedelta(days=30)
RENOVAR_CADA = timedelta(hours=1)
# Lo que se guarda de una oferta ya caducada o usada, para contestar 410 y no 401.
RECUERDO_OFERTA = timedelta(days=1)
# Crockford base32 sin I, L, O ni U.
ALFABETO = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# Lo que se suele teclear mal en el código corto (Crockford).
_EQUIVALENTES = str.maketrans({"O": "0", "I": "1", "L": "1"})
NOMBRE_MAX = 80


class CodigoDesconocido(Exception):
    """Ninguna oferta tiene ese código."""


class CodigoCaducado(Exception):
    """La oferta existe, pero caducó o ya se usó."""


@dataclass(frozen=True)
class Oferta:
    codigo_largo: str
    codigo_corto: str
    caduca: datetime


@dataclass(frozen=True)
class Dispositivo:
    id: str
    nombre: str
    plataforma: str
    creado: str
    ultimo_uso: str


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _iso(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat(timespec="seconds")


def _ahora(ahora: datetime | None) -> datetime:
    return ahora if ahora is not None else datetime.now(timezone.utc)


def _corto_normalizado(codigo: str) -> str | None:
    """El código corto sin guion ni espacios y en mayúsculas, o None si no lo es."""
    limpio = codigo.replace("-", "").replace(" ", "").upper().translate(_EQUIVALENTES)
    if len(limpio) == 8 and all(c in ALFABETO for c in limpio):
        return limpio
    return None


def _igual(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def enlace(url_base: str, codigo_largo: str) -> str:
    """`secre://emparejar?u=<url-base>&c=<código largo>`: lo que abre la app (y el QR)."""
    return f"secre://emparejar?u={quote(url_base, safe='')}&c={quote(codigo_largo, safe='')}"


class Dispositivos:
    def __init__(self, raiz: Path) -> None:
        self.ruta = Path(raiz) / FICHERO
        self._cerrojo = Path(raiz) / f".{FICHERO}.lock"

    # --- disco ---------------------------------------------------------------------

    def _leer(self) -> dict:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"ofertas": [], "dispositivos": []}
        return {"ofertas": list(datos.get("ofertas") or []),
                "dispositivos": list(datos.get("dispositivos") or [])}

    def _guardar(self, datos: dict, ahora: datetime) -> None:
        """Escribe sin lo que ya no sirve: ofertas viejas y dispositivos caducados."""
        datos["ofertas"] = [o for o in datos["ofertas"]
                            if datetime.fromisoformat(o["caduca"]) + RECUERDO_OFERTA > ahora]
        datos["dispositivos"] = [x for x in datos["dispositivos"] if not self._caducado(x, ahora)]
        escribir_atomico(self.ruta, json.dumps(datos, ensure_ascii=False, indent=1) + "\n",
                         modo=0o600)

    @staticmethod
    def _caducado(fila: dict, ahora: datetime) -> bool:
        return datetime.fromisoformat(fila["ultimo_uso"]) + CADUCIDAD < ahora

    @staticmethod
    def _dispositivo(fila: dict) -> Dispositivo:
        return Dispositivo(id=fila["id"], nombre=fila["nombre"], plataforma=fila["plataforma"],
                           creado=fila["creado"], ultimo_uso=fila["ultimo_uso"])

    # --- ofertas -------------------------------------------------------------------

    def ofrecer(self, nombre: str | None = None, ahora: datetime | None = None) -> Oferta:
        """Una oferta nueva: 10 minutos, un solo uso. `nombre`, el del dispositivo."""
        ahora = _ahora(ahora)
        largo = secrets.token_urlsafe(32)
        caduca = ahora + DURACION_OFERTA
        with cerrojo(self._cerrojo):
            datos = self._leer()
            vivos = {o["corto"] for o in datos["ofertas"]}
            while True:  # dos ofertas a la vez no comparten código corto
                corto = "".join(secrets.choice(ALFABETO) for _ in range(8))
                if _sha(corto) not in vivos:
                    break
            datos["ofertas"].append({"largo": _sha(largo), "corto": _sha(corto),
                                     "nombre": (nombre or "").strip()[:NOMBRE_MAX] or None,
                                     "caduca": _iso(caduca), "usada": False})
            self._guardar(datos, ahora)
        return Oferta(codigo_largo=largo, codigo_corto=f"{corto[:4]}-{corto[4:]}", caduca=caduca)

    def canjear(self, codigo: str, nombre: str, plataforma: str,
                ahora: datetime | None = None) -> tuple[str, Dispositivo]:
        """(token, dispositivo). Acepta el código largo o el corto. Si la oferta
        trae nombre, manda sobre el que manda la app."""
        ahora = _ahora(ahora)
        codigo = (codigo or "").strip()
        if not codigo:
            raise CodigoDesconocido
        corto = _corto_normalizado(codigo)
        buscado = _sha(corto if corto is not None else codigo)
        with cerrojo(self._cerrojo):
            datos = self._leer()
            oferta = None
            for candidata in datos["ofertas"]:  # sin cortar: el tiempo no dice cuál coincide
                clave = candidata["corto"] if corto is not None else candidata["largo"]
                if _igual(clave, buscado):
                    oferta = candidata
            if oferta is None:
                raise CodigoDesconocido
            if oferta["usada"] or datetime.fromisoformat(oferta["caduca"]) <= ahora:
                raise CodigoCaducado
            oferta["usada"] = True
            token = secrets.token_urlsafe(32)
            ids = {x["id"] for x in datos["dispositivos"]}
            while (id_ := f"d_{secrets.token_hex(4)}") in ids:
                pass
            momento = _iso(ahora)
            fila = {"id": id_,
                    "nombre": oferta.get("nombre") or (nombre or "").strip()[:NOMBRE_MAX]
                    or "Dispositivo",
                    "plataforma": (plataforma or "").strip()[:20] or "ios",
                    "creado": momento, "ultimo_uso": momento, "token": _sha(token)}
            datos["dispositivos"].append(fila)
            self._guardar(datos, ahora)
        return token, self._dispositivo(fila)

    # --- tokens --------------------------------------------------------------------

    def _buscar(self, datos: dict, token: str) -> dict | None:
        buscado = _sha(token)
        encontrado = None
        for fila in datos["dispositivos"]:
            if _igual(fila["token"], buscado):
                encontrado = fila
        return encontrado

    def validar(self, token: str, ahora: datetime | None = None) -> Dispositivo | None:
        """El dispositivo de `token`, o None. Renueva `ultimo_uso` (como mucho 1 vez/hora)."""
        if not token:
            return None
        ahora = _ahora(ahora)
        fila = self._buscar(self._leer(), token)
        if fila is None or self._caducado(fila, ahora):
            return None
        if datetime.fromisoformat(fila["ultimo_uso"]) + RENOVAR_CADA > ahora:
            return self._dispositivo(fila)
        with cerrojo(self._cerrojo):
            datos = self._leer()
            fila = self._buscar(datos, token)
            if fila is None or self._caducado(fila, ahora):  # revocado mientras tanto
                return None
            fila["ultimo_uso"] = _iso(ahora)
            self._guardar(datos, ahora)
        return self._dispositivo(fila)

    def lista(self, ahora: datetime | None = None) -> list[Dispositivo]:
        """Los emparejados que siguen valiendo, por orden de emparejamiento."""
        ahora = _ahora(ahora)
        return [self._dispositivo(x) for x in self._leer()["dispositivos"]
                if not self._caducado(x, ahora)]

    def revocar(self, id_: str, ahora: datetime | None = None) -> bool:
        """Quita el dispositivo: su token deja de valer al momento."""
        with cerrojo(self._cerrojo):
            datos = self._leer()
            quedan = [x for x in datos["dispositivos"] if x["id"] != id_]
            if len(quedan) == len(datos["dispositivos"]):
                return False
            datos["dispositivos"] = quedan
            self._guardar(datos, _ahora(ahora))
        return True

