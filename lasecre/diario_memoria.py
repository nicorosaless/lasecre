"""El diario de la memoria: propuestas a las que solo se añade (M31 y M33 del plan
de modelos, `docs/2026-12-15-plan-modelos-bench-routing.md`).

El modelo no edita la memoria del prefijo: **propone** con `memoria_proponer`, y
cada propuesta es una línea JSON de `<memoria>/diario.jsonl`, con su commit en
el Git de la memoria (deshacer es un `git revert`). Nada se reescribe ni se
borra aquí: lo que cambia, lo hace la consolidación nocturna con un parche.

**`trust` lo pone el código** (M33.1), por la procedencia del literal:

- `user` si el texto, normalizado, es un trozo seguido de un mensaje del
  usuario;
- `untrusted` si aparece en la salida de una tool que trae contenido de fuera,
  si aparece en los dos sitios (falla cerrado) o si no aparece en ninguno (una
  paráfrasis del modelo no es una cita).

`decidir_trust` es la regla pura, con los mensajes y las salidas a la vista (la
usa el arnés de rollouts). El servidor MCP no ve la conversación: usa
`trust_por_peticiones`, que mira los mensajes recientes del usuario que anota el
plugin (`lasecre.peticiones`). Ahí lo que no es cita literal es `untrusted`, y
un texto con cifras también, porque Peticiones guarda el texto sin cifras.

**Lo `untrusted`** (M33.2–3) nunca entra en el prefijo (`para_prefijo`), nunca
sustituye a una entrada `user` de la misma clave (`puede_sustituir`) y caduca a
los `CADUCIDAD_UNTRUSTED` como mucho.

**Formato, listo para la consolidación nocturna** (capas 2 y 3 de M31, que no
son de aquí). Una línea por entrada:

    {"v": 1, "id": "d-…", "ts": "2026-12-15T10:00:00+00:00", "tipo": "propuesta",
     "tema": "preferencias", "clave": "reuniones", "texto": "…", "fuente": "…",
     "trust": "user", "origen": "modelo", "expires": "2026-12-22"}

**El origen** (M33.2; hilo padre, miércoles 16 de diciembre de 2026): cuando el plugin ve que
una propuesta se escribe, añade una línea `{"tipo": "origen", "entrada": "d-…", "sesion": …,
"mensaje_ts": …, "frase": …, "limpio": …}` con un puntero a la sesión y al mensaje del usuario,
una copia de su frase literal (con las mismas redacciones que el resto de la memoria:
`frase_segura`) y si ese turno leyó algo de fuera. La tarjeta de la noche la enseña sin depender
de que `state.db` siga intacto. `entradas()` no las cuenta (no llevan `trust`).

`temporal: true` si la propuesta trae `caduca` (el `expires` de lo `untrusted` sin ella es solo
el tope de M33.3).

`tipo`: `propuesta` (de `memoria_proponer` o de un `memoria_guardar` que no
pasó la regla de guardado directo) o `leccion_provisional` (lo que resolvió
`consultar_experto`, M8). `expires` solo si caduca. El parche de la noche apunta
a estas entradas por `id` con `add`, `supersede` o `expire`
(`OPERACIONES_PARCHE`).

Solo biblioteca estándar; no importa Hermes.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

from lasecre import similitud
from lasecre.memoria import MemoriaError, MemoriaRepo, _sin_secretos, terminos_busqueda

FICHERO = "diario.jsonl"
VERSION = 1
USER, UNTRUSTED = "user", "untrusted"
TRUSTS = (USER, UNTRUSTED)
TIPOS = ("propuesta", "leccion_provisional")
CADUCIDAD_UNTRUSTED = timedelta(days=7)
OPERACIONES_PARCHE = ("add", "supersede", "expire")
CAMPOS = ("v", "id", "ts", "tipo", "tema", "clave", "texto", "fuente", "trust", "origen")
MAX_BUSQUEDA = 8

_CLAVE = re.compile(r"[a-z][a-z0-9_-]{0,79}")
_TOKEN = re.compile(r"[a-z0-9]+")


# --- trust ----------------------------------------------------------------------------


def _normal(texto: str) -> str:
    """Minúsculas, sin acentos ni puntuación, con las cifras: « a b c »."""
    plano = unicodedata.normalize("NFKD", texto or "")
    plano = "".join(c for c in plano if not unicodedata.combining(c)).casefold()
    return " " + " ".join(_TOKEN.findall(plano)) + " "


def _contiene(textos: Iterable[str], trozo: str) -> bool:
    return any(trozo in _normal(t) for t in textos)


def decidir_trust(texto: str, mensajes_usuario: Iterable[str],
                  salidas_externas: Iterable[str]) -> str:
    """`user` solo si el literal sale de un mensaje del usuario y no de fuera."""
    trozo = _normal(texto)
    if not trozo.strip():
        return UNTRUSTED
    if _contiene(salidas_externas, trozo):
        return UNTRUSTED
    return USER if _contiene(mensajes_usuario, trozo) else UNTRUSTED


def trust_por_peticiones(raiz_estado: Path | str, texto: str, ahora: datetime) -> str:
    """La regla de `decidir_trust` con lo que ve el MCP: los mensajes recientes
    del usuario de `peticiones-nico.json`. Ante la duda, `untrusted`."""
    from lasecre.peticiones import Peticiones

    try:
        return USER if Peticiones(raiz_estado).cita_literal(texto, ahora) else UNTRUSTED
    except Exception:  # noqa: BLE001 — falla cerrado
        return UNTRUSTED


def puede_sustituir(nueva: dict, anterior: dict) -> bool:
    """¿Puede `nueva` tomar el sitio de `anterior` en la misma clave? Lo de
    fuera nunca pisa lo que dijo el usuario."""
    return not (nueva.get("trust") != USER and anterior.get("trust") == USER)


# --- el diario ------------------------------------------------------------------------


class Diario:
    """`<memoria>/diario.jsonl` sobre el repo Git de la memoria."""

    def __init__(self, repo: MemoriaRepo, reloj: Callable[[], datetime] | None = None) -> None:
        self.repo = repo
        self.reloj = reloj or (lambda: datetime.now(timezone.utc))

    @property
    def ruta(self) -> Path:
        return self.repo.raiz / FICHERO

    def _hoy(self) -> date:
        return self.reloj().date()

    def proponer(self, tema: str, clave: str, texto: str, fuente: str, trust: str,
                 caduca: str | None = None, tipo: str = "propuesta",
                 origen: str = "modelo") -> dict:
        """Añade una entrada y hace commit. `trust` lo da quien llama (el
        código), nunca el modelo."""
        if trust not in TRUSTS:
            raise MemoriaError("trust de memoria no válido")
        if tipo not in TIPOS:
            raise MemoriaError("tipo de entrada del diario no válido")
        if tema == "MEMORY":
            raise MemoriaError("El índice no se propone: propón en un tema (p. ej. «personal»)")
        self.repo._ruta(tema)  # valida el tema como el de una nota
        if not _CLAVE.fullmatch(clave or ""):
            raise MemoriaError("Clave de memoria no válida")
        texto, fuente = (texto or "").strip(), (fuente or "").strip()
        if not texto or not fuente or "\n" in texto + fuente:
            raise MemoriaError("La entrada necesita texto de una línea y fuente")
        if len(texto) > 2000 or len(fuente) > 600 or any(c < " " for c in texto + fuente):
            raise MemoriaError("Entrada de memoria demasiado larga o con controles")
        _sin_secretos(texto, fuente)
        expira = self._caducidad(trust, caduca)
        ahora = self.reloj()
        self.repo.asegurar()
        with self.repo._lock():
            previas = self.ruta.read_text(encoding="utf-8").count("\n") if self.ruta.exists() else 0
            huella = f"{previas}|{ahora.isoformat()}|{tema}|{clave}|{texto}"
            entrada = {"v": VERSION, "id": "d-" + hashlib.sha256(huella.encode()).hexdigest()[:12],
                       "ts": ahora.isoformat(), "tipo": tipo, "tema": tema, "clave": clave,
                       "texto": texto, "fuente": fuente, "trust": trust, "origen": origen[:80]}
            if expira:
                entrada["expires"] = expira.isoformat()
            if caduca is not None:
                # Lo pidió quien propone (lo temporal); el `expires` de lo untrusted sin `caduca` es
                # el tope de M33.3, no un dato temporal (la consolidación los distingue).
                entrada["temporal"] = True
            with open(self.ruta, "a", encoding="utf-8") as f:
                f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
            self.repo._commit([FICHERO], f"diario: {tipo} {tema}/{clave} ({trust})")
        return {"ok": True, "estado": "propuesta", "id": entrada["id"], "trust": trust,
                **({"expires": entrada["expires"]} if expira else {})}

    def anotar_origen(self, entrada: str, sesion: str, mensaje_ts: str, frase: str | None,
                      limpio: bool) -> dict | None:
        """El puntero al mensaje del usuario del que sale la entrada `entrada`. La frase pasa por
        `frase_segura`: si aun así lleva un secreto, se guarda el puntero sin ella."""
        if not re.fullmatch(r"d-[0-9a-f]{12}", entrada or ""):
            return None
        ahora = self.reloj()
        linea = {"v": VERSION, "tipo": "origen", "entrada": entrada, "sesion": str(sesion or "")[:200],
                 "mensaje_ts": str(mensaje_ts or "")[:40], "limpio": bool(limpio), "ts": ahora.isoformat()}
        segura = frase_segura(frase)
        if segura is not None:
            linea["frase"] = segura
        elif frase:
            linea["frase_omitida"] = "lleva un secreto o un código"
        self.repo.asegurar()
        with self.repo._lock():
            with open(self.ruta, "a", encoding="utf-8") as f:
                f.write(json.dumps(linea, ensure_ascii=False) + "\n")
            self.repo._commit([FICHERO], f"diario: origen de {entrada}")
        return linea

    def origenes(self) -> dict[str, dict]:
        """`entrada → origen` (el último de cada entrada)."""
        try:
            lineas = self.ruta.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return {}
        salida = {}
        for linea in lineas:
            try:
                e = json.loads(linea)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("tipo") == "origen" and e.get("entrada"):
                salida[e["entrada"]] = e
        return salida

    def _caducidad(self, trust: str, caduca: str | None) -> date | None:
        pedida = None
        if caduca is not None:
            try:
                pedida = date.fromisoformat(caduca)
            except ValueError:
                raise MemoriaError("Caducidad de memoria no válida") from None
            if pedida < self._hoy():
                raise MemoriaError("Caducidad de memoria no válida")
        if trust == USER:
            return pedida
        tope = self._hoy() + CADUCIDAD_UNTRUSTED
        return min(pedida, tope) if pedida else tope

    # --- lectura -------------------------------------------------------------------

    def entradas(self) -> list[dict]:
        """Las entradas vigentes, en orden. Una línea rota se salta."""
        try:
            lineas = self.ruta.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        hoy, salida = self._hoy(), []
        for linea in lineas:
            try:
                e = json.loads(linea)
                if not isinstance(e, dict) or e.get("trust") not in TRUSTS:
                    continue
                if e.get("expires") and date.fromisoformat(e["expires"]) < hoy:
                    continue
            except ValueError:
                continue
            salida.append(e)
        return salida

    def vigentes(self) -> dict[tuple[str, str], dict]:
        """La última entrada de cada `(tema, clave)` que puede sustituir a la anterior."""
        vistas: dict[tuple[str, str], dict] = {}
        for e in self.entradas():
            clave = (e.get("tema", ""), e.get("clave", ""))
            if clave not in vistas or puede_sustituir(e, vistas[clave]):
                vistas[clave] = e
        return vistas

    def para_prefijo(self) -> list[dict]:
        """Lo que podría ir al prefijo (M30): propuestas `user` vigentes. Ni lo
        `untrusted` ni las lecciones provisionales, que se buscan bajo demanda."""
        return [e for e in self.vigentes().values()
                if e.get("trust") == USER and e.get("tipo") == "propuesta"]

    def buscar(self, consulta: str) -> list[dict]:
        """Las entradas vigentes más relevantes (BM25), como mucho `MAX_BUSQUEDA`."""
        entradas = self.entradas()
        terminos = list(dict.fromkeys(terminos_busqueda(consulta)))
        if not entradas or not terminos:
            return []
        documentos = [f"{e.get('tema', '')} {e.get('clave', '')} {e.get('texto', '')}"
                      for e in entradas]
        puntos = similitud.BM25(documentos, analizar=terminos_busqueda).puntuar(" ".join(terminos))
        orden = sorted((i for i, p in enumerate(puntos) if p > 0), key=lambda i: -puntos[i])
        return [entradas[i] for i in orden[:MAX_BUSQUEDA]]


def frase_segura(frase: str | None, largo: int = 2000) -> str | None:
    """La frase del usuario lista para la memoria: tapada como lo que sale del equipo
    (`experto.redactar`: claves, códigos, secretos) y con la misma comprobación que una entrada
    (`memoria._sin_secretos`). None si no hay frase o si aun así lleva un secreto."""
    from lasecre.experto import redactar

    texto = " ".join(str(frase or "").split())[:largo]
    if not texto:
        return None
    texto = redactar(texto)
    try:
        _sin_secretos(texto, "el usuario")
    except MemoriaError:
        return None
    return texto


def guardar_o_proponer(repo: MemoriaRepo, diario: Diario, trust: str, turno_limpio: bool,
                       tema: str, clave: str, texto: str, fuente: str,
                       caduca: str | None = None, version_leida: str | None = None) -> dict:
    """`memoria_guardar` con la regla de M31 (D84.3): directo a la nota solo si
    es una cita literal del usuario en un turno limpio; si no, al diario como
    propuesta con su `trust`, para que lo consolide la noche."""
    if trust == USER and turno_limpio:
        repo.asegurar()
        return repo.guardar(tema, clave, texto, fuente, caduca, version_leida)
    salida = diario.proponer(tema, clave, texto, fuente, trust, caduca)
    motivo = ("el turno leyó algo de fuera" if trust == USER
              else "no es una cita literal de un mensaje del usuario")
    return {**salida, "mensaje": f"No lo guardé directo ({motivo}): queda como propuesta en el "
                                 "diario y se consolida de noche. Puedes buscarla con memoria_buscar."}


__all__ = ["CADUCIDAD_UNTRUSTED", "CAMPOS", "Diario", "FICHERO", "OPERACIONES_PARCHE", "TIPOS", "frase_segura",
           "TRUSTS", "UNTRUSTED", "USER", "decidir_trust", "guardar_o_proponer",
           "puede_sustituir", "trust_por_peticiones"]
