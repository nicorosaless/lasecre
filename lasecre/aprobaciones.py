"""Aprobaciones de la secre como tarjeta `necesito` con botones (plan, fase 5).

`docs/plan-secre-una/plan.md`, secciones 2.2 y 2.5. Cada solicitud de
aprobación (`Almacen`, tipo `aprobacion`) sale como una tarjeta que enseña la
acción exacta, escrita como lo diría una persona (revisión de la persona del
2026-12-07): la primera línea del detalle va en una frase («Tengo listo el
correo a Laura sobre el TFG. Míralo:»), «Para:», «Asunto:» y «Cuenta:» en una
línea («Va a laura@… con el asunto «…», desde la cuenta Trabajo.»), las demás
líneas «Clave:» a la vista tal cual y el resto (el texto del correo) plegado.
Los valores salen literales (`Tarjeta.literal`): lo que se lee es lo que se
aprueba.

Botones con el verbo de lo que se aprueba (`etiquetas`): «Enviar» / «No
enviar», «Entregar» / «No entregar», «Borrar» / «No borrar» y, para un comando
o algo sin vuelta atrás, «Adelante» / «No». «Sí, esta sesión» solo si la
solicitud la admite (`guarda_envios.admite_sesion_en`: un comando reversible,
nunca un envío, una entrega, un borrado, un pago ni un hilo que la secre lanza
por su cuenta y escribe). Los `callback_data` no dependen del texto.

**El botón aprueba lo que enseña.** Cada ficha (`lasecre.botones`) lleva
el id de la solicitud y su huella, el sha256 de la acción que guardó
`Almacen` al crearla (`almacen.huella_accion`). Al pulsar, `Resolutor`
comprueba, antes de tocar nada:

1. que la ficha es de la tarjeta de esa misma solicitud;
2. que la huella de la ficha es la guardada y que la fila, recalculada, sigue
   dando esa huella (si alguien cambió el detalle, no se aprueba);
3. que la solicitud sigue pendiente y no ha caducado;
4. que «Esta sesión» se admite para esa acción;
5. y resuelve por el mismo dominio de permisos que el «vale» por texto
   (`Solicitud.como_aprobacion`, que vuelve a mirar al propietario), con un
   `UPDATE` que solo gana si la solicitud sigue viva.

**El botón no es la única vía.** La tarjeta dice siempre que se puede
contestar «vale» (o «envíalo», en un envío) o «no», el clarify se registra igual y, si la solicitud se
resuelve por texto o caduca, `cerrar` gasta sus botones y edita la tarjeta.

Sin red ni Hermes aquí: el canal entra inyectado.
"""

from __future__ import annotations

import html as _html
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from lasecre import botones as _botones
from lasecre.cuentas import etiqueta as _etiqueta
from lasecre import tarjetas
from lasecre.almacen import EstadoSolicitud, Solicitud, TipoSolicitud
from lasecre.guarda_envios import admite_sesion_en, conceder_sesion
from lasecre.permisos import (
    Accion,
    AprobacionCaducada,
    AprobacionRechazada,
    AprobacionYaResuelta,
)
from lasecre.instancia import zona_local

ZONA = zona_local()
PREFIJO_CLAVE = "aprobacion:"
APROBAR, SESION, RECHAZAR = "aprobar", "sesion", "rechazar"
ACCIONES = (APROBAR, SESION, RECHAZAR)
# Lo que cabe sin que el plegado se recorte (4096 caracteres de Telegram, con
# margen para la cabecera y las líneas a la vista). Más largo, sin botones.
MAX_DETALLE = 3000
MAX_CABECERA = 120
MAX_A_LA_VISTA = 3
CONTESTAR = "También puedes contestarme «vale» o «no»."

_A_LA_VISTA = re.compile(
    r"^\s*(para|a|cc|cco|bcc|de|asunto|cuenta|destinatarios?|fecha|hora|archivo|fichero|"
    r"adjuntos?|asignatura|evento|tarea|importe|orden|comando)\s*:", re.I)
# Las líneas «Clave:» de un correo que se dicen en una frase (`linea_correo`).
_DEL_CORREO = re.compile(
    r"^\s*(para|a|destinatarios?|cc|cco|bcc|de|asunto|cuenta|adjuntos?)\s*:\s*(.+?)\s*$", re.I)

# Lo que dice cada botón, según lo que se aprueba. Por defecto, sí o no.
BOTONES = {APROBAR: "Sí", SESION: "Sí, esta sesión", RECHAZAR: "No"}
_BOTONES_DE = {
    Accion.ENVIAR: ("Enviar", "No enviar"),
    Accion.ENTREGAR: ("Entregar", "No entregar"),
    Accion.BORRAR: ("Borrar", "No borrar"),
    Accion.IRREVERSIBLE: ("Adelante", "No"),
    Accion.COMANDO: ("Adelante", "No"),
}
# El verbo de la frase y la pregunta del texto sin botones.
_VERBOS = {
    Accion.ENVIAR: ("enviar", "¿Lo envío?"),
    Accion.ENTREGAR: ("entregar", "¿Lo entrego?"),
    Accion.BORRAR: ("borrar", "¿Lo borro?"),
}
# «correo a x@y.com» (lo que pide `correo/SKILL.md`) → «Tengo listo el correo…».
_ARTICULO = {"correo": "el", "email": "el", "mail": "el", "mensaje": "el", "whatsapp": "el",
             "borrador": "el", "respuesta": "la", "invitación": "la", "invitacion": "la",
             "contestación": "la", "nota": "la"}


def clave(solicitud_id: str) -> str:
    return f"{PREFIJO_CLAVE}{solicitud_id}"


def _hora(instante: datetime) -> str:
    return f"{instante.astimezone(ZONA):%H:%M}"


def etiquetas(solicitud: Solicitud) -> dict[str, str]:
    """El texto de cada botón de la tarjeta de `solicitud`. Solo el texto: la
    acción de cada uno sigue siendo `APROBAR`, `SESION` o `RECHAZAR`."""
    si, no = _BOTONES_DE.get(solicitud.accion, (BOTONES[APROBAR], BOTONES[RECHAZAR]))
    return {APROBAR: si, SESION: BOTONES[SESION], RECHAZAR: no}


def _mayuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def frase(solicitud: Solicitud, primera: str) -> tuple[str, str]:
    """`(frase, pregunta)`: qué pasa en una frase, a partir de la primera línea
    del detalle, y la pregunta para cuando no hay botones.

    «correo a Laura sobre el TFG» → «Tengo listo el correo a Laura sobre el
    TFG. Míralo:» y «¿Lo envío?». Un comando: «El hilo «x» quiere ejecutar
    `uv sync`.» y «¿Lo hago?»."""
    primera = primera.strip().rstrip(".")
    verbo, pregunta = _VERBOS.get(solicitud.accion, ("", "¿Lo hago?"))
    if verbo:
        resto = re.sub(rf"^{verbo}\s+", "", primera, flags=re.I) or solicitud.asunto
        sustantivo = resto.split(maxsplit=1)[0].lower() if resto else ""
        if solicitud.accion is Accion.ENVIAR and sustantivo in _ARTICULO:
            return f"Tengo listo {_ARTICULO[sustantivo]} {resto}. Míralo:", pregunta
        return f"Voy a {verbo} {resto}. Míralo antes:", pregunta
    texto = _mayuscula(primera or solicitud.asunto or "algo que necesita tu permiso")
    if solicitud.accion is Accion.IRREVERSIBLE:
        return f"{texto}. No tiene vuelta atrás.", pregunta
    return f"{texto}.", pregunta


_CUENTA = {"gmail": "Gmail"}


def linea_correo(campos: list[tuple[str, str]]) -> str:
    """«Para:», «Asunto:», «Cuenta:»… en una frase, con los valores tal cual:
    «Va a laura@ejemplo.edu con el asunto «Datos», desde la cuenta Trabajo.»"""
    para, partes, desde = [], [], []
    for clave_, valor in campos:
        clave_ = clave_.lower()
        if clave_ in ("para", "a", "destinatario", "destinatarios"):
            para.append(valor)
        elif clave_ == "asunto":
            partes.append(f"con el asunto «{valor}»")
        elif clave_ == "cc":
            partes.append(f"con copia a {valor}")
        elif clave_ in ("cco", "bcc"):
            partes.append(f"con copia oculta a {valor}")
        elif clave_ in ("adjunto", "adjuntos"):
            partes.append(f"con {valor} adjunto")
        elif clave_ == "cuenta":
            desde.append(f"desde la cuenta {_CUENTA.get(valor.lower()) or _etiqueta(valor)}")
        elif clave_ == "de":
            desde.append(f"desde {valor}")
    inicio = f"Va a {' y '.join(para)}" if para else "Va"
    medio = " ".join([inicio, *partes[:1]]) + "".join(f", {p}" for p in partes[1:] + desde)
    return f"{medio}."


def _cabecera_y_resto(solicitud: Solicitud) -> tuple[str, list[str], str, str]:
    """`(cabecera, a la vista, plegado, pregunta)`. Todo el detalle sale en
    algún sitio, con sus valores literales."""
    lineas = [linea.rstrip() for linea in (solicitud.detalle or "").strip().splitlines()]
    primera = lineas[0].strip() if lineas else ""
    resto = lineas[1:]
    if len(primera) > MAX_CABECERA:
        # Cortada en la cabecera, entera en el plegado.
        resto = [primera, *resto]
        primera = primera[:MAX_CABECERA - 1].rstrip() + "…"
    cabecera, pregunta = frase(solicitud, primera)
    campos, vista, plegado = [], [], []
    for linea in resto:
        correo = _DEL_CORREO.match(linea)
        if correo and len(linea) <= 200 and len(campos) < 8:
            campos.append((correo.group(1), correo.group(2)))
        elif _A_LA_VISTA.match(linea) and len(vista) < MAX_A_LA_VISTA and len(linea) <= 200:
            vista.append(linea.strip())
        else:
            plegado.append(linea)
    if campos:
        vista.insert(0, linea_correo(campos))
    return cabecera, vista, "\n".join(plegado).strip(), pregunta


def _si(solicitud: Solicitud) -> str:
    return "envíalo" if solicitud.accion is Accion.ENVIAR else "vale"


def contestar(solicitud: Solicitud, con_botones: bool = True) -> str:
    """La línea de la tarjeta que recuerda el camino por texto."""
    linea = CONTESTAR.replace("«vale»", f"«{_si(solicitud)}»")
    return linea if con_botones else linea.replace("También puedes contestarme", "Contéstame")


def texto_plano(solicitud: Solicitud) -> str:
    """La solicitud sin tarjeta, para cuando no sale (`vigilante.texto_de_aviso`):
    la misma frase, el detalle y, al final y sola, la pregunta. Un envío se
    contesta «envíalo» (`intercepta` lo entiende); lo demás, «vale»."""
    cabecera, vista, plegado, pregunta = _cabecera_y_resto(solicitud)
    partes = [cabecera, "\n".join(vista), plegado,
              f"{pregunta} Contéstame «{_si(solicitud)}» o «no»."]
    return "\n\n".join(p for p in partes if p)


def texto_app(solicitud: Solicitud) -> str:
    """Como `texto_plano`, para la tarjeta de la app: allí hay botones, así que
    la pregunta va sola, sin «Contéstame «vale» o «no»»."""
    cabecera, vista, plegado, pregunta = _cabecera_y_resto(solicitud)
    partes = [cabecera, "\n".join(vista), plegado, pregunta]
    return "\n\n".join(p for p in partes if p)


def boton(fichas: _botones.Botones, solicitud: Solicitud, accion: str, ahora: datetime) -> str:
    """El `callback_data` de un botón de la tarjeta de `solicitud`, ligado a
    su id y a su huella. «Esta sesión» para algo irreversible no se crea."""
    if accion not in ACCIONES:
        raise ValueError(f"acción de aprobación desconocida: {accion!r}")
    if accion == SESION and not admite_sesion_en(solicitud):
        raise ValueError("«esta sesión» no se ofrece para algo irreversible ni proactivo")
    if not solicitud.huella:
        raise ValueError("una solicitud sin huella no lleva botones")
    caduca = max(solicitud.expira_en - ahora, timedelta(seconds=1))
    return fichas.crear(accion, clave(solicitud.id),
                        {"solicitud": solicitud.id, "huella": solicitud.huella}, ahora,
                        caduca=caduca)


def tarjeta(solicitud: Solicitud, fichas: _botones.Botones | None, ahora: datetime,
            con_botones: bool = True) -> tarjetas.Tarjeta:
    """La tarjeta `necesito` de la solicitud. Sin `fichas`, sin `con_botones`
    o con un detalle que no cabe entero, sale sin botones: solo por texto."""
    cabecera, vista, plegado, _ = _cabecera_y_resto(solicitud)
    cabe = len(solicitud.detalle or "") <= MAX_DETALLE
    teclado: tuple = ()
    if con_botones and fichas is not None and cabe and solicitud.huella:
        acciones = [a for a in ACCIONES if a != SESION or admite_sesion_en(solicitud)]
        texto = etiquetas(solicitud)
        teclado = (tuple(tarjetas.Boton(texto[a], datos=boton(fichas, solicitud, a, ahora))
                         for a in acciones),)
    cuerpo = [*vista]
    if not cabe:
        cuerpo.append("No cabe entera en la tarjeta: mírala antes de contestar.")
    pie = contestar(solicitud, bool(teclado))
    if not plegado:
        cuerpo.append(pie)
        pie = ""
    contexto = {"clase": "necesito", "solicitud": solicitud.id,
                "accion": None if solicitud.accion is None else solicitud.accion.value,
                "estado": "aprobacion"}
    return tarjetas.Tarjeta("necesito", clave(solicitud.id), cabecera, tuple(cuerpo),
                            detalle=plegado, botones=teclado, estado="aprobacion",
                            contexto=contexto, literal=True, pie=pie)


def linea_de(solicitud: Solicitud, ahora: datetime) -> str:
    """Lo que se añade a la tarjeta al cerrarla, según cómo acabó."""
    cuando = solicitud.resuelta_en or ahora
    if solicitud.estado is EstadoSolicitud.CONCEDIDA:
        return f"Aprobado a las {_hora(cuando)}"
    if solicitud.estado is EstadoSolicitud.RECHAZADA:
        return "Rechazado"
    return f"Ha caducado sin respuesta a las {_hora(cuando)}"


class Resolutor:
    """`resolutor(acción, datos, quien, ahora) -> línea`: aprueba o rechaza
    la solicitud de una ficha (`Botones.resolver(..., aprobar=...)`).

    Lanza `botones.NoVale` cuando no hay nada que hacer y la ficha debe
    quedarse gastada; cualquier otro error (el almacén bloqueado) sube y
    `Botones` suelta la ficha.
    """

    def __init__(self, almacen) -> None:
        self.almacen = almacen

    def __call__(self, accion: str, datos: dict, quien: int, ahora: datetime,
                 tarjeta_: str = "") -> str:
        NoVale = _botones.NoVale
        if accion not in ACCIONES:
            raise NoVale("Este botón ya no sirve")
        ident, huella = datos.get("solicitud"), datos.get("huella")
        if not isinstance(ident, str) or not isinstance(huella, str) or not huella:
            raise NoVale("Este botón ya no sirve", quitar=True)
        if tarjeta_ and tarjeta_ != clave(ident):
            raise NoVale("Este botón no es de esta solicitud. No apruebo nada.", quitar=True)
        solicitud = self.almacen.solicitud(ident)
        if (solicitud is None or solicitud.tipo is not TipoSolicitud.APROBACION
                or solicitud.accion is None):
            raise NoVale("Esa solicitud ya no existe", quitar=True)
        if not (solicitud.huella and secrets.compare_digest(huella, solicitud.huella)
                and secrets.compare_digest(solicitud.huella, solicitud.huella_calculada)):
            raise NoVale("Lo que enseña la tarjeta no coincide con la solicitud, así que no apruebo "
                         "nada. Contéstame por texto.", quitar=True)
        if not solicitud.pendiente(ahora):
            raise NoVale("Esa solicitud ya estaba resuelta o ha caducado", quitar=True)
        if accion == SESION and not admite_sesion_en(solicitud):
            # La ficha fabricada (o de antes) se gasta; los botones buenos siguen valiendo.
            raise NoVale("«Esta sesión» no vale aquí. Envíos, entregas, borrados, pagos y "
                         "los hilos que lanzo yo se aprueban uno por uno.")
        concede = accion in (APROBAR, SESION)
        permiso = solicitud.como_aprobacion()
        try:
            (permiso.conceder if concede else permiso.rechazar)(permiso.token, quien, ahora)
        except AprobacionRechazada as error:
            final = isinstance(error, (AprobacionCaducada, AprobacionYaResuelta))
            raise NoVale("No puedo resolver esta solicitud desde aquí", quitar=final) from None
        estado = EstadoSolicitud.CONCEDIDA if concede else EstadoSolicitud.RECHAZADA
        if not self.almacen.resolver_si_viva(solicitud.id, estado, ahora):
            raise NoVale("Esa solicitud ya estaba resuelta", quitar=True)
        if accion == SESION:
            hasta = conceder_sesion(self.almacen, solicitud, ahora)
            return f"Aprobado para esta sesión, hasta las {_hora(hasta)}"
        return f"Aprobado a las {_hora(ahora)}" if concede else "Rechazado"


def cerrar(raiz: Path | str, solicitud: Solicitud, ahora: datetime, canal) -> bool:
    """La solicitud ya no está viva (por texto, por botón o caducada): gasta
    sus botones y deja la tarjeta sin ellos y con cómo acabó. True si editó.
    Idempotente: una tarjeta ya resuelta no se edita otra vez."""
    clave_ = clave(solicitud.id)
    _botones.Botones(raiz).gastar_tarjeta(clave_, ahora)
    libro = tarjetas.Libro(raiz)
    fila = libro.buscar(clave_)
    if fila is None or fila.estado == "resuelto" or not fila.message_id or not fila.texto:
        return False
    texto = f"{fila.texto}\n{_html.escape(linea_de(solicitud, ahora), quote=False)}"
    canal.editar(fila.destino, fila.message_id, texto, None, True)
    libro.marcar(clave_, texto, "resuelto", ahora)
    return True


__all__ = ["ACCIONES", "APROBAR", "BOTONES", "CONTESTAR", "MAX_DETALLE", "PREFIJO_CLAVE",
           "RECHAZAR", "Resolutor", "SESION", "boton", "cerrar", "clave", "contestar", "etiquetas", "frase",
           "linea_correo", "linea_de", "tarjeta", "texto_app", "texto_plano"]
