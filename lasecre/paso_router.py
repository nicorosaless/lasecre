"""Rutinas de lectura. Solo la gramática local puede conceder alcance."""

import json
import re
from dataclasses import dataclass
from uuid import uuid4

from lasecre.cua_paso import sensible
from lasecre.escritorio import Escritorio
from lasecre.lectura_ligera import consultar
from lasecre.recorridos import almacen_rutina
from lasecre.util.fs import escribir_atomico

_DOC = r"[\w-]{1,60}\.txt"
_CAMPO = r"[A-Za-z_]\w{0,31}"
_REGLAS = {
    "linea": rf"(?:lee|dime) la primera l[ií]nea de ({_DOC}) en el editor",
    "campo": rf"(?:lee|dime) el campo ({_CAMPO}) de ({_DOC}) en el editor",
    "suma": rf"suma el campo ({_CAMPO}) de ({_DOC}) y ({_DOC}) en el editor",
    "aviso": r"lee (?:el aviso|la imagen) ([\w-]{1,60}\.(?:png|jpg|jpeg)) en el visor",
}


@dataclass(frozen=True)
class Consulta:
    operacion: str
    fuentes: tuple[str, ...]
    campo: str = ""


def analizar(texto):
    if not isinstance(texto, str) or len(texto) > 250 or sensible(texto):
        return None
    for op, patron in _REGLAS.items():
        m = re.fullmatch(patron + r"\.?", " ".join(texto.split()), re.IGNORECASE)
        if m:
            campo, *docs = m.groups() if op in ("campo", "suma") else ("", *m.groups())
            if len({n.casefold() for n in docs}) != len(docs):
                return None
            return Consulta(op, tuple(docs), campo)
    return None


def _receta(q):
    pasos = [
        ["ocr" if q.operacion == "aviso" else "primera_linea", i]
        for i in range(len(q.fuentes))
    ]
    if q.campo:
        pasos.append(["json", "campo"])
    if q.operacion == "suma":
        pasos.append(["sumar", "enteros"])
    return {"version": 1, "pasos": pasos}


def _ruta(raiz, usuario, q):
    return almacen_rutina(raiz, str(usuario), "paso-lectura-v1 " + q.operacion)


def conocida(raiz, usuario, q):
    try:
        return json.loads(_ruta(raiz, usuario, q).read_text()) == _receta(q)
    except (OSError, ValueError, RecursionError):
        return False


def _unico(pares):
    if len(dict(pares)) != len(pares):
        raise ValueError
    return dict(pares)


def ejecutar(svc, objetivo):
    if objetivo == "Lee las ventanas del escritorio aislado":
        # Solo vía MCP, nunca como respuesta directa. La política del lanzador
        # y la reserva se comprueban dentro del explorador.
        from lasecre.descubrimiento import explorar

        r = explorar(svc, universal=True)
        if r["status"] == "read":
            return {"ok": True, "lecturas": r["sources"], "reutilizado": r["reused"]}
        return {"ok": False, "estado": "requiere_revision"}
    q = analizar(objetivo)
    fallo = {"ok": False, "estado": "requiere_revision"}
    if q is None:
        return fallo
    visor = q.operacion == "aviso"
    r = consultar(svc, [] if visor else list(q.fuentes), q.fuentes[0] if visor else "")
    if r.get("status") != "read":
        return fallo
    try:
        valores = [r["sources"][n] for n in q.fuentes]
        if q.campo:
            valores = [
                json.loads(linea, object_pairs_hook=_unico)[q.campo]
                for linea in valores
            ]
            if any(
                type(x) is not int and (q.operacion == "suma" or not isinstance(x, str))
                for x in valores
            ):
                return fallo
        respuesta = str(sum(valores) if q.operacion == "suma" else valores[0])
        if (
            not respuesta.strip()
            or not respuesta.isprintable()
            or len(respuesta) > 700
            or sensible(respuesta)
        ):
            return fallo
    except (KeyError, TypeError, ValueError, RecursionError):
        return fallo
    # Nunca persistir texto, nombres de archivo, valores ni acciones arbitrarias.
    ruta = _ruta(svc.rutas.raiz_estado, svc.propietario, q)
    if not conocida(svc.rutas.raiz_estado, svc.propietario, q):
        try:
            escribir_atomico(ruta, json.dumps(_receta(q)))
        except OSError:
            pass  # El fallo de memoria no invalida una lectura ya verificada.
    return {"ok": True, "respuesta": respuesta, "operacion": q.operacion}


def turno(rutas, usuario, texto):
    from lasecre.servicio import Servicio

    with Servicio(rutas=rutas, propietario=usuario) as svc:
        # Una identidad distinta impide adoptar o soltar la reserva de Hermes.
        svc.escritorio = Escritorio(
            svc.escritorio.ruta, "paso-" + uuid4().hex, svc.reloj
        )
        reserva = svc.escritorio_tomar("Consulta de lectura")
        if not reserva["ok"]:
            return None
        try:
            return ejecutar(svc, texto).get("respuesta")
        finally:
            svc.escritorio.soltar(esperada=reserva)
