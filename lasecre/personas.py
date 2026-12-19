"""Notas ligeras por persona: quién es, en qué frentes aparece y por dónde habla.

`personas.json` bajo la raíz de estado (modo 600), indexado por un id estable
(el nombre sin acentos) y con alias y contactos (correo, teléfono) para
encontrar a la misma persona venga de donde venga.

Por persona:

- `relacion`: una `Nota` con `fuente` y fecha, o nada. Nunca se deduce: «en
  mis notas no tengo que sea tu hermana» es una respuesta válida.
- `proyectos`: frentes o proyectos donde aparece, con la última fecha vista.
  Se rellena solo desde los frentes (`observar_frentes`), 0 tokens.
- `canales`: cuántas veces se le ha visto por cada canal; `canal_preferido`
  es el más usado.
- `notas`: líneas cortas, cada una con `fuente` y `actualizado`.
- `memoria`: puntero a la nota de la memoria unificada («personal#natalia»)
  cuando lo durable ya vive allí. Este fichero no copia la memoria: guarda lo
  operativo para los frentes y apunta a la memoria para lo demás.

Nada de secretos ni códigos: se pasa por el mismo filtro que la memoria.
Módulo puro: ni Hermes ni red.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable

from lasecre import frentes as fr
from lasecre.memoria import MemoriaError, _sin_secretos

FICHERO = "personas.json"
MAX_NOTAS = 12
MAX_NOTA = 200
MAX_PROYECTOS = 12
CANALES = ("correo", "whatsapp", "calendar", "telegram", "presencial")


class PersonaError(ValueError):
    """Una nota sin fuente, con secretos o sobre nadie."""


def ident(nombre: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", fr.plano(nombre)))[:60]


def _clave_contacto(valor: str) -> str:
    v = fr.plano(str(valor or "")).strip()
    if "@" in v:
        return v
    digitos = re.sub(r"\D", "", v)
    return digitos[-9:] if len(digitos) >= 9 else v


@dataclass
class Nota:
    texto: str
    fuente: str
    actualizado: str          # YYYY-MM-DD

    def como_dict(self) -> dict:
        return {"texto": self.texto, "fuente": self.fuente, "actualizado": self.actualizado}

    @classmethod
    def de_dict(cls, d: dict | None) -> "Nota | None":
        return cls(d["texto"], d["fuente"], d["actualizado"]) if d else None


@dataclass
class Persona:
    id: str
    nombre: str
    alias: list[str] = field(default_factory=list)
    contactos: list[str] = field(default_factory=list)
    relacion: Nota | None = None
    proyectos: dict[str, str] = field(default_factory=dict)   # frente/proyecto → última fecha
    canales: dict[str, int] = field(default_factory=dict)
    notas: list[Nota] = field(default_factory=list)
    memoria: str = ""
    actualizado: str = ""

    @property
    def canal_preferido(self) -> str:
        if not self.canales:
            return ""
        return max(sorted(self.canales), key=lambda c: self.canales[c])

    def ficha(self, max_notas: int = 3) -> str:
        """Una línea para el modelo; dice lo que no consta en vez de suponerlo."""
        partes = [self.nombre]
        partes.append(f"relación: {self.relacion.texto}" if self.relacion else "relación: no consta")
        if self.canal_preferido:
            partes.append(f"canal: {self.canal_preferido}")
        if self.proyectos:
            recientes = sorted(self.proyectos.items(), key=lambda kv: kv[1], reverse=True)[:3]
            partes.append("aparece en: " + ", ".join(k for k, _ in recientes))
        for n in self.notas[-max_notas:]:
            partes.append(f"{n.texto} ({n.actualizado})")
        if self.memoria:
            partes.append(f"más en memoria: {self.memoria}")
        return " · ".join(partes)

    def como_dict(self) -> dict:
        d = {"id": self.id, "nombre": self.nombre, "alias": self.alias, "contactos": self.contactos,
             "proyectos": self.proyectos, "canales": self.canales,
             "notas": [n.como_dict() for n in self.notas], "actualizado": self.actualizado}
        if self.relacion:
            d["relacion"] = self.relacion.como_dict()
        if self.memoria:
            d["memoria"] = self.memoria
        return d

    @classmethod
    def de_dict(cls, d: dict) -> "Persona":
        return cls(id=d["id"], nombre=d["nombre"], alias=list(d.get("alias") or []),
                   contactos=list(d.get("contactos") or []), relacion=Nota.de_dict(d.get("relacion")),
                   proyectos=dict(d.get("proyectos") or {}), canales=dict(d.get("canales") or {}),
                   notas=[Nota.de_dict(n) for n in d.get("notas") or []],
                   memoria=d.get("memoria", ""), actualizado=d.get("actualizado", ""))


def _validar(texto: str, fuente: str) -> str:
    texto = " ".join(str(texto or "").split())
    fuente = str(fuente or "").strip()
    if not texto:
        raise PersonaError("la nota está vacía")
    if not fuente:
        raise PersonaError("toda nota sobre una persona lleva fuente")
    try:
        _sin_secretos(texto, fuente)
    except MemoriaError as fallo:
        raise PersonaError(str(fallo)) from None
    return texto[:MAX_NOTA]


class Agenda:
    """`personas.json`. Lee todo de una vez (cabe de sobra) y escribe atómico."""

    def __init__(self, raiz: Path | str | None = None, hoy=date.today) -> None:
        self.ruta = Path(raiz or fr.raiz_por_defecto()) / FICHERO
        self.hoy = hoy
        self.personas: dict[str, Persona] = {}
        if self.ruta.exists():
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
            self.personas = {p["id"]: Persona.de_dict(p) for p in datos.get("personas") or []}

    def guardar(self) -> None:
        cuerpo = {"version": 1,
                  "personas": [p.como_dict() for p in sorted(self.personas.values(), key=lambda p: p.id)]}
        fr.escribir_privado(self.ruta, json.dumps(cuerpo, ensure_ascii=False, indent=1))

    def _hoy(self) -> str:
        return self.hoy().isoformat()

    def buscar(self, texto: str) -> Persona | None:
        """Por id, nombre, alias o contacto (correo o teléfono)."""
        if not texto:
            return None
        clave = ident(texto)
        if clave in self.personas:
            return self.personas[clave]
        contacto = _clave_contacto(texto)
        for p in self.personas.values():
            if clave and clave in (ident(a) for a in p.alias):
                return p
            if contacto and contacto in (_clave_contacto(c) for c in p.contactos):
                return p
        return None

    def asegurar(self, nombre: str, contacto: str = "", alias: Iterable[str] = ()) -> Persona:
        p = self.buscar(contacto) if contacto else None
        p = p or self.buscar(nombre)
        if p is None:
            pid = ident(nombre)
            if not pid:
                raise PersonaError("una persona lleva nombre")
            p = Persona(id=pid, nombre=" ".join(nombre.split())[:60], actualizado=self._hoy())
            self.personas[pid] = p
        if contacto and _clave_contacto(contacto) not in (_clave_contacto(c) for c in p.contactos):
            p.contactos.append(str(contacto).strip()[:120])
        for a in alias:
            if a and ident(a) != p.id and ident(a) not in (ident(x) for x in p.alias):
                p.alias.append(" ".join(a.split())[:60])
        return p

    def anotar(self, nombre: str, texto: str, fuente: str) -> Persona:
        """Añade una nota. La misma nota repetida solo renueva su fecha."""
        texto = _validar(texto, fuente)
        p = self.asegurar(nombre)
        for n in p.notas:
            if fr.plano(n.texto) == fr.plano(texto):
                n.fuente, n.actualizado = fuente, self._hoy()
                break
        else:
            p.notas = (p.notas + [Nota(texto, fuente, self._hoy())])[-MAX_NOTAS:]
        p.actualizado = self._hoy()
        return p

    def fijar_relacion(self, nombre: str, relacion: str, fuente: str) -> Persona:
        """La relación solo la fija quien la sabe (La persona o una nota con fuente)."""
        texto = _validar(relacion, fuente)
        p = self.asegurar(nombre)
        p.relacion = Nota(texto, fuente, self._hoy())
        p.actualizado = self._hoy()
        return p

    def enlazar_memoria(self, nombre: str, puntero: str) -> Persona:
        """`tema#clave` de la memoria unificada donde está lo durable."""
        if not re.fullmatch(r"[\w/.-]+(#[\w.-]+)?", puntero or ""):
            raise PersonaError("el puntero a memoria es «tema» o «tema#clave»")
        p = self.asegurar(nombre)
        p.memoria = puntero
        return p

    def olvidar(self, nombre: str) -> bool:
        p = self.buscar(nombre)
        if p is None:
            return False
        del self.personas[p.id]
        return True

    def observar_frentes(self, frentes: Iterable[fr.Frente]) -> int:
        """Proyectos y canales desde los frentes, sin modelo. Devuelve cuántas
        personas cambiaron. Solo crea personas con un contacto (correo o
        teléfono): un nombre suelto de un evento no basta."""
        cambiadas = set()
        for f in frentes:
            nombre = (f.quien or "").strip()
            if not nombre or (not f.contacto and self.buscar(nombre) is None):
                continue
            if "," in nombre:          # varios invitados en una línea
                continue
            p = self.asegurar(nombre, f.contacto)
            dia = f.ultimo_movimiento.astimezone(fr.ZONA).date().isoformat()
            proyecto = fr._corto(f.titulo, 60)
            if p.proyectos.get(proyecto, "") < dia:
                p.proyectos[proyecto] = dia
                if len(p.proyectos) > MAX_PROYECTOS:
                    viejo = min(p.proyectos, key=p.proyectos.get)
                    del p.proyectos[viejo]
                canal = f.fuente if f.fuente in CANALES else ""
                if canal:
                    p.canales[canal] = p.canales.get(canal, 0) + 1
                p.actualizado = max(p.actualizado, dia)
                cambiadas.add(p.id)
        return len(cambiadas)

    def fichas(self, nombres: Iterable[str]) -> list[str]:
        """Las fichas de quienes salen en una conversación; lo que no consta, se dice."""
        salida = []
        for n in nombres:
            p = self.buscar(n)
            salida.append(p.ficha() if p else f"{n} · en mis notas no consta")
        return salida
