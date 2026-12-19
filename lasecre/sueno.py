"""El sueño de la memoria: consolidación nocturna, determinista y sin modelo.

Lo lanza a las 04:45 `scripts/secre-sueno.py` (timer
`secretaria-upc-sueno.timer`). Sin GPU y sin llamadas a ningún LLM:

- **Purga** las entradas con `expires:` vencido (`MemoriaRepo.purgar_caducados`,
  un commit aislado). Una nota con cambios sin commitear se salta y se avisa.
- **Duplicados**: exactos (los mismos términos y cifras) y casi duplicados
  (trigramas con `similitud.UMBRAL` o más y las mismas cifras), en todo el repo.
  Solo se informan: fusionarlos es decisión de la persona.
- **Contradicciones**, solo dentro de un mismo tema y con heurísticas
  conservadoras: la misma clave dos veces con textos distintos; la misma frase
  con otras fechas o cifras (con los mismos identificadores: «P1» y «P2», o
  «tarea 1» y «tarea 2», son cosas distintas, no una contradicción); o la
  misma frase afirmada y negada.
- **Índice**: enlaces `[[tema]]` de `MEMORY.md` a notas que no existen y notas
  sin entrada en el índice.
- **Casos**: borradores sin usar con más de `DIAS_BORRADOR` días e ilegibles.

**DREAMS.md** va al directorio de estado (`~/.local/state/secretaria-upc`),
junto a `memoria/` y no dentro: es un informe que se reescribe cada noche, no
un recuerdo. Dentro del repo haría un commit diario que no aporta historia, y
podría acabar en la búsqueda o en el contexto (por si acaso, `MemoriaRepo`
tampoco lo trata como nota).

Solo hay aviso (grupo `caja`, urgencia `baja`, uno al día) si algo pide a la persona:
contradicciones, notas retocadas sin commit, casos ilegibles o errores. Con
`simular` no se escribe nada: ni memoria, ni DREAMS.md, ni avisos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path
import re

from lasecre import similitud
from lasecre.memoria import MemoriaError, MemoriaRepo, _vigente
from lasecre.util.fs import escribir_atomico

DIAS_BORRADOR = 30
MAX_LISTA = 12
FICHERO = 'DREAMS.md'
# Con esto o más, dos frases sin sus negaciones son la misma.
UMBRAL_NEGACION = 0.9

_ENTRADA = re.compile(r'- (?P<texto>.+?) \[id: (?P<clave>[a-z][a-z0-9_-]*); source: [^\]]*?;'
                      r' added: \d{4}-\d{2}-\d{2}(?:; expires: \d{4}-\d{2}-\d{2})?\]\s*')
_ENLACE = re.compile(r'\[\[([a-z][a-z0-9_/-]*)\]\]')
_NEGACIONES = frozenset({'no', 'nunca', 'jamas', 'tampoco', 'ningun', 'ninguna', 'ninguno', 'ni'})
# «tarea 1», «práctica 3», «ejercicio #2»: el número es parte del nombre.
_NUMERADO = re.compile(r'\b(practica|tarea|ejercicio|entrega|lab|laboratorio|parte|tema|sesion|'
                       r'modulo|parcial|examen|fase|ola|frente|grupo|aula|planta|version)\s*#?\s*(\d{1,3})\b')
# Un identificador mezcla letras y cifras: «P3», «v2», «A5», «gpt5».
_IDENTIFICADOR = re.compile(r'\b(?=[a-z0-9]*[a-z])(?=[a-z0-9]*\d)[a-z0-9]+\b')
_CIFRA = re.compile(r'\d+(?:[-/.:,]\d+)*')


@dataclass
class _Entrada:
    tema: str
    clave: str
    texto: str
    terminos: tuple
    identificadores: frozenset
    cifras: tuple
    negada: bool
    sin_negar: str
    trigramas: set

    @property
    def nombre(self) -> str:
        return f'{self.tema}/{self.clave}'


def _entrada(tema: str, linea: str) -> _Entrada | None:
    m = _ENTRADA.fullmatch(linea.strip())
    if not m:
        return None
    texto = m['texto'].strip()
    bajo = _NUMERADO.sub(r'\1\2', similitud._sin_acentos(texto).lower())
    identificadores = frozenset(_IDENTIFICADOR.findall(bajo))
    cifras = tuple(sorted(_CIFRA.findall(_IDENTIFICADOR.sub(' ', bajo))))
    terminos = tuple(similitud.tokenizar_busqueda(texto, vacias=()))
    negaciones = sum(t in _NEGACIONES for t in terminos)
    return _Entrada(tema=tema, clave=m['clave'], texto=texto, terminos=terminos,
                    identificadores=identificadores, cifras=cifras, negada=negaciones % 2 == 1,
                    sin_negar=' '.join(t for t in terminos if t not in _NEGACIONES),
                    trigramas=similitud.trigramas(texto))


@dataclass
class Informe:
    fecha: date
    simulado: bool
    purgadas: list = field(default_factory=list)
    omitidas: list = field(default_factory=list)
    duplicados: list = field(default_factory=list)
    contradicciones: list = field(default_factory=list)
    enlaces_rotos: list = field(default_factory=list)
    sin_indice: list = field(default_factory=list)
    borradores_viejos: list = field(default_factory=list)
    casos_ilegibles: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    con_modelo: str = ''   # las líneas de la capa 2 y 3 (lasecre.consolidacion), si las hubo

    def requiere_atencion(self) -> bool:
        """Lo que pide a la persona mirar algo; el resto queda en DREAMS.md."""
        return bool(self.contradicciones or self.omitidas or self.casos_ilegibles or self.errores)


def _comparar(a: _Entrada, b: _Entrada) -> tuple[str, str] | None:
    """`('contradiccion' | 'duplicado', motivo o tipo)` o None. Conservadora: ante
    la duda, nada."""
    mismo_tema = a.tema == b.tema
    if mismo_tema and a.clave == b.clave:
        if a.terminos == b.terminos and a.cifras == b.cifras:
            return 'duplicado', 'exacto'
        return 'contradiccion', 'misma clave con dos valores'
    if a.terminos == b.terminos and a.cifras == b.cifras:
        return 'duplicado', 'exacto'
    if a.identificadores != b.identificadores:
        return None
    parecido = similitud.jaccard(a.trigramas, b.trigramas)
    if mismo_tema and a.negada != b.negada and a.cifras == b.cifras and len(a.sin_negar.split()) >= 2:
        if similitud.parecido(a.sin_negar, b.sin_negar) >= UMBRAL_NEGACION:
            return 'contradiccion', 'afirmación y negación'
    if parecido < similitud.UMBRAL or a.negada != b.negada:
        return None
    if a.cifras != b.cifras:
        if mismo_tema and a.cifras and b.cifras:
            return 'contradiccion', 'la misma frase con otras cifras'
        return None
    return 'duplicado', 'casi'


def _entradas(repo: MemoriaRepo, hoy: date) -> list[_Entrada]:
    salida = []
    for tema in repo.temas():
        for linea in (repo.raiz / (tema + '.md')).read_text().splitlines():
            if _vigente(linea, hoy):
                e = _entrada(tema, linea)
                if e is not None:
                    salida.append(e)
    return salida


def _corto(texto: str, n: int = 90) -> str:
    return texto if len(texto) <= n else texto[:n - 1].rstrip() + '…'


def revisar_entradas(entradas: list[_Entrada], informe: Informe) -> None:
    for a, b in combinations(entradas, 2):
        if b.nombre < a.nombre:
            a, b = b, a
        resultado = _comparar(a, b)
        if resultado is None:
            continue
        clase, motivo = resultado
        if clase == 'duplicado':
            informe.duplicados.append({'a': a.nombre, 'b': b.nombre, 'tipo': motivo})
        else:
            informe.contradicciones.append({'tema': a.tema, 'a': a.nombre, 'b': b.nombre, 'motivo': motivo,
                                            'texto_a': _corto(a.texto), 'texto_b': _corto(b.texto)})


def revisar_indice(repo: MemoriaRepo, informe: Informe) -> None:
    indice = repo.raiz / 'MEMORY.md'
    texto = indice.read_text() if indice.exists() else ''
    enlaces = list(dict.fromkeys(_ENLACE.findall(texto)))
    temas = list(repo.temas())
    informe.enlaces_rotos = [e for e in enlaces if e not in temas]
    informe.sin_indice = [t for t in temas if t not in enlaces]


def revisar_casos(repo: MemoriaRepo, hoy: date, informe: Informe) -> None:
    from lasecre.casos import BibliotecaCasos

    casos, ilegibles = BibliotecaCasos(repo)._todos()
    informe.casos_ilegibles = ilegibles
    limite = hoy - timedelta(days=DIAS_BORRADOR)
    for caso in casos:
        meta = caso.meta
        try:
            creado = date.fromisoformat(str(meta.get('creado') or '')[:10])
        except ValueError:
            continue
        if meta.get('estado') == 'borrador' and not meta.get('usos') and creado <= limite:
            informe.borradores_viejos.append({'id': caso.id, 'titulo': _corto(str(meta.get('titulo', '')), 70),
                                              'creado': creado.isoformat()})


def consolidar(memoria: Path, hoy: date, simular: bool = False) -> Informe:
    """Una pasada completa sobre el repo de la memoria. Con `simular`, solo lee."""
    repo = MemoriaRepo(Path(memoria), hoy=lambda: hoy)
    informe = Informe(fecha=hoy, simulado=simular)
    if not (repo.raiz / '.git').exists():
        informe.errores.append('la memoria no está inicializada')
        return informe
    try:
        purga = repo.purgar_caducados(simular=simular)
        informe.purgadas, informe.omitidas = purga['purgadas'], purga['omitidas']
    except MemoriaError as exc:
        informe.errores.append(f'purga: {exc}')
    pasos = (('duplicados', lambda: revisar_entradas(_entradas(repo, hoy), informe)),
             ('índice', lambda: revisar_indice(repo, informe)),
             ('casos', lambda: revisar_casos(repo, hoy, informe)))
    for nombre, paso in pasos:
        try:
            paso()
        except (OSError, UnicodeDecodeError, MemoriaError) as exc:
            informe.errores.append(f'{nombre}: {type(exc).__name__}')
    return informe


def _lista(nombres: list[str]) -> str:
    resto = len(nombres) - MAX_LISTA
    return ', '.join(nombres[:MAX_LISTA]) + (f' y {resto} más' if resto > 0 else '')


def _contradicciones(informe: Informe) -> list[str]:
    return [f'- {c["a"]} ↔ {c["b"]} ({c["motivo"]}): «{c["texto_a"]}» / «{c["texto_b"]}»'
            for c in informe.contradicciones[:MAX_LISTA]]


def texto(informe: Informe) -> str:
    """El informe compacto de DREAMS.md (y de `--dry-run`)."""
    lineas = [f'# Sueño de la memoria — {informe.fecha.isoformat()}'
              + (' (simulado: no se ha escrito nada)' if informe.simulado else ''), '']
    verbo = 'se purgarían' if informe.simulado else 'purgadas'
    lineas.append(f'- Caducadas {verbo}: {len(informe.purgadas)}'
                  + (f' ({_lista([p["tema"] + "/" + p["clave"] for p in informe.purgadas])})'
                     if informe.purgadas else ''))
    if informe.omitidas:
        lineas.append(f'- Notas con cambios sin commitear (no se purgan): {_lista(informe.omitidas)}')
    exactos = [d for d in informe.duplicados if d['tipo'] == 'exacto']
    lineas.append(f'- Duplicados: {len(exactos)} exactos, {len(informe.duplicados) - len(exactos)} casi')
    lineas += [f'  - {d["a"]} = {d["b"]} ({d["tipo"]})' for d in informe.duplicados[:MAX_LISTA]]
    lineas.append(f'- Posibles contradicciones: {len(informe.contradicciones)}')
    lineas += ['  ' + l for l in _contradicciones(informe)]
    lineas.append(f'- Índice: {len(informe.enlaces_rotos)} enlaces rotos, '
                  f'{len(informe.sin_indice)} notas sin entrada')
    if informe.enlaces_rotos:
        lineas.append(f'  - rotos: {_lista(["[[" + e + "]]" for e in informe.enlaces_rotos])}')
    if informe.sin_indice:
        lineas.append(f'  - sin entrada: {_lista(informe.sin_indice)}')
    lineas.append(f'- Casos: {len(informe.borradores_viejos)} borradores sin usar desde hace más de '
                  f'{DIAS_BORRADOR} días, {len(informe.casos_ilegibles)} ilegibles')
    lineas += [f'  - {b["id"]}: {b["titulo"]}' for b in informe.borradores_viejos[:MAX_LISTA]]
    if informe.casos_ilegibles:
        lineas.append(f'  - ilegibles: {_lista(informe.casos_ilegibles)}')
    if informe.errores:
        lineas.append(f'- Errores: {"; ".join(informe.errores)}')
    return '\n'.join(lineas) + '\n'


# Cada paso del sueño dicho como lo que no se ha podido hacer. La excepción
# se queda en DREAMS.md (`texto`), no en el aviso.
_PASOS = {'purga': 'limpiar las notas caducadas', 'duplicados': 'buscar notas repetidas',
          'índice': 'revisar el índice', 'casos': 'revisar los casos',
          'consolidación': 'llevar a la memoria lo propuesto hoy'}
_POR_QUE = {'git status sucio': 'porque hay cambios sin guardar en git'}


def _error_en_frase(error: str) -> str:
    """«purga: git status sucio» → «limpiar las notas caducadas porque hay
    cambios sin guardar en git»; «casos: OSError» → «revisar los casos»."""
    paso, _, motivo = error.partition(': ')
    if paso not in _PASOS:
        return error
    return _PASOS[paso] + (f' {_POR_QUE[motivo.strip()]}' if motivo.strip() in _POR_QUE else '')


def _cuantos(n: int, uno: str, varios: str) -> str:
    return uno if n == 1 else f'{n} {varios}'


def evento(informe: Informe) -> dict | None:
    """El aviso del día (para `eventos.Evento.desde_dict`), o None si no hay
    nada que pida a la persona."""
    if not informe.requiere_atencion():
        return None
    partes = []
    if informe.contradicciones:
        partes.append(_cuantos(len(informe.contradicciones), 'una posible contradicción',
                               'posibles contradicciones'))
    if informe.omitidas:
        partes.append(_cuantos(len(informe.omitidas), 'una nota sin guardar en git',
                               'notas sin guardar en git'))
    if informe.casos_ilegibles:
        partes.append(_cuantos(len(informe.casos_ilegibles), 'un caso que no se puede leer',
                               'casos que no se pueden leer'))
    if informe.errores:
        partes.append(_cuantos(len(informe.errores), 'un fallo', 'fallos'))
    detalle = [f'• Se contradicen dos notas: «{c["texto_a"]}» frente a «{c["texto_b"]}» '
               f'({c["a"]} y {c["b"]}).' for c in informe.contradicciones[:MAX_LISTA]]
    if informe.omitidas:
        detalle.append(f'• Falta guardar en git {_lista(informe.omitidas)}.')
    if informe.casos_ilegibles:
        detalle.append(f'• No puedo leer {_lista(informe.casos_ilegibles)}.')
    if informe.errores:
        detalle.append(f'• No he podido {" ni ".join(_error_en_frase(e) for e in informe.errores)}.')
    detalle.append(f'El informe completo está en {FICHERO}.')
    titulo = 'Al revisar tu memoria he encontrado ' + (
        ', '.join(partes[:-1]) + ' y ' + partes[-1] if len(partes) > 1 else partes[0])
    return {'clave': f'sueno:{_huella(informe)}', 'origen': 'sueno', 'grupo': 'caja',
            'urgencia': 'baja', 'titulo': titulo[:200],
            'detalle_md': '\n'.join(detalle)[:4000]}


def _huella(informe: Informe) -> str:
    """La clave del aviso sale de lo que se avisa, no del día: la misma
    contradicción noche tras noche es el mismo aviso (el Repartidor no lo
    repite) y una nueva vuelve a sonar."""
    import hashlib
    import json

    contenido = {
        'contradicciones': sorted([str(c.get('tema')), str(c.get('a')), str(c.get('b')),
                                   str(c.get('motivo'))] for c in informe.contradicciones),
        'omitidas': sorted(map(str, informe.omitidas)),
        'ilegibles': sorted(map(str, informe.casos_ilegibles)),
        'errores': sorted(map(str, informe.errores)),
    }
    crudo = json.dumps(contenido, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(crudo).hexdigest()[:12]


def escribir(estado: Path, contenido: str) -> Path:
    """Reescribe DREAMS.md en el directorio de estado, solo para el usuario."""
    estado = Path(estado)
    estado.mkdir(mode=0o700, parents=True, exist_ok=True)
    ruta = estado / FICHERO
    escribir_atomico(ruta, contenido)
    return ruta


def ejecutar(memoria: Path, estado: Path, hoy: date, simular: bool = False, emitir=None,
             con_modelo=None) -> Informe:
    """Consolida, deja DREAMS.md y, si hace falta, emite el aviso con
    `emitir(dict)`. Con `simular` no escribe ni emite nada.

    `con_modelo()`: las capas 2 y 3 de M31 (`lasecre.consolidacion`), después de esta; su
    resumen va a DREAMS.md. Sus tarjetas salen por las aprobaciones, no por el aviso."""
    informe = consolidar(memoria, hoy, simular=simular)
    extra = ""
    if con_modelo is not None:
        from lasecre import consolidacion

        try:
            extra = consolidacion.texto(con_modelo())
        except Exception as exc:  # noqa: BLE001 — la capa 1 ya está hecha
            informe.errores.append(f'consolidación: {type(exc).__name__}')
    informe.con_modelo = extra
    if simular:
        return informe
    escribir(estado, texto(informe) + extra)
    aviso = evento(informe)
    if aviso is not None and emitir is not None:
        emitir(aviso)
    return informe


__all__ = ['DIAS_BORRADOR', 'FICHERO', 'Informe', 'consolidar', 'ejecutar', 'escribir', 'evento',
           'revisar_casos', 'revisar_entradas', 'revisar_indice', 'texto']
