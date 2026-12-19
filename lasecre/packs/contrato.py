"""Contrato v1 de los Automation Packs (docs/app-secre/automatizaciones-community.md).

Aquí vive lo que comparten el runtime, el gate y cada pack:

- `Manifest` y sus partes (`Permisos`, `Secreto`, `Frecuencia`, `ClaseEvento`,
  `VerificadorDeclarado`): el esquema de `manifest.toml` (§3). `Manifest.desde_dict`
  junta todos los errores en `ManifestInvalido.errores`.
- `ClienteRedRestringido`: lo único con red que ve un pack. Solo GET por
  `https` a los hosts exactos de `red_dominios`, que además tienen que resolver
  a IPs públicas (nada de SSRF a `127.0.0.1`, `169.254.169.254` o la LAN), y
  `llamar` solo con funciones de lectura (`*_get_*`). Lo demás lanza
  `PermisoDenegado` antes de salir.
- Los protocolos de §4: `Contexto`, `Pasada` (alias `ResultadoPoller`), `Poller`,
  `Evidencia`, `Veredicto` y `Verificador`.
- El puente con Q2 (`lasecre.enrutador`): `a_resultado_q2` y
  `como_verificador_q2` convierten un `Veredicto` en `ResultadoVerificacion` y
  un verificador de pack en uno que acepta `RegistroVerificadores`.
- `comprobar_evento`: si un `Evento` casa con una clase declarada en `[[emite]]`.

Solo biblioteca estándar; no importa Hermes.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import tomllib
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Literal, Mapping, Protocol, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lasecre import enrutador, eventos
from lasecre.util.lectura import es_funcion_de_lectura as es_lectura

CONTRATO = 1
CATEGORIAS = ("universidad", "correo", "agenda", "dev", "cuentas", "otros")
ORIGENES_SECRETO = ("pw", "cajita")
CAMPOS_SECRETO = ("password", "usuario", "otp")
RESULTADOS = ("hecho", "pendiente", "desconocido")
MAX_NOMBRE = 40
MAX_DESCRIPCION = 140

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_AUTOR = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_SPDX = re.compile(r"^[A-Za-z0-9.+\-]+(?: (?:AND|OR|WITH) [A-Za-z0-9.+\-]+)*$")
_HOST = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_NOMBRE_SECRETO = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_CLASE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_DURACION = re.compile(r"^(\d+)(m|h|d)$")
_VENTANA = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")
_HUECO = re.compile(r"\{[a-z_]+\}")
_SEGUNDOS = {"m": 60, "h": 3600, "d": 86400}
_RANGO_URGENCIA = {u: i for i, u in enumerate(eventos.URGENCIAS)}


class ManifestInvalido(ValueError):
    """El manifiesto no cumple el esquema. `errores` los trae todos, uno por línea."""

    def __init__(self, errores: Sequence[str]) -> None:
        self.errores = list(errores)
        super().__init__("; ".join(self.errores))


class PermisoDenegado(Exception):
    """El pack pidió algo que su manifiesto no le da. No salió nada a la red."""


class SinSesion(Exception):
    """La fuente no tiene sesión o token válido. El pack no intenta entrar."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


# --- el manifiesto ------------------------------------------------------------------------


@dataclass(frozen=True)
class InfoPack:
    slug: str
    nombre: str
    version: str
    autor: str
    licencia: str
    descripcion: str
    categoria: str


@dataclass(frozen=True)
class Permisos:
    solo_lectura_api: bool
    sin_login: bool
    red_dominios: tuple[str, ...]
    datos_que_lee: tuple[str, ...]
    escritura: tuple[str, ...] = ()
    datos_que_no_lee: tuple[str, ...] = ()

    def como_dict(self) -> dict:
        return {"solo_lectura_api": self.solo_lectura_api, "sin_login": self.sin_login,
                "red_dominios": list(self.red_dominios), "escritura": list(self.escritura),
                "datos_que_lee": list(self.datos_que_lee),
                "datos_que_no_lee": list(self.datos_que_no_lee)}


@dataclass(frozen=True)
class Secreto:
    nombre: str
    origen: str
    entrada_pw: str
    campo: str
    para: str
    rota: bool = False


@dataclass(frozen=True)
class Frecuencia:
    cada: str
    ventana: str
    zona: str
    minimo: str


@dataclass(frozen=True)
class ClaseEvento:
    clase: str
    grupo: str
    clave: str
    urgencia_max: str
    con_plazo: bool
    cierra: bool
    live_activity: bool

    def casa_clave(self, clave: str) -> bool:
        """`{fuente}:{id}` casa con `campus:MAT-1:lab-8`; un hueco es texto no vacío."""
        trozos = _HUECO.split(self.clave)
        patron = ".+".join(re.escape(t) for t in trozos)
        return re.fullmatch(patron, clave) is not None


@dataclass(frozen=True)
class VerificadorDeclarado:
    tipos: tuple[str, ...]
    evidencia: tuple[str, ...] = ()


@dataclass(frozen=True)
class Manifest:
    contrato: int
    pack: InfoPack
    permisos: Permisos
    secretos: tuple[Secreto, ...]
    frecuencia: Frecuencia
    emite: tuple[ClaseEvento, ...]
    verificador: VerificadorDeclarado | None = None

    @property
    def slug(self) -> str:
        return self.pack.slug

    def clase(self, nombre: str) -> ClaseEvento | None:
        return next((c for c in self.emite if c.clase == nombre), None)

    @classmethod
    def desde_dict(cls, datos: Mapping) -> "Manifest":
        return _Lector(datos).manifest()

    @classmethod
    def desde_toml(cls, texto: str) -> "Manifest":
        try:
            datos = tomllib.loads(texto)
        except tomllib.TOMLDecodeError as exc:
            raise ManifestInvalido([f"manifest.toml no es TOML válido: {exc}"]) from None
        return cls.desde_dict(datos)


def leer_manifest(ruta_pack: Path | str) -> Manifest:
    ruta = Path(ruta_pack) / "manifest.toml"
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestInvalido([f"no se puede leer manifest.toml: {type(exc).__name__}"]) from None
    return Manifest.desde_toml(texto)


def segundos(duracion: str) -> int | None:
    """`"2h"` → 7200; None si no es una duración del contrato."""
    m = _DURACION.match(duracion) if isinstance(duracion, str) else None
    return int(m.group(1)) * _SEGUNDOS[m.group(2)] if m else None


def es_ip(texto: str) -> bool:
    try:
        ipaddress.ip_address(texto.strip("[]"))
    except ValueError:
        return False
    return True


class _Lector:
    """Lee el dict de `tomllib` y apunta cada error con su ruta (`pack.slug`)."""

    _CLAVES = {"contrato", "pack", "permisos", "secretos", "frecuencia", "emite", "verificador"}

    def __init__(self, datos: Mapping) -> None:
        self.datos = datos if isinstance(datos, Mapping) else {}
        self.errores: list[str] = []

    def error(self, texto: str) -> None:
        self.errores.append(texto)

    def tabla(self, nombre: str, obligatoria: bool = True) -> Mapping | None:
        valor = self.datos.get(nombre)
        if valor is None:
            if obligatoria:
                self.error(f"falta la tabla [{nombre}]")
            return None
        if not isinstance(valor, Mapping):
            self.error(f"[{nombre}] tiene que ser una tabla")
            return None
        return valor

    def texto(self, tabla: Mapping, ruta: str, clave: str, *, patron=None, opciones=None,
              maximo: int | None = None, obligatoria: bool = True) -> str:
        valor = tabla.get(clave)
        donde = f"{ruta}.{clave}"
        if valor is None:
            if obligatoria:
                self.error(f"falta {donde}")
            return ""
        if not isinstance(valor, str) or not valor.strip():
            self.error(f"{donde} tiene que ser texto no vacío")
            return ""
        if maximo is not None and len(valor) > maximo:
            self.error(f"{donde} pasa de {maximo} caracteres")
        if patron is not None and not patron.match(valor):
            self.error(f"{donde} no tiene un formato válido: {valor!r}")
        if opciones is not None and valor not in opciones:
            self.error(f"{donde} tiene que ser uno de {', '.join(opciones)}")
        return valor

    def booleano(self, tabla: Mapping, ruta: str, clave: str, *, obligatoria: bool = True,
                 defecto: bool = False) -> bool:
        valor = tabla.get(clave)
        if valor is None:
            if obligatoria:
                self.error(f"falta {ruta}.{clave}")
            return defecto
        if not isinstance(valor, bool):
            self.error(f"{ruta}.{clave} tiene que ser true o false")
            return defecto
        return valor

    def lista(self, tabla: Mapping, ruta: str, clave: str, *, obligatoria: bool = True,
              no_vacia: bool = False) -> tuple[str, ...]:
        valor = tabla.get(clave)
        donde = f"{ruta}.{clave}"
        if valor is None:
            if obligatoria:
                self.error(f"falta {donde}")
            return ()
        if not isinstance(valor, list) or not all(isinstance(v, str) and v.strip() for v in valor):
            self.error(f"{donde} tiene que ser una lista de textos no vacíos")
            return ()
        if no_vacia and not valor:
            self.error(f"{donde} no puede estar vacía")
        return tuple(valor)

    def sobrantes(self, tabla: Mapping, ruta: str, permitidas: set[str]) -> None:
        for clave in sorted(set(tabla) - permitidas):
            self.error(f"{ruta}.{clave}: clave desconocida" if ruta else f"{clave}: clave desconocida")

    # -- secciones --

    def manifest(self) -> Manifest:
        self.sobrantes(self.datos, "", self._CLAVES)
        version = self.datos.get("contrato")
        if isinstance(version, bool) or version != CONTRATO:
            self.error(f"contrato tiene que ser {CONTRATO}")
        resultado = Manifest(contrato=CONTRATO, pack=self.pack(), permisos=self.permisos(),
                             secretos=self.secretos(), frecuencia=self.frecuencia(),
                             emite=self.emite(), verificador=self.verificador())
        if self.errores:
            raise ManifestInvalido(self.errores)
        return resultado

    def pack(self) -> InfoPack:
        t = self.tabla("pack") or {}
        self.sobrantes(t, "pack", {"slug", "nombre", "version", "autor", "licencia", "descripcion",
                                   "categoria"})
        return InfoPack(
            slug=self.texto(t, "pack", "slug", patron=_SLUG),
            nombre=self.texto(t, "pack", "nombre", maximo=MAX_NOMBRE),
            version=self.texto(t, "pack", "version", patron=_SEMVER),
            autor=self.texto(t, "pack", "autor", patron=_AUTOR),
            licencia=self.texto(t, "pack", "licencia", patron=_SPDX),
            descripcion=self.texto(t, "pack", "descripcion", maximo=MAX_DESCRIPCION),
            categoria=self.texto(t, "pack", "categoria", opciones=CATEGORIAS))

    def permisos(self) -> Permisos:
        t = self.tabla("permisos") or {}
        self.sobrantes(t, "permisos", {"solo_lectura_api", "sin_login", "red_dominios", "escritura",
                                       "datos_que_lee", "datos_que_no_lee"})
        dominios = self.lista(t, "permisos", "red_dominios")
        for dominio in dominios:
            if "*" in dominio:
                self.error(f"permisos.red_dominios: {dominio!r} lleva comodín; van hosts exactos")
            elif es_ip(dominio):
                self.error(f"permisos.red_dominios: {dominio!r} es una IP; van nombres de host")
            elif not _HOST.match(dominio):
                self.error(f"permisos.red_dominios: {dominio!r} no es un host (sin esquema, "
                           "puerto ni ruta, en minúsculas)")
        if len(set(dominios)) != len(dominios):
            self.error("permisos.red_dominios tiene hosts repetidos")
        return Permisos(
            solo_lectura_api=self.booleano(t, "permisos", "solo_lectura_api", defecto=True),
            sin_login=self.booleano(t, "permisos", "sin_login", defecto=True),
            red_dominios=dominios,
            escritura=self.lista(t, "permisos", "escritura", obligatoria=False),
            datos_que_lee=self.lista(t, "permisos", "datos_que_lee"),
            datos_que_no_lee=self.lista(t, "permisos", "datos_que_no_lee", obligatoria=False))

    def secretos(self) -> tuple[Secreto, ...]:
        crudos = self.datos.get("secretos", [])
        if not isinstance(crudos, list):
            self.error("[[secretos]] tiene que ser una lista de tablas")
            return ()
        secretos, nombres = [], set()
        for i, t in enumerate(crudos):
            ruta = f"secretos[{i}]"
            if not isinstance(t, Mapping):
                self.error(f"{ruta} tiene que ser una tabla")
                continue
            for clave in sorted(set(t) - {"nombre", "origen", "entrada_pw", "campo", "para", "rota"}):
                if clave.lower() in ("valor", "value", "token", "password", "clave", "secreto"):
                    self.error(f"{ruta}.{clave}: un secreto nunca va en el manifiesto; "
                               "se declara su entrada de pw")
                else:
                    self.error(f"{ruta}.{clave}: clave desconocida")
            secreto = Secreto(
                nombre=self.texto(t, ruta, "nombre", patron=_NOMBRE_SECRETO),
                origen=self.texto(t, ruta, "origen", opciones=ORIGENES_SECRETO),
                entrada_pw=self.texto(t, ruta, "entrada_pw"),
                campo=self.texto(t, ruta, "campo", opciones=CAMPOS_SECRETO),
                para=self.texto(t, ruta, "para"),
                rota=self.booleano(t, ruta, "rota", obligatoria=False))
            if secreto.nombre in nombres:
                self.error(f"{ruta}.nombre: {secreto.nombre!r} repetido")
            nombres.add(secreto.nombre)
            secretos.append(secreto)
        return tuple(secretos)

    def frecuencia(self) -> Frecuencia:
        t = self.tabla("frecuencia") or {}
        self.sobrantes(t, "frecuencia", {"cada", "ventana", "zona", "minimo"})
        cada = self.texto(t, "frecuencia", "cada", patron=_DURACION)
        ventana = self.texto(t, "frecuencia", "ventana", patron=_VENTANA)
        zona = self.texto(t, "frecuencia", "zona")
        minimo = self.texto(t, "frecuencia", "minimo", patron=_DURACION)
        if zona:
            try:
                ZoneInfo(zona)
            except (ZoneInfoNotFoundError, ValueError):
                self.error(f"frecuencia.zona: {zona!r} no es una zona IANA")
        s_cada, s_minimo = segundos(cada), segundos(minimo)
        if s_cada is not None and s_minimo is not None and s_cada < s_minimo:
            self.error(f"frecuencia.cada ({cada}) no puede bajar del minimo ({minimo})")
        return Frecuencia(cada=cada, ventana=ventana, zona=zona, minimo=minimo)

    def emite(self) -> tuple[ClaseEvento, ...]:
        crudos = self.datos.get("emite")
        if not isinstance(crudos, list) or not crudos:
            self.error("falta [[emite]]: al menos una clase de evento")
            return ()
        clases, vistas = [], set()
        for i, t in enumerate(crudos):
            ruta = f"emite[{i}]"
            if not isinstance(t, Mapping):
                self.error(f"{ruta} tiene que ser una tabla")
                continue
            self.sobrantes(t, ruta, {"clase", "grupo", "clave", "urgencia_max", "con_plazo",
                                     "cierra", "live_activity"})
            clase = ClaseEvento(
                clase=self.texto(t, ruta, "clase", patron=_CLASE),
                grupo=self.texto(t, ruta, "grupo", opciones=eventos.GRUPOS),
                clave=self.texto(t, ruta, "clave", maximo=eventos.MAX_CLAVE),
                urgencia_max=self.texto(t, ruta, "urgencia_max", opciones=eventos.URGENCIAS),
                con_plazo=self.booleano(t, ruta, "con_plazo"),
                cierra=self.booleano(t, ruta, "cierra"),
                live_activity=self.booleano(t, ruta, "live_activity"))
            if clase.live_activity and not clase.con_plazo:
                self.error(f"{ruta}.live_activity solo con con_plazo = true")
            if clase.clase in vistas:
                self.error(f"{ruta}.clase: {clase.clase!r} repetida")
            vistas.add(clase.clase)
            clases.append(clase)
        return tuple(clases)

    def verificador(self) -> VerificadorDeclarado | None:
        t = self.tabla("verificador", obligatoria=False)
        if t is None:
            return None
        self.sobrantes(t, "verificador", {"tipos", "evidencia"})
        return VerificadorDeclarado(
            tipos=self.lista(t, "verificador", "tipos", no_vacia=True),
            evidencia=self.lista(t, "verificador", "evidencia", obligatoria=False))


# --- el cliente de red limitado ---------------------------------------------------------------


Transporte = Callable[[str, "Mapping[str, str] | None"], object]
Llamador = Callable[[str, "Mapping[str, object] | None"], object]
Resolver = Callable[[str], Iterable[str]]

_CARACTER_RARO = re.compile(r"[\x00-\x20\x7f\\]")


def resolver_dns(host: str) -> list[str]:
    """Las IPs de `host` (la del runtime; en pruebas se inyecta otra)."""
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
    except OSError:
        return []


def _ip_publica(texto: str) -> bool:
    try:
        ip = ipaddress.ip_address(texto.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class ClienteRedRestringido:
    """El cliente que el runtime inyecta en `Contexto.clientes`.

    - `get(url_o_ruta)`: ruta relativa a `base` o URL absoluta. Solo `https`,
      sin usuario, sin puerto distinto de 443, host exacto de `red_dominios`,
      nunca una IP literal, y todas sus IPs públicas. El `transporte` recibe la
      URL ya validada y no debe seguir redirecciones (si lo hace, cada salto
      pasa antes por `validar_url`).
    - `llamar(funcion)`: solo funciones de lectura (`*_get_*`, como
      `lasecre.util.lectura.es_funcion_de_lectura`) hacia `dominio_llamadas`, que tiene que
      estar declarado. La escritura no existe en el contrato v1.
    - `post`, `put`, `patch` y `delete` existen solo para decir que no.

    El transporte y el llamador los monta el runtime con los secretos dentro;
    el cliente no los guarda ni los enseña.
    """

    def __init__(self, permisos: Permisos, *, base: str = "",
                 transporte: Transporte | None = None, llamador: Llamador | None = None,
                 dominio_llamadas: str = "", resolver: Resolver | None = None) -> None:
        self._dominios = frozenset(d.lower() for d in permisos.red_dominios)
        self._solo_lectura = permisos.solo_lectura_api
        self._transporte = transporte
        self._llamador = llamador
        self._resolver = resolver or resolver_dns
        self._base = base
        if llamador is not None and dominio_llamadas.lower() not in self._dominios:
            raise PermisoDenegado(f"{dominio_llamadas or 'sin dominio'}: las llamadas van a un "
                                  "dominio que no está en red_dominios")
        self._dominio_llamadas = dominio_llamadas.lower()

    def __repr__(self) -> str:
        return f"ClienteRedRestringido(dominios={sorted(self._dominios)})"

    def validar_url(self, url_o_ruta: str) -> str:
        """La URL absoluta que se pediría, o `PermisoDenegado` si no se puede."""
        if not isinstance(url_o_ruta, str) or not url_o_ruta or _CARACTER_RARO.search(url_o_ruta):
            raise PermisoDenegado("URL vacía o con caracteres no permitidos")
        url = urllib.parse.urljoin(self._base, url_o_ruta) if self._base else url_o_ruta
        try:
            partes = urllib.parse.urlsplit(url)
            puerto = partes.port
        except ValueError:
            raise PermisoDenegado("URL mal formada") from None
        if partes.scheme != "https":
            raise PermisoDenegado(f"solo https (pedido: {partes.scheme or 'sin esquema'})")
        if partes.username is not None or partes.password is not None or "@" in partes.netloc:
            raise PermisoDenegado("la URL no puede llevar usuario ni contraseña")
        if puerto not in (None, 443):
            raise PermisoDenegado(f"puerto {puerto} no permitido")
        host = (partes.hostname or "").rstrip(".").lower()
        if not host:
            raise PermisoDenegado("URL sin host")
        if es_ip(host):
            raise PermisoDenegado(f"{host}: IP literal (privada o no) no permitida; van hosts declarados")
        if host not in self._dominios:
            raise PermisoDenegado(f"{host} no está en red_dominios")
        self._exigir_ips_publicas(host)
        return url

    def _exigir_ips_publicas(self, host: str) -> None:
        ips = list(self._resolver(host))
        if not ips:
            raise PermisoDenegado(f"{host} no resuelve")
        privadas = [ip for ip in ips if not _ip_publica(ip)]
        if privadas:
            raise PermisoDenegado(f"{host} resuelve a una IP privada o reservada")

    def get(self, url_o_ruta: str, parametros: Mapping[str, str] | None = None) -> object:
        url = self.validar_url(url_o_ruta)
        if self._transporte is None:
            raise PermisoDenegado("este cliente no tiene transporte GET")
        return self._transporte(url, parametros)

    def llamar(self, funcion: str, parametros: Mapping[str, object] | None = None) -> object:
        if self._llamador is None:
            raise PermisoDenegado("este cliente no hace llamadas a funciones")
        if not isinstance(funcion, str) or not es_lectura(funcion):
            raise PermisoDenegado(f"{funcion!r}: solo funciones de lectura (*_get_*)")
        self._exigir_ips_publicas(self._dominio_llamadas)
        return self._llamador(funcion, parametros)

    def _escritura(self, *_args, **_kwargs) -> object:
        raise PermisoDenegado("el contrato v1 solo permite lectura (GET o funciones *_get_*)")

    post = put = patch = delete = _escritura


class ClienteLectura(Protocol):
    """Lo que un pack puede esperar de un cliente (`ClienteRedRestringido` lo cumple)."""

    def get(self, url_o_ruta: str, parametros: Mapping[str, str] | None = None) -> object: ...

    def llamar(self, funcion: str, parametros: Mapping[str, object] | None = None) -> object: ...


# --- protocolos de §4 ---------------------------------------------------------------------


@dataclass(frozen=True)
class Contexto:
    ahora: datetime                         # con zona; el pack no llama a datetime.now()
    clientes: Mapping[str, ClienteLectura]  # por fuente: {"campus": …, "aula": …}
    primera: bool = False                   # pasada de línea base


@dataclass(frozen=True)
class Pasada:
    cambios: Sequence[dict]                 # lo que se convertirá en eventos
    estado: dict                            # el nuevo estado; lo guarda el runtime
    sin_sesion: Mapping[str, str] = field(default_factory=dict)   # fuente → motivo
    fallos: Mapping[str, str] = field(default_factory=dict)       # fuente → tipo de excepción


ResultadoPoller = Pasada


class Poller(Protocol):
    """Una pasada: leer, comparar con el estado previo y decir qué cambió."""

    slug: str

    def pasada(self, ctx: Contexto, estado_previo: dict) -> Pasada: ...

    def a_evento(self, cambio: dict) -> eventos.Evento: ...


Resultado = Literal["hecho", "pendiente", "desconocido"]


@dataclass(frozen=True)
class Evidencia:
    fuente: str      # URL de la API o `<servicio>:<función>`
    campo: str       # qué campo se leyó
    valor: str       # su valor tal cual; nunca un secreto
    leida_iso: str   # cuándo se leyó


@dataclass(frozen=True)
class Veredicto:
    resultado: Resultado
    evidencia: Sequence[Evidencia]
    plazo_iso: str | None
    plazo_confirmado: bool
    fuente: str

    def __post_init__(self) -> None:
        if self.resultado not in RESULTADOS:
            raise ValueError(f"resultado desconocido: {self.resultado!r}")
        if self.plazo_iso is None and self.plazo_confirmado:
            raise ValueError("sin fecha no hay plazo confirmado")


class Verificador(Protocol):
    """¿Está hecha esta tarea? Solo con lo que dice la fuente."""

    tipos: Sequence[str]

    def verificar(self, ctx: Contexto, clave: str) -> Veredicto: ...


def normalizar_veredicto(veredicto: Veredicto) -> Veredicto:
    """`hecho` sin evidencia no vale: cuenta como `desconocido` (regla 1 de §4)."""
    if veredicto.resultado == "hecho" and not veredicto.evidencia:
        return Veredicto("desconocido", (), plazo_iso=veredicto.plazo_iso,
                         plazo_confirmado=veredicto.plazo_confirmado, fuente=veredicto.fuente)
    return veredicto


def a_resultado_q2(veredicto: Veredicto, verificado_en: datetime) -> enrutador.ResultadoVerificacion:
    """El `ResultadoVerificacion` de Q2 de un veredicto (ya normalizado)."""
    veredicto = normalizar_veredicto(veredicto)
    evidencia = "; ".join(f"{e.fuente} {e.campo} = {e.valor}" for e in veredicto.evidencia)
    return enrutador.ResultadoVerificacion(
        estado=veredicto.resultado, evidencia=evidencia or "la fuente no informa del estado",
        fuente=veredicto.fuente, verificado_en=verificado_en.isoformat())


def como_verificador_q2(verificador: Verificador, ctx: Contexto
                        ) -> Callable[[dict], enrutador.ResultadoVerificacion]:
    """Un verificador de pack con la forma que pide `RegistroVerificadores`:
    recibe `{"clave": …}` y devuelve `ResultadoVerificacion`."""

    def verificar(contexto: dict) -> enrutador.ResultadoVerificacion:
        return a_resultado_q2(verificador.verificar(ctx, contexto["clave"]), ctx.ahora)

    return verificar


# --- eventos declarados -----------------------------------------------------------------


def comprobar_evento(manifest: Manifest, evento: eventos.Evento) -> list[str]:
    """Por qué el evento no casa con ningún `[[emite]]` (vacío si casa)."""
    contexto = evento.contexto or {}
    nombre = contexto.get("tipo_cambio")
    if not isinstance(nombre, str) or not nombre:
        return ["el evento no lleva contexto.tipo_cambio"]
    clase = manifest.clase(nombre)
    if clase is None:
        return [f"clase {nombre!r} no declarada en [[emite]]"]
    errores = []
    if evento.grupo != clase.grupo:
        errores.append(f"{nombre}: grupo {evento.grupo!r} y el declarado es {clase.grupo!r}")
    if _RANGO_URGENCIA.get(evento.urgencia, 99) > _RANGO_URGENCIA[clase.urgencia_max]:
        errores.append(f"{nombre}: urgencia {evento.urgencia!r} pasa de {clase.urgencia_max!r}")
    if evento.estado == "resuelto" and not clase.cierra:
        errores.append(f"{nombre}: emite resuelto pero no declara cierra = true")
    if not clase.casa_clave(evento.clave):
        errores.append(f"{nombre}: la clave no casa con {clase.clave!r}")
    if clase.con_plazo:
        plazo = contexto.get("plazo")
        if not isinstance(plazo, dict) or not {"vence", "fuente", "plazo_confirmado"} <= set(plazo):
            errores.append(f"{nombre}: con_plazo exige contexto.plazo con vence, fuente y "
                           "plazo_confirmado")
        elif not isinstance(plazo["plazo_confirmado"], bool) or (
                plazo["vence"] is None and plazo["plazo_confirmado"]):
            errores.append(f"{nombre}: plazo_confirmado tiene que ser false si no hay fecha")
        elif not plazo["fuente"]:
            errores.append(f"{nombre}: el plazo no dice su fuente")
    return errores


__all__ = [
    "CATEGORIAS", "CONTRATO", "ClaseEvento", "ClienteLectura", "ClienteRedRestringido", "Contexto",
    "Evidencia", "Frecuencia", "InfoPack", "Manifest", "ManifestInvalido", "Pasada",
    "PermisoDenegado", "Permisos", "Poller", "Resultado", "ResultadoPoller", "Secreto", "SinSesion",
    "Verificador", "VerificadorDeclarado", "Veredicto", "a_resultado_q2", "comprobar_evento",
    "como_verificador_q2", "es_ip", "leer_manifest", "normalizar_veredicto", "resolver_dns",
    "segundos",
]
