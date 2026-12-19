"""Notas Markdown con fuentes e historial Git privado, sin servicios externos.

**Commits aislados.** Cada escritura hace commit solo de los ficheros que toca
(`git commit -- <rutas>`): un cambio ajeno sin commitear en otro fichero del
repo ni se arrastra ni bloquea. Sí bloquea si el cambio pendiente es de la
propia nota, porque reescribirla haría commit de un retoque que nadie revisó.

**Búsqueda.** BM25 por nota (`similitud.BM25`) sobre `tokenizar_busqueda`, que
conserva cifras y códigos («429», «P3»), con raíz ligera para los plurales.
Con una o dos palabras en la consulta se piden todas; con más, dos tercios.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import parse_qs, urlsplit

from lasecre import similitud
from lasecre.util.fs import cerrojo


def _sin_secretos(texto, fuente):
    conjunto = texto + ' ' + fuente
    credencial = r'\b(?:password|pass|contrase[ñn]a|secret|seed|totp|otp|api[_ -]?key|token)\s*(?:[:=]|\bes\b|\bis\b)\s*\S+'
    if (re.search(credencial, conjunto, re.I) or re.search(r'(?<!\d)\d{6}(?!\d)', texto)
        or 'otpauth://' in conjunto.casefold() or 'PRIVATE KEY' in conjunto
        or re.search(r'\beyJ[\w-]+\.[\w-]+\.[\w-]+', conjunto)):
        raise MemoriaError('No se guardan credenciales ni códigos en la memoria')
    try:
        url = urlsplit(fuente)
    except ValueError:
        raise MemoriaError("Fuente de memoria no válida") from None
    host = (url.hostname or '').lower()
    if url.username or url.password or host.startswith(('login.', 'accounts.', 'sso.', 'auth.')):
        raise MemoriaError('Una pantalla de autenticación no es una fuente de memoria')
    if set(parse_qs(url.query)) & {'code', 'token', 'access_token', 'secret', 'otp', 'password', 'state', 'nonce'}:
        raise MemoriaError('La fuente contiene parámetros de autenticación')


def _normal(texto):
    """«Álvaro», «alvaro» y «ALVARO» se comparan igual: sin marcas combinantes y casefold."""
    return ''.join(c for c in unicodedata.normalize('NFKD', texto)
        if not unicodedata.combining(c)).casefold()


def _version(texto):
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


def _vigente(linea, hoy):
    caduca = re.search(r'; expires: (\d{4}-\d{2}-\d{2})\]', linea)
    return not (caduca and date.fromisoformat(caduca[1]) < hoy)


# Ficheros del repo que no son notas: el índice y el informe de la noche.
_NO_NOTAS = ('MEMORY.md', 'DREAMS.md')
# casos/ es la biblioteca de casos (lasecre/casos.py), con su búsqueda;
# propuestas/, sus propuestas a las fichas.
_OTRAS_CARPETAS = ('casos', 'propuestas')


def terminos_busqueda(texto):
    """Términos de `buscar`: los de `tokenizar_busqueda`, con raíz ligera en las
    palabras (no en los códigos) para que «práctica» encuentre «prácticas»."""
    return [similitud.raiz(t) if t.isalpha() else t for t in similitud.tokenizar_busqueda(texto)]


def _slug(texto, barras):
    plano = unicodedata.normalize('NFKD', str(texto or '').strip())
    plano = ''.join(c for c in plano if not unicodedata.combining(c)).lower()
    permitidos = r'[^a-z0-9_/-]+' if barras else r'[^a-z0-9_-]+'
    plano = re.sub(permitidos, '-', plano).strip('-/')
    plano = re.sub(r'-{2,}', '-', plano)
    return plano


def normalizar_tema(tema):
    """El tema como lo escribe un modelo («Fisioterapia Río», «Salud») en la forma de la memoria
    («fisioterapia-rio», «salud»). `MEMORY` se queda: el índice no es un tema, y lo dice el error."""
    if str(tema or '').strip().upper() == 'MEMORY':
        return 'MEMORY'
    return '/'.join(t for t in (_slug(p, False) for p in str(tema or '').split('/')) if t) or str(tema or '')


def normalizar_clave(clave):
    """La clave en la forma de la memoria («Pago Río» → «pago-rio»), como mucho 80 caracteres."""
    return (_slug(clave, False)[:80].strip('-') or str(clave or ''))


# El índice de una memoria que nace con la primera escritura (`MemoriaRepo.asegurar`).
INDICE_NUEVO = '# Memoria\n'


class MemoriaError(Exception):
    """Los errores nunca reproducen el contenido rechazado."""


class MemoriaRepo:
    def __init__(self, raiz: Path, hoy=date.today):
        self.raiz = Path(raiz)
        self.hoy = hoy

    def _git(self, *args):
        try:
            p = subprocess.run(['git', '-C', str(self.raiz), *args],
                capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            raise MemoriaError('Git de memoria no disponible') from None
        if p.returncode:
            raise MemoriaError('La operación Git de memoria falló')
        return p.stdout.strip()

    @contextmanager
    def _lock(self):
        self.raiz.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with cerrojo(self.raiz.parent / (self.raiz.name + '.lock')):
            yield

    def _commit(self, paths, mensaje='Actualizar memoria local'):
        """Commit solo de `paths`: lo demás del índice o del árbol se queda como estaba."""
        self._git('add', '--', *paths)
        self._git('-c', 'user.name=La secre', '-c', 'user.email=secre@localhost',
            '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', mensaje, '--', *paths)

    def _pendiente(self, *paths):
        """¿Alguna de estas rutas tiene cambios sin commitear (o sin rastrear)?"""
        return bool(self._git('status', '--porcelain', '--untracked-files=all', '--', *paths))

    def temas(self):
        """Los temas de las notas, en orden de ruta: sin el índice, el informe,
        los casos, las propuestas ni nada de `.git`."""
        for ruta in sorted(self.raiz.rglob('*.md')):
            partes = ruta.relative_to(self.raiz).parts
            if ('.git' in partes or partes[0] in _OTRAS_CARPETAS or len(partes) == 1
                    and ruta.name in _NO_NOTAS or ruta.is_symlink()):
                continue
            yield str(ruta.relative_to(self.raiz).with_suffix(''))

    def inicializar(self, indice: str):
        with self._lock():
            if (self.raiz / '.git').exists():
                return
            if self.raiz.exists() and any(self.raiz.iterdir()):
                raise MemoriaError('La memoria necesita un directorio vacío')
            self.raiz.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._git('init', '--quiet')
            self._escribir(self.raiz / 'MEMORY.md', indice)
            self._commit(['MEMORY.md'])

    def asegurar(self):
        """La memoria existe (repo Git con su índice). Una instancia del núcleo no pasa por
        `scripts/secre-memoria.py`: la crea su primera escritura."""
        if not (self.raiz / '.git').exists():
            self.inicializar(INDICE_NUEVO)

    def _ruta(self, tema):
        if tema != 'MEMORY' and not re.fullmatch(r'[a-z][a-z0-9_-]*(?:/[a-z][a-z0-9_-]*)*', tema):
            raise MemoriaError('Tema de memoria no válido: en minúsculas, sin acentos ni espacios '
                               '(p. ej. «personal», «salud», «personal/medicos»)')
        ruta = self.raiz / (tema + '.md')
        if not ruta.resolve().is_relative_to(self.raiz.resolve()):
            raise MemoriaError('La nota sale de la memoria')
        if ruta.is_symlink():
            raise MemoriaError('La nota no puede ser un enlace de fichero')
        return ruta

    def _escribir(self, ruta, texto):
        ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(ruta, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(texto)

    def _conflicto(self, tema, crudo, motivo):
        """No se escribe: se devuelve la nota actual para fusionar y reintentar."""
        return {'ok': False, 'estado': 'conflicto', 'motivo': motivo,
            'actual': self._filtrar(crudo)[:8000], 'version': _version(crudo)}

    def guardar(self, tema, clave, texto, fuente, caduca=None, version_leida=None):
        if tema == 'MEMORY':
            raise MemoriaError('El índice es breve y se mantiene al guardar notas: guarda en un tema '
                               '(p. ej. «personal»)')
        ruta = self._ruta(tema)
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,79}', clave):
            raise MemoriaError('Clave de memoria no válida')
        if not texto.strip() or not fuente.strip() or '\n' in texto + fuente:
            raise MemoriaError('La entrada necesita texto de una línea y fuente')
        if len(texto) > 2000 or len(fuente) > 600 or any(c < ' ' for c in texto + fuente):
            raise MemoriaError('Entrada de memoria demasiado larga o con controles')
        if any(c in fuente for c in ('[', ']', ';')) or '[id:' in texto or '[source:' in texto:
            raise MemoriaError('Metadatos de memoria no válidos')
        _sin_secretos(texto, fuente)
        if caduca is not None:
            try:
                if date.fromisoformat(caduca) < self.hoy():
                    raise ValueError
            except ValueError:
                raise MemoriaError('Caducidad de memoria no válida') from None
        with self._lock():
            if self._pendiente(str(ruta.relative_to(self.raiz)), 'MEMORY.md'):
                raise MemoriaError('Hay cambios pendientes en la memoria; revisarlos antes de guardar')
            crudo = ruta.read_text() if ruta.exists() else ''
            anterior = crudo or '# ' + tema + '\n\n'
            marca = '[id: ' + clave + ';'
            lineas = [l for l in anterior.splitlines() if marca not in l]
            meta = f'id: {clave}; source: {fuente}; added: {self.hoy().isoformat()}'
            if caduca: meta += '; expires: ' + caduca
            entrada = f'- {texto.strip()} [{meta}]'
            if entrada in anterior.splitlines():
                return {'ok': True, 'cambio': False}
            if version_leida is not None and version_leida != _version(crudo):
                return self._conflicto(tema, crudo, 'La nota cambió desde que la leíste')
            if version_leida is None and any(marca in l and _vigente(l, self.hoy())
                    for l in anterior.splitlines()):
                return self._conflicto(tema, crudo, 'La clave ya existe; léela y guarda con su versión')
            nuevo = '\n'.join(lineas).rstrip() + '\n' + entrada + '\n'
            indice = self.raiz / 'MEMORY.md'
            contenido_indice = indice.read_text()
            enlace = '[[' + tema + ']]'
            indice_nuevo = contenido_indice.rstrip() + '\n- ' + enlace + '\n'
            if enlace not in contenido_indice and len(indice_nuevo) > 1600:
                raise MemoriaError('El índice debe seguir siendo breve; agrupar las notas')
            self._escribir(ruta, nuevo)
            paths = [str(ruta.relative_to(self.raiz))]
            if enlace not in contenido_indice:
                self._escribir(indice, indice_nuevo)
                paths.append('MEMORY.md')
            self._commit(paths)
            return {'ok': True, 'cambio': True, 'version': _version(nuevo)}

    def entrada(self, tema, clave):
        """La línea vigente de una clave y la versión de su nota, o None."""
        ruta = self._ruta(tema)
        crudo = ruta.read_text() if ruta.exists() else ''
        marca = '[id: ' + clave + ';'
        for linea in crudo.splitlines():
            if marca in linea and _vigente(linea, self.hoy()):
                return {'linea': linea, 'version': _version(crudo)}
        return None

    def olvidar(self, tema, clave, version_leida):
        """Retira una entrada con su commit. Quien llama ya tiene el sí de la persona."""
        if tema == 'MEMORY':
            raise MemoriaError('El índice no se olvida por entradas')
        ruta = self._ruta(tema)
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,79}', clave):
            raise MemoriaError('Clave de memoria no válida')
        with self._lock():
            if self._pendiente(str(ruta.relative_to(self.raiz))):
                raise MemoriaError('Hay cambios pendientes en la memoria; revisarlos antes de olvidar')
            crudo = ruta.read_text() if ruta.exists() else ''
            marca = '[id: ' + clave + ';'
            if marca not in crudo:
                return {'ok': False, 'estado': 'no_existe'}
            if version_leida is not None and version_leida != _version(crudo):
                return self._conflicto(tema, crudo, 'La nota cambió desde que se aprobó olvidar')
            nuevo = '\n'.join(l for l in crudo.splitlines() if marca not in l).rstrip() + '\n'
            self._escribir(ruta, nuevo)
            self._commit([str(ruta.relative_to(self.raiz))], f'olvidar {tema}/{clave}')
            return {'ok': True, 'cambio': True, 'version': _version(nuevo)}

    def _filtrar(self, crudo):
        return '\n'.join(l for l in crudo.splitlines() if _vigente(l, self.hoy()))

    def leer(self, tema):
        ruta = self._ruta(tema)
        crudo = ruta.read_text() if ruta.exists() else ''
        texto = self._filtrar(crudo)
        return {'ok': True, 'tema': tema, 'texto': texto[:8000], 'version': _version(crudo),
            'enlaces': re.findall(r'\[\[([a-z][a-z0-9_/-]*)\]\]', texto)}

    def purgar_caducados(self, simular=False):
        """Borra de disco las entradas con `expires:` vencido, en un solo commit.

        Devuelve las `purgadas` (tema y clave) y las notas `omitidas` por tener
        cambios sin commitear. Con `simular`, solo dice qué purgaría: no escribe
        ni toma el cerrojo. Volver a llamarla no cambia nada."""
        if simular:
            return self._purgar(escribir=False)
        with self._lock():
            return self._purgar(escribir=True)

    def _purgar(self, escribir):
        hoy = self.hoy()
        purgadas, omitidas, paths, nuevos = [], [], [], {}
        for tema in self.temas():
            ruta = self.raiz / (tema + '.md')
            crudo = ruta.read_text()
            vencidas = [l for l in crudo.splitlines() if not _vigente(l, hoy)]
            if not vencidas:
                continue
            relativa = str(ruta.relative_to(self.raiz))
            if escribir and self._pendiente(relativa):
                omitidas.append(tema)
                continue
            for linea in vencidas:
                clave = re.search(r'\[id: ([a-z][a-z0-9_-]*);', linea)
                purgadas.append({'tema': tema, 'clave': clave[1] if clave else ''})
            nuevos[ruta] = '\n'.join(l for l in crudo.splitlines() if _vigente(l, hoy)).rstrip() + '\n'
            paths.append(relativa)
        if escribir and paths:
            for ruta, texto in nuevos.items():
                self._escribir(ruta, texto)
            self._commit(paths, f'purgar {len(purgadas)} caducadas')
        return {'ok': True, 'cambio': bool(escribir and paths), 'purgadas': purgadas,
                'omitidas': omitidas}

    def buscar(self, consulta):
        """Las notas más relevantes (BM25), como mucho ocho, sin las caducadas."""
        terminos = list(dict.fromkeys(terminos_busqueda(consulta)))
        if not terminos:
            return {'ok': True, 'notas': []}
        notas = [self.leer(tema) for tema in self.temas()]
        if not notas:
            return {'ok': True, 'notas': []}
        documentos = [n['texto'] for n in notas]
        bm25 = similitud.BM25(documentos, analizar=terminos_busqueda)
        puntos = bm25.puntuar(' '.join(terminos))
        # Con una o dos palabras se piden todas (como antes); con más, dos
        # tercios, para que una pregunta dicha con frase entera encuentre algo.
        minimo = len(terminos) if len(terminos) <= 2 else math.ceil(len(terminos) * 2 / 3)
        elegidas = []
        for i, (nota, texto) in enumerate(zip(notas, documentos)):
            presentes = set(terminos_busqueda(texto))
            if puntos[i] > 0 and sum(t in presentes for t in terminos) >= minimo:
                elegidas.append(i)
        elegidas.sort(key=lambda i: -puntos[i])
        return {'ok': True, 'notas': [notas[i] for i in elegidas[:8]]}
