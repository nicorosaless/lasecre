"""Avisos por APNs a la app propia (`ios/Avisos`), cifrados de punta a punta.

El contrato con la app está en `docs/plan-avisos-app/contrato-apns.md`; aquí
va la mitad de la caja que no necesita nada fuera de la biblioteca estándar:

- el **emparejamiento** (`avisos-clave`, `0600`): la `clave` AES-256-GCM y el
  `token` con el que la app firma sus peticiones, y el enlace
  `secreavisos://emparejar?…` que la secre manda por Telegram;
- el **registro de dispositivos** (`dispositivos-avisos.json`), uno por token
  APNs, que se quita solo cuando APNs dice que ya no existe (410);
- el **texto en claro** y la notificación que lo envuelve, sacados del mismo
  push de Bark (`lasecre.pushes.push`) sin su línea de enlaces «Abrir en
  …» · «Hablar con la secre», recortados para que lo cifrado quepa en los
  4096 bytes de APNs;
- el push de fondo que **borra** un aviso resuelto.

Cifrar (AES-GCM) y firmar el JWT (ES256) piden `cryptography`, que trae el
venv de la secre (el de Hermes que monta el instalador) pero no el dominio. Por
eso el `EmisorScript` por defecto ejecuta `scripts/secre-apns-enviar.py` con el
python de ese venv (`SECRE_HERMES` o el que está corriendo) y le pasa todo por
stdin, nunca en argv. El `Emisor` se inyecta: los tests no tocan la red.

Ningún error lleva la clave, el token, el JWT ni el texto del aviso.
"""

from __future__ import annotations

import base64
import hmac
import json
import math
import os
import re
import secrets
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from lasecre.util.fs import cerrojo, escribir_atomico

NARU = "com.nicorosales.naru"
NARU_TIME_SENSITIVE = "202612121144"
TOPIC = "com.nicorosales.secreavisos"
ESQUEMA = "secreavisos"
AAD = b"secreavisos/1"
VERSION = 1
TOPE = 4096
# nonce (12) ‖ cifrado ‖ etiqueta (16): lo que añade AES-GCM al texto en claro.
_SOBRE_GCM = 12 + 16
ENTORNOS = ("produccion", "sandbox")
AGRUPAR = ("todo", "grupo")
# Lo que significa que el token ya no vale y el dispositivo se quita.
CADUCADO = ("Unregistered",)
FICHERO_DISPOSITIVOS = "dispositivos-avisos.json"
_APNS_HEX = re.compile(r"\A[0-9a-fA-F]{32,200}\Z")

# `level` de Bark → (`interruption-level`, `sound`, `relevance-score`, urgencia).
URGENCIAS = {
    "passive": ("passive", None, 0.2, "baja"),
    "active": ("active", "default", 0.5, "normal"),
    "timeSensitive": ("time-sensitive", "default", 0.8, "alta"),
    "critical": ("time-sensitive", "critica.caf", 1.0, "critica"),
}
ALERTA = {"title": "Avisos", "body": "Aviso nuevo"}


class ApnsError(RuntimeError):
    """El aviso no salió por APNs. Sin secretos ni texto del aviso."""


# --- emparejamiento ------------------------------------------------------------------


def _casa() -> Path:
    from lasecre.bark import casa

    return casa()


def ruta_clave() -> Path:
    """`$SECRETARIA_AVISOS_CLAVE` o `avisos-clave` en la config de la instancia
    (`~/.config/<perfil>`; `secretaria-upc` sin `SECRE_PERFIL`)."""
    from lasecre.rutas import raiz_config_instancia

    propia = os.environ.get("SECRETARIA_AVISOS_CLAVE")
    return Path(propia) if propia else raiz_config_instancia(_casa()) / "avisos-clave"


def b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode("ascii")


def de_b64url(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


@dataclass(frozen=True)
class Emparejamiento:
    clave: bytes
    token: str

    def __repr__(self) -> str:  # nunca la clave ni el token en un log
        return "Emparejamiento(…)"

    def como_json(self) -> str:
        return json.dumps({"clave": b64url(self.clave), "token": self.token})


def clave_naru(emp: Emparejamiento, dispositivo: str) -> bytes:
    """Subclave por instalación. El móvil nunca recibe la clave de Avisos."""
    return hmac.digest(emp.clave, ("naru/1/" + dispositivo).encode(), "sha256")


def leer_emparejamiento(ruta: Path | None = None) -> Emparejamiento | None:
    """El emparejamiento guardado, o None si no hay o no vale."""
    try:
        datos = json.loads(Path(ruta or ruta_clave()).read_text(encoding="utf-8"))
        clave = de_b64url(str(datos["clave"]))
        token = str(datos["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if len(clave) != 32 or len(token) < 32:
        return None
    return Emparejamiento(clave, token)


def emparejamiento(ruta: Path | None = None) -> Emparejamiento:
    """El emparejamiento; si no existe, lo crea (`0600`, sin pisar uno que
    otro proceso cree a la vez)."""
    ruta = Path(ruta or ruta_clave())
    previo = leer_emparejamiento(ruta)
    if previo is not None:
        return previo
    nuevo = Emparejamiento(secrets.token_bytes(32), b64url(secrets.token_bytes(32)))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f".{ruta.name}.{os.getpid()}.{secrets.token_hex(4)}")
    descriptor = os.open(temporal, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as fichero:
            fichero.write(nuevo.como_json())
        if ruta.exists():  # uno roto: se sustituye
            os.replace(temporal, ruta)
        else:
            try:
                os.link(temporal, ruta)
            except FileExistsError:
                pass  # otro proceso ganó: vale el suyo
    finally:
        temporal.unlink(missing_ok=True)
    return leer_emparejamiento(ruta) or nuevo


def rotar_emparejamiento(ruta: Path | None = None) -> Emparejamiento:
    """Clave y token nuevos (`0600`), pisando los de antes. La app tiene que
    volver a emparejarse: con los viejos ni descifra ni la caja la acepta."""
    ruta = Path(ruta or ruta_clave())
    nuevo = Emparejamiento(secrets.token_bytes(32), b64url(secrets.token_bytes(32)))
    escribir_atomico(ruta, nuevo.como_json())
    return nuevo


def _url_instancia() -> str:
    from lasecre.instancia import url_publica
    from lasecre.rutas import raiz_del_entorno

    return url_publica(raiz_del_entorno())


def enlace_emparejar(emp: Emparejamiento, base: str = "") -> str:
    """`secreavisos://emparejar?clave=…&token=…&base=…` para mandar por Telegram."""
    base = (base or os.environ.get("SECRETARIA_PAGINAS_URL") or _url_instancia()).rstrip("/")
    return (f"{ESQUEMA}://emparejar?clave={b64url(emp.clave)}&token={quote(emp.token, safe='')}"
            f"&base={quote(base, safe='')}")


# --- dispositivos --------------------------------------------------------------------


def ruta_dispositivos(raiz: Path | str | None = None) -> Path:
    from lasecre.eventos import raiz_por_defecto

    return Path(raiz or raiz_por_defecto()) / FICHERO_DISPOSITIVOS


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _iso(cuando: datetime) -> str:
    return cuando.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class Dispositivos:
    """`dispositivos-avisos.json`: `{"dispositivos": {<token hex>: {…}}}`."""

    def __init__(self, raiz: Path | str | None = None, ruta: Path | None = None) -> None:
        self.ruta = Path(ruta) if ruta else ruta_dispositivos(raiz)

    def todos(self) -> dict[str, dict]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        crudos = datos.get("dispositivos") if isinstance(datos, dict) else None
        if not isinstance(crudos, dict):
            return {}
        return {k: v for k, v in crudos.items()
                if isinstance(v, dict) and _APNS_HEX.match(k) and v.get("entorno") in ENTORNOS}

    def destinos(self) -> dict[str, dict]:
        """No enviar a una instalación revocada o caducada, ni tras un fallo de lectura."""
        from lasecre.dispositivos import Dispositivos as Sesiones
        todos = self.todos()
        if not any(d.get("app") == NARU for d in todos.values()):
            return todos
        try:
            vivos = {d.id for d in Sesiones(self.ruta.parent).lista()}
        except (OSError, ValueError, KeyError, TypeError):
            vivos = set()
        return {k: v for k, v in todos.items() if v.get("app") != NARU or v.get("dispositivo") in vivos}

    def _cerrojo(self):
        """Un cerrojo entre procesos para leer, cambiar y escribir (como `avisos._bloqueo`)."""
        return cerrojo(self.ruta.with_suffix(".lock"))

    def _guardar(self, dispositivos: dict[str, dict]) -> None:
        escribir_atomico(self.ruta, json.dumps({"dispositivos": dispositivos},
                                               ensure_ascii=False, indent=1))

    def registrar(self, apns: str, entorno: str, nombre: str = "", app: str = "",
                  version: str = "", ahora: datetime | None = None, *, dispositivo: str = "") -> dict:
        """Da de alta o actualiza (`visto`) un dispositivo. `ValueError` si no vale."""
        apns = str(apns or "").strip().lower()
        if not _APNS_HEX.match(apns):
            raise ValueError("«apns» tiene que ser el token del dispositivo en hexadecimal")
        if entorno not in ENTORNOS:
            raise ValueError(f"«entorno» es {' o '.join(ENTORNOS)}")
        cuando = _iso(ahora or _ahora())
        with self._cerrojo():
            dispositivos = self.todos()
            previo = dispositivos.get(apns) or {}
            registro = {"entorno": entorno, "nombre": str(nombre or "")[:80],
                        "app": str(app or "")[:120], "version": str(version or "")[:40],
                        "alta": previo.get("alta") or cuando, "visto": cuando}
            if app == NARU:
                if not dispositivo:
                    raise ValueError("La secre necesita un dispositivo emparejado")
                registro["dispositivo"] = dispositivo
                dispositivos = {k: v for k, v in dispositivos.items() if v.get("dispositivo") != dispositivo}
            dispositivos[apns] = registro
            self._guardar(dispositivos)
        return registro

    def desvincular(self, dispositivo: str) -> None:
        if not dispositivo:
            return
        with self._cerrojo():
            todos = self.todos()
            quedan = {k: v for k, v in todos.items() if v.get("dispositivo") != dispositivo}
            if quedan != todos:
                self._guardar(quedan)

    def quitar(self, apns: str) -> bool:
        with self._cerrojo():
            dispositivos = self.todos()
            if dispositivos.pop(str(apns).lower(), None) is None:
                return False
            self._guardar(dispositivos)
        return True


# --- la notificación -----------------------------------------------------------------


def hilo(grupo: str, agrupar: str = "todo") -> str:
    """`thread-id`: «secre» para todos o «secre.<grupo>» con `agrupar = "grupo"`."""
    return f"secre.{grupo}" if agrupar == "grupo" and grupo else "secre"


def texto_claro(push: Mapping, *, fuente: Mapping | None = None,
                ahora: datetime | None = None) -> dict:
    """Lo que va cifrado, del push de Bark (`pushes.push`). Sin recortar.
    `cuerpo` es su `markdown` sin la línea de enlaces de Bark
    (`pushes.sin_enlaces`); si no queda nada, el título."""
    from lasecre import pushes

    nivel = str(push.get("level") or "active")
    grupo = str(push.get("group") or "")
    titulo = str(push.get("title") or "")
    cuerpo = pushes.sin_enlaces(str(push.get("markdown") or push.get("body") or ""))
    return {
        "v": VERSION, "id": str(push.get("aviso") or ""), "colapso": str(push.get("id") or ""),
        "grupo": grupo, "nombre_grupo": pushes.SUBTITULOS.get(grupo, grupo),
        "titulo": titulo, "subtitulo": str(push.get("subtitle") or ""),
        "cuerpo": cuerpo or pushes.escapar(titulo),
        "urgencia": URGENCIAS.get(nivel, URGENCIAS["active"])[3],
        "url": str(push.get("url") or ""), "fuente": dict(fuente) if fuente else None,
        "copiar": str(push["copy"]) if push.get("copy") else None, "truncado": False,
        "ts": _iso(ahora or _ahora()),
    }


def serializar(datos: Mapping) -> str:
    """Cómo se pasa a JSON todo lo que sale (lo usa también el script)."""
    return json.dumps(datos, ensure_ascii=False, separators=(",", ":"))


def cuerpo_alerta(push: Mapping, agrupar: str = "todo") -> dict:
    """La notificación sin `e` (la pone el script al cifrar)."""
    interrupcion, sonido, relevancia, _ = URGENCIAS.get(str(push.get("level") or "active"),
                                                         URGENCIAS["active"])
    aps: dict = {"alert": dict(ALERTA), "mutable-content": 1,
                 "thread-id": hilo(str(push.get("group") or ""), agrupar), "category": "aviso",
                 "interruption-level": interrupcion}
    if sonido:
        aps["sound"] = sonido
    aps["relevance-score"] = relevancia
    return {"aps": aps, "v": VERSION}


def largo_cifrado(claro: str) -> int:
    """Largo de `e`: base64 de nonce ‖ cifrado ‖ etiqueta."""
    return 4 * math.ceil((len(claro.encode("utf-8")) + _SOBRE_GCM) / 3)


def tamano(cuerpo: Mapping, claro: str) -> int:
    """Bytes de la notificación final, sin cifrar de verdad."""
    return len(serializar({**cuerpo, "e": "x" * largo_cifrado(claro)}).encode("utf-8"))


def _recortar(texto: str, caracteres: int) -> str:
    if caracteres >= len(texto):
        return texto
    corte = texto[:caracteres]
    espacio = max(corte.rfind(" "), corte.rfind("\n"))
    if espacio > 0:
        corte = corte[:espacio]
    return corte.rstrip() + "…"


def ajustar(claro: dict, cuerpo: Mapping, tope: int = TOPE) -> str:
    """El texto en claro serializado, con `cuerpo` recortado por una palabra
    y `truncado: true` si lo cifrado no cabe en `tope`. `ApnsError` si ni
    vacío cabe."""
    texto = serializar(claro)
    if tamano(cuerpo, texto) <= tope:
        return texto
    original = claro["cuerpo"]
    bajo, alto, mejor = 0, len(original), None
    while bajo <= alto:
        medio = (bajo + alto) // 2
        candidato = serializar({**claro, "cuerpo": _recortar(original, medio), "truncado": True})
        if tamano(cuerpo, candidato) <= tope:
            mejor, bajo = candidato, medio + 1
        else:
            alto = medio - 1
    if mejor is None:
        raise ApnsError("el aviso no cabe en una notificación ni sin cuerpo")
    return mejor


def cabeceras_alerta(push: Mapping, ahora: datetime | None = None) -> dict[str, str]:
    cabeceras = {"apns-topic": TOPIC, "apns-push-type": "alert",
                 "apns-priority": "5" if push.get("level") == "passive" else "10"}
    colapso = str(push.get("id") or "")
    if colapso:
        if len(colapso.encode("utf-8")) > 64:
            raise ApnsError("el id del aviso pasa de 64 bytes")
        cabeceras["apns-collapse-id"] = colapso
    ttl = push.get("ttl")
    if isinstance(ttl, int) and not isinstance(ttl, bool) and ttl > 0:
        cabeceras["apns-expiration"] = str(int((ahora or _ahora()).timestamp()) + ttl)
    return cabeceras


def envio_alerta(push: Mapping, *, agrupar: str = "todo", fuente: Mapping | None = None,
                 ahora: datetime | None = None) -> dict:
    """Lo que el emisor manda a cada dispositivo: cabeceras, cuerpo sin `e` y
    `claro` (texto serializado que el emisor cifra y pone en `e`)."""
    ahora = ahora or _ahora()
    cuerpo = cuerpo_alerta(push, agrupar)
    claro = ajustar(texto_claro(push, fuente=fuente, ahora=ahora), cuerpo)
    return {"cabeceras": cabeceras_alerta(push, ahora), "cuerpo": cuerpo, "claro": claro}


def envio_borrar(colapsos: list[str]) -> dict:
    """El push de fondo que quita de la pantalla los avisos `colapsos`."""
    return {"cabeceras": {"apns-topic": TOPIC, "apns-push-type": "background",
                          "apns-priority": "5"},
            "cuerpo": {"aps": {"content-available": 1}, "v": VERSION,
                       "borrar": [str(c) for c in colapsos]},
            "claro": None}


# --- el emisor -----------------------------------------------------------------------


class Emisor(Protocol):
    def enviar(self, clave: bytes, envios: list[dict]) -> list[dict]:
        """`envios`: `{"apns", "entorno", "cabeceras", "cuerpo", "claro"}`.
        Devuelve uno por envío: `{"apns", "estado": int, "razon": str}`."""
        ...


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "secre-apns-enviar.py"


def python_propio(env: Mapping | None = None) -> Path:
    """El python del venv de la secre: `$SECRE_HERMES/bin/python` si la unidad lo fija y
    existe; si no, el que corre este proceso (las unidades arrancan con ese venv)."""
    env = os.environ if env is None else env
    venv = (env.get("SECRE_HERMES") or "").strip()
    if venv and (Path(venv) / "bin" / "python").exists():
        return Path(venv) / "bin" / "python"
    return Path(sys.executable)


class EmisorScript:
    """`scripts/secre-apns-enviar.py` con el python del venv (`cryptography`).
    Todo va por stdin en JSON; el resultado vuelve por stdout. Con `raiz`, el
    script toma la clave, el kid y el equipo de esa instancia (`clave_apns`)."""

    def __init__(self, python: Path | str | None = None, script: Path | str | None = None,
                 timeout: float = 90, raiz: Path | str | None = None) -> None:
        self.python = Path(python) if python else python_propio()
        self.script = Path(script or SCRIPT)
        self.timeout = timeout
        self.raiz = raiz

    def enviar(self, clave: bytes, envios: list[dict]) -> list[dict]:
        datos = {"clave": b64url(clave), "envios": envios}
        if self.raiz is not None:
            datos["raiz"] = str(self.raiz)
        entrada = json.dumps(datos)
        try:
            proceso = subprocess.run([str(self.python), str(self.script)], input=entrada,
                                     capture_output=True, text=True, timeout=self.timeout,
                                     check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ApnsError(f"no pude lanzar el envío a APNs ({type(error).__name__})") from None
        try:
            salida = json.loads(proceso.stdout or "{}")
        except ValueError:
            salida = {}
        if proceso.returncode != 0 or not isinstance(salida.get("resultados"), list):
            motivo = str(salida.get("error") or f"salió con {proceso.returncode}")[:200]
            raise ApnsError(f"el envío a APNs falló: {motivo}")
        return salida["resultados"]


def mandar(envio: dict, *, emisor: Emisor, emp: Emparejamiento,
           dispositivos: Dispositivos, solo_naru: bool = False,
           solo_dispositivo: str | None = None) -> list[dict]:
    """Manda `envio` a todos los dispositivos y quita los que APNs da por
    muertos. Devuelve los resultados."""
    todos = dispositivos.destinos()
    if solo_dispositivo is not None:
        # Una prueba del iPhone debe fallar si solo la recibe otro dispositivo o Avisos.
        todos = {k: v for k, v in todos.items()
                 if v.get("app") == NARU and v.get("dispositivo") == solo_dispositivo}
    if not todos:
        return []
    # Cada instalación de Naru tiene su propia clave. Avisos queda de
    # respaldo y también recibe retiradas de notificaciones antiguas.
    resultados = []
    anteriores = []
    urgente = envio["cuerpo"]["aps"].get("interruption-level") == "time-sensitive"
    cubierto = False
    for token, datos in todos.items():
        paquete = {"apns": token, "entorno": datos["entorno"], **envio}
        if datos.get("app") != NARU:
            if not solo_naru:
                anteriores.append(paquete)
            continue
        if not datos.get("dispositivo"):
            continue
        paquete["cabeceras"] = {**envio["cabeceras"], "apns-topic": NARU}
        # Las respuestas y tareas se abren en su propia superficie, sin acciones de aviso.
        aps = dict(envio["cuerpo"]["aps"])
        if envio.get("claro"):
            aps["alert"] = {**ALERTA, "title": "La secre"}
            if json.loads(envio["claro"]).get("grupo") == "chat":
                aps.pop("category", None)
        paquete["cuerpo"] = {**envio["cuerpo"], "aps": aps}
        try:
            respuesta = emisor.enviar(clave_naru(emp, datos["dispositivo"]), [paquete])
            resultados.extend(respuesta)
            # Un 200 de una build antigua no garantiza el nivel Time Sensitive.
            version = str(datos.get("version") or "")
            if not urgente or (re.fullmatch(r"[0-9]{12}", version) and version >= NARU_TIME_SENSITIVE):
                cubierto |= any(isinstance(r, dict) and r.get("estado") == 200 for r in respuesta)
        except ApnsError:
            if not any(d.get("app") != NARU for d in todos.values()):
                raise
    if anteriores and (envio.get("claro") is None or not cubierto):
        resultados.extend(emisor.enviar(emp.clave, anteriores))
    for resultado in resultados:
        if not isinstance(resultado, dict):
            continue
        if resultado.get("estado") == 410 or resultado.get("razon") in CADUCADO:
            dispositivos.quitar(str(resultado.get("apns") or ""))
    return resultados


def activo_naru(raiz: Path) -> bool:
    return any(d.get("app") == NARU for d in Dispositivos(raiz).destinos().values())


def avisar_naru(raiz: Path, destino: str, titulo: str, clave: str, silencioso=False) -> bool:
    """Una señal genérica. Ni el contenido de una decisión ni datos privados salen en ella."""
    try:
        emp = leer_emparejamiento()
        if emp is None or not activo_naru(raiz):
            return False
        import hashlib
        envio = envio_alerta({"title": titulo, "group": "chat", "aviso": destino,
                              "level": "passive" if silencioso else "active",
                              "id": hashlib.sha256(clave.encode()).hexdigest()[:32]})
        resultados = mandar(envio, emisor=EmisorScript(timeout=8, raiz=raiz), emp=emp, dispositivos=Dispositivos(raiz),
                            solo_naru=True)
        return any(r.get("estado") == 200 for r in resultados)
    except (OSError, ValueError, ApnsError):
        return False


__all__ = ["AAD", "ALERTA", "ApnsError", "Dispositivos", "Emisor", "EmisorScript",
           "Emparejamiento", "ENTORNOS", "TOPE", "TOPIC", "URGENCIAS", "ajustar", "b64url",
           "cabeceras_alerta", "cuerpo_alerta", "de_b64url", "emparejamiento",
           "enlace_emparejar", "envio_alerta", "envio_borrar", "hilo", "largo_cifrado",
           "leer_emparejamiento", "mandar", "rotar_emparejamiento", "ruta_clave", "ruta_dispositivos", "serializar",
           "tamano", "texto_claro"]
