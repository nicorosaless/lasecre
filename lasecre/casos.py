"""Biblioteca de casos resueltos, estilo CBR (plan-secre-una, sección 5).

Un caso es un problema que ya se resolvió, con lo que se intentó, lo que
funcionó y cuándo no aplica. Se recupera para un problema nuevo, se reutiliza
o se adapta, y lo que pasa después se retiene en el mismo fichero
(`## Variantes`, `## Historial`). Fase 10: formato, buscar y guardar. Fase
11: `BibliotecaCasos.resultado` (`casos_resultado`) y la máquina de estados
(`siguiente_estado`).

Aquí queda lo que sirven las cuatro herramientas `casos_*`, que también usan
los agentes de la caja (`TOOLS_GLOBALES`). El resto del sistema (el bloque
automático del turno y del encargo, la retención al acabar un hilo, las
propuestas a las fichas, `/casos` y el repaso semanal) salió al laboratorio
(`casos_lab/`) en el paso 3 del plan de reducción.

**Dónde vive.** En el repo git privado de la memoria de la persona, en
`casos/AAAA/<id>.md`, con el mismo cerrojo, el mismo commit por escritura y el
mismo filtro de secretos y códigos que las notas (`memoria.py`). No va al
repo del producto: aquí solo hay casos inventados (`config/casos-semilla/`).

**Formato.** Una cabecera `---` con `clave: valor` y listas `[a, b]` en una
línea, y secciones `## Título`. Se lee y se escribe sin perder nada: lo que
no se toca se reproduce byte a byte (comentarios `  # …`, líneas en blanco,
secciones o claves que alguien añadió a mano). Cambiar un campo reescribe solo
su línea. `docs/casos-secre.md` lo explica para editarlo a mano.

**Búsqueda.** BM25 con campos ponderados (título ×3, problema ×2, etiquetas
×2, contexto ×1) sobre raíces de palabra sin palabras vacías y con unos pocos
sinónimos, más trigramas del título para las erratas (5.2). Los códigos
(«429», «P3») cuentan como términos (`similitud.tokenizar_busqueda`). Todo en
memoria en cada llamada: con menos de mil casos son milisegundos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
from pathlib import Path
import re

from lasecre import similitud
from lasecre.memoria import MemoriaError, MemoriaRepo, _sin_secretos

CAMPOS = ('id', 'titulo', 'estado', 'ambito', 'proyecto', 'etiquetas', 'herramientas',
          'creado', 'ultima_vez', 'usos', 'aciertos', 'fallos', 'fuente')
SECCIONES = ('Problema', 'Contexto', 'Qué se intentó', 'Qué funcionó', 'Resultado',
             'Cuándo no aplica', 'Variantes', 'Historial')
ESTADOS = ('borrador', 'vigente', 'en-revision', 'retirado')
_ENTEROS = frozenset({'usos', 'aciertos', 'fallos'})
_LISTAS = frozenset({'etiquetas', 'herramientas'})

# Con esta similitud o más (trigramas de título + problema), un caso nuevo es
# el mismo problema que uno guardado: se añade como variante (5.5).
UMBRAL_FUSION = 0.6

_ID = re.compile(r'\d{4}-\d{2}-\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*')
_SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
_LINEA_META = re.compile(r'(?P<clave>[a-z_]+):(?P<resto>.*)')
# Un comentario necesita espacio, «#» y espacio: «PR #12» sigue siendo valor.
_COMENTARIO = re.compile(r'(?P<valor>.*?)(?P<com>\s+#(?:\s.*)?)?')
_TITULO_SECCION = re.compile(r'^## (?!#)(.*)$', re.M)
_MAX_CAMPO = 2000
_MAX_CASO = 12000


class CasoError(Exception):
    """Como en la memoria, el mensaje nunca reproduce el contenido rechazado."""


# --- formato ------------------------------------------------------------------------


def _valor(clave: str, crudo: str):
    crudo = crudo.strip()
    if clave in _LISTAS or (crudo.startswith('[') and crudo.endswith(']')):
        dentro = crudo[1:-1] if crudo.startswith('[') and crudo.endswith(']') else crudo
        return [p.strip() for p in dentro.split(',') if p.strip()]
    if clave in _ENTEROS and crudo.isdigit():
        return int(crudo)
    return crudo


def _formatear(valor) -> str:
    if isinstance(valor, (list, tuple)):
        return '[' + ', '.join(valor) + ']'
    return str(valor)


@dataclass
class _Seccion:
    titulo: str
    linea: str        # «## Título» tal cual, con su salto
    contenido: str    # todo hasta el siguiente título, tal cual


@dataclass
class Caso:
    """Un fichero de caso. Guarda el texto crudo y lo edita por líneas."""

    cabecera: list[str]
    preambulo: str
    trozos: list[_Seccion]
    ruta: Path | None = field(default=None, compare=False)
    cierre: str = '\n---\n'   # «\n---» si el fichero acaba en la cabecera

    @classmethod
    def desde_texto(cls, texto: str, ruta: Path | None = None) -> 'Caso':
        if not texto.startswith('---\n'):
            raise CasoError('Un caso empieza con una cabecera ---')
        fin, cierre = texto.find('\n---\n', 3), '\n---\n'
        if fin < 0:
            fin, cierre = len(texto) - 4, '\n---'
            if not texto.endswith('\n---') or fin < 3:
                raise CasoError('La cabecera del caso no se cierra con ---')
        cuerpo = texto[fin + len(cierre):]
        cabecera = texto[4:fin].split('\n') if fin > 4 else []
        titulos = list(_TITULO_SECCION.finditer(cuerpo))
        preambulo = cuerpo[:titulos[0].start()] if titulos else cuerpo
        trozos = []
        for i, m in enumerate(titulos):
            fin_linea = cuerpo.find('\n', m.start())
            fin_linea = len(cuerpo) if fin_linea < 0 else fin_linea + 1
            siguiente = titulos[i + 1].start() if i + 1 < len(titulos) else len(cuerpo)
            trozos.append(_Seccion(m.group(1).strip(), cuerpo[m.start():fin_linea],
                                   cuerpo[fin_linea:siguiente]))
        return cls(cabecera, preambulo, trozos, ruta, cierre)

    @classmethod
    def nuevo(cls, *, id: str, titulo: str, problema: str, que_funciono: str, fuente: str,
              hoy: date, contexto: str = '', que_se_intento: str = '', resultado: str = '',
              cuando_no_aplica: str = '', ambito: str | None = None, proyecto: str | None = None,
              etiquetas=(), herramientas=(), estado: str = 'borrador') -> 'Caso':
        meta = {'id': id, 'titulo': titulo, 'estado': estado, 'ambito': ambito,
                'proyecto': proyecto, 'etiquetas': list(etiquetas),
                'herramientas': list(herramientas), 'creado': hoy.isoformat(),
                'ultima_vez': hoy.isoformat(), 'usos': 0, 'aciertos': 0, 'fallos': 0,
                'fuente': fuente}
        lineas = [f'{k}: {_formatear(v)}' for k, v in meta.items() if v is not None]
        secciones = {'Problema': problema, 'Contexto': contexto, 'Qué se intentó': que_se_intento,
                     'Qué funcionó': que_funciono, 'Resultado': resultado,
                     'Cuándo no aplica': cuando_no_aplica,
                     'Historial': f'- {hoy.isoformat()} · resuelto · {fuente}'}
        cuerpo = '\n'.join(f'## {t}\n{secciones[t].strip()}\n' for t in SECCIONES
                           if (secciones.get(t) or '').strip())
        return cls.desde_texto('---\n' + '\n'.join(lineas) + '\n---\n\n' + cuerpo)

    # lectura

    def texto(self) -> str:
        cuerpo = self.preambulo + ''.join(s.linea + s.contenido for s in self.trozos)
        cierre = '\n---\n' if cuerpo else self.cierre
        return '---\n' + '\n'.join(self.cabecera) + cierre + cuerpo

    @property
    def meta(self) -> dict:
        salida = {}
        for linea in self.cabecera:
            m = _LINEA_META.fullmatch(linea)
            if m and m['clave'] not in salida:
                valor = _COMENTARIO.fullmatch(m['resto'])['valor']
                salida[m['clave']] = _valor(m['clave'], valor)
        return salida

    @property
    def id(self) -> str:
        return str(self.meta.get('id', ''))

    def secciones(self) -> dict[str, str]:
        salida = {}
        for s in self.trozos:
            salida.setdefault(s.titulo, s.contenido.strip())
        return salida

    def seccion(self, titulo: str) -> str:
        return self.secciones().get(titulo, '')

    # edición

    def poner(self, clave: str, valor) -> None:
        nueva = f'{clave}: {_formatear(valor)}'
        for i, linea in enumerate(self.cabecera):
            m = _LINEA_META.fullmatch(linea)
            if m and m['clave'] == clave:
                comentario = _COMENTARIO.fullmatch(m['resto'])['com'] or ''
                self.cabecera[i] = nueva + comentario
                return
        orden = CAMPOS.index(clave) if clave in CAMPOS else len(CAMPOS)
        sitio = 0
        for i, linea in enumerate(self.cabecera):
            m = _LINEA_META.fullmatch(linea)
            if m and m['clave'] in CAMPOS and CAMPOS.index(m['clave']) < orden:
                sitio = i + 1
        self.cabecera.insert(sitio, nueva)

    def anadir_linea(self, titulo: str, linea: str) -> None:
        """Añade una línea al final de una sección; si no existe, la crea en su
        sitio del orden de `SECCIONES`."""
        for s in self.trozos:
            if s.titulo == titulo:
                cola = s.contenido[len(s.contenido.rstrip('\n')):]
                lleno = s.contenido.rstrip('\n')
                s.contenido = (lleno + '\n' if lleno else '') + linea + (cola if len(cola) > 1 else '\n')
                return
        orden = SECCIONES.index(titulo) if titulo in SECCIONES else len(SECCIONES)
        sitio = len(self.trozos)
        for i, s in enumerate(self.trozos):
            if s.titulo in SECCIONES and SECCIONES.index(s.titulo) > orden:
                sitio = i
                break
        if sitio > 0:
            previa = self.trozos[sitio - 1]
            if not previa.contenido.endswith('\n\n'):
                previa.contenido = previa.contenido.rstrip('\n') + '\n\n'
        elif self.preambulo.strip() and not self.preambulo.endswith('\n\n'):
            self.preambulo = self.preambulo.rstrip('\n') + '\n\n'
        final = sitio == len(self.trozos)
        self.trozos.insert(sitio, _Seccion(titulo, f'## {titulo}\n', linea + ('\n' if final else '\n\n')))

    # validación

    def validar(self) -> None:
        meta = self.meta
        for clave in ('id', 'titulo', 'estado', 'creado', 'fuente'):
            if not meta.get(clave):
                raise CasoError(f'Al caso le falta {clave}')
        if not isinstance(meta['id'], str) or not _ID.fullmatch(meta['id']) or len(meta['id']) > 90:
            raise CasoError('Id de caso no válido: AAAA-MM-DD-slug')
        if meta['estado'] not in ESTADOS:
            raise CasoError('Estado de caso no válido: ' + ' | '.join(ESTADOS))
        for clave in ('creado', 'ultima_vez'):
            if clave in meta:
                try:
                    date.fromisoformat(str(meta[clave]))
                except ValueError:
                    raise CasoError(f'{clave} va en AAAA-MM-DD') from None
        for clave in ('ambito', 'proyecto'):
            if meta.get(clave) and not _SLUG.fullmatch(str(meta[clave])):
                raise CasoError(f'{clave} va en minúsculas con guiones')
        for clave in _LISTAS:
            for valor in meta.get(clave) or []:
                if not re.fullmatch(r'[a-z0-9_][a-z0-9_.-]*', valor):
                    raise CasoError(f'Cada elemento de {clave} va en minúsculas, sin espacios')
        for clave in _ENTEROS:
            if clave in meta and not isinstance(meta[clave], int):
                raise CasoError(f'{clave} es un número')
        for titulo in ('Problema', 'Qué funcionó'):
            if not self.seccion(titulo):
                raise CasoError(f'Al caso le falta la sección «{titulo}»')
        if len(self.texto()) > _MAX_CASO:
            raise CasoError('Caso demasiado largo: resume y deja el detalle en la fuente')


def cargar_directorio(carpeta: Path) -> list[Caso]:
    """Los casos de una carpeta (recursivo), en orden de ruta. Para la semilla
    y el banco; la biblioteca del repo usa `BibliotecaCasos`."""
    return [Caso.desde_texto(r.read_text(), ruta=r) for r in sorted(Path(carpeta).rglob('*.md'))
            if r.name.lower() != 'readme.md']


# --- recuperación ---------------------------------------------------------------------

# Palabras que no dicen de qué va el problema: las de la búsqueda de la memoria.
_VACIAS = similitud.VACIAS

# Sinónimos ligeros: cada grupo se reduce a su primera palabra, en la consulta
# y en los casos. Solo lo que en estos problemas significa lo mismo.
_SINONIMOS = (
    ('correo', 'mail', 'email', 'emails', 'mails', 'correos', 'emilio'),
    ('fallar', 'falla', 'fallo', 'fallan', 'fallando', 'peta', 'petar', 'petado', 'casca', 'rompe',
     'roto', 'rota', 'error', 'errores', 'rojo', 'rojos', 'muere', 'muerto', 'cae', 'caida', 'caido'),
    ('test', 'tests', 'prueba', 'pruebas', 'tes'),
    ('ci', 'pipeline', 'job', 'jobs', 'workflow', 'actions'),
    ('dependencia', 'dependencias', 'paquete', 'paquetes', 'libreria', 'librerias'),
    ('memoria', 'ram', 'oom', 'killed'),
    ('disco', 'espacio', 'almacenamiento'),
    ('grafica', 'gpu', 'nvidia'),
    ('kernel', 'nucleo'),
    ('borrar', 'eliminar', 'quitar'),
    ('cita', 'reunion', 'evento', 'citas', 'eventos', 'reuniones'),
    ('subir', 'entregar', 'entrega', 'entregas'),
    ('cobro', 'cargo', 'cobrado', 'cobran', 'cargos', 'cobros'),
    ('anular', 'cancelar', 'anulado', 'cancelado', 'anulada', 'cancelada'),
    ('denegar', 'rechazar', 'denegado', 'rechazado', 'denegada', 'rechazada'),
    ('agente', 'hilo', 'hilos', 'agentes'),
    ('cuota', 'limite', 'cuotas', 'limites'),
    ('enunciado', 'enunciados'),
    ('profesor', 'profe', 'profesora'),
    ('tipos', 'tipado', 'typescript'),
    ('ssh', 'ese ese ache'),
)
_CANON = {p: g[0] for g in _SINONIMOS for p in g if ' ' not in p}
_FRASES = [(re.compile(r'\b' + p + r'\b'), g[0]) for g in _SINONIMOS for p in g if ' ' in p]

raiz = similitud.raiz


def terminos(texto: str | None) -> list[str]:
    """Las palabras con contenido, reducidas a sinónimo y raíz. Las cifras y
    los códigos («429», «P3») cuentan tal cual; fechas, horas y hashes, no."""
    normal = ' '.join(similitud.tokenizar_busqueda(texto, vacias=()))
    for patron, canon in _FRASES:
        normal = patron.sub(canon, normal)
    salida = []
    for p in normal.split():
        if p in _VACIAS or len(p) < 2:
            continue
        p = _CANON.get(p, p)
        salida.append(raiz(p) if p.isalpha() else p)
    return salida


_PESOS = (('titulo', 3), ('Problema', 2), ('etiquetas', 2), ('Contexto', 1))


def _campos(caso: Caso) -> dict[str, str]:
    meta = caso.meta
    return {'titulo': str(meta.get('titulo', '')), 'Problema': caso.seccion('Problema'),
            'etiquetas': ' '.join(meta.get('etiquetas') or []), 'Contexto': caso.seccion('Contexto')}


def _corto(texto: str, n: int = 240) -> str:
    plano = ' '.join(texto.split())
    return plano if len(plano) <= n else plano[:n - 1].rstrip() + '…'


def buscar_en(casos: list[Caso], consulta: str, k: int = 3, ambito: str | None = None,
              proyecto: str | None = None) -> list[dict]:
    """Los `k` mejores casos para la consulta, con su puntuación y por qué.

    puntuación = (0,7 · bm25 normalizado + 0,3 · trigramas del título)
               × (1 + 0,2 · tasa de éxito suavizada) × 0,5 si en-revision
               × 1,2 si coincide el ámbito o el proyecto pedidos.
    El BM25 se normaliza por lo máximo que podría dar la consulta, así que la
    puntuación no depende de cuántos casos hay: sirve de umbral (fase 11).
    """
    vivos = [c for c in casos if c.meta.get('estado') != 'retirado']
    consulta_terminos = list(dict.fromkeys(terminos(consulta)))
    if not vivos or not consulta_terminos:
        return []
    campos = [_campos(c) for c in vivos]
    documentos = [' '.join(' '.join([texto] * peso) for (nombre, peso), texto
                           in zip(_PESOS, (cs[n] for n, _ in _PESOS))) for cs in campos]
    bm25 = similitud.BM25(documentos, analizar=terminos)
    puntos = bm25.puntuar(consulta)
    techo = bm25.techo(consulta) or 1.0
    tri_consulta = similitud.trigramas(consulta)
    origen = {}
    for p in similitud.tokenizar_busqueda(consulta, vacias=()):
        for t in terminos(p):
            origen.setdefault(t, p)
    filas = []
    for caso, cs, bruto in zip(vivos, campos, puntos):
        meta = caso.meta
        tri = similitud.jaccard(tri_consulta, similitud.trigramas(cs['titulo']))
        if bruto <= 0 and tri < 0.2:
            continue
        usos = meta.get('usos') if isinstance(meta.get('usos'), int) else 0
        aciertos = meta.get('aciertos') if isinstance(meta.get('aciertos'), int) else 0
        tasa = (aciertos + 1) / (usos + 2)
        total = (0.7 * bruto / techo + 0.3 * tri) * (1 + 0.2 * tasa)
        motivos = []
        donde = {}
        for nombre, _ in _PESOS:
            presentes = set(terminos(cs[nombre]))
            for t in consulta_terminos:
                if t in presentes:
                    donde.setdefault(t, []).append(nombre.lower().replace('titulo', 'título'))
        if donde:
            motivos.append('coinciden ' + ', '.join(
                f'«{origen.get(t, t)}» ({"/".join(d)})' for t, d in donde.items()))
        if tri >= 0.15:
            motivos.append(f'título parecido {tri:.2f}')
        if meta.get('estado') == 'en-revision':
            total *= 0.5
            motivos.append('en revisión: la última vez falló')
        if (ambito and meta.get('ambito') == ambito) or (proyecto and meta.get('proyecto') == proyecto):
            total *= 1.2
            motivos.append('mismo ' + ('proyecto' if proyecto and meta.get('proyecto') == proyecto
                                       else 'ámbito'))
        filas.append({'id': caso.id, 'titulo': cs['titulo'], 'estado': meta.get('estado'),
                      'ambito': meta.get('ambito'), 'proyecto': meta.get('proyecto'),
                      'puntuacion': round(total, 3), 'por_que': '; '.join(motivos),
                      'que_funciono': _corto(caso.seccion('Qué funcionó')),
                      'cuando_no_aplica': _corto(caso.seccion('Cuándo no aplica')),
                      'ultima_vez': str(meta.get('ultima_vez') or meta.get('creado') or ''),
                      'coinciden': len(donde), 'ultimo': ultimo_resultado(caso), '_tri': tri})
    filas.sort(key=lambda f: (-f['puntuacion'], -f['_tri'], f['id']))
    for f in filas:
        del f['_tri']
    return filas[:max(1, min(int(k), 10))]


# --- estados (5.5) --------------------------------------------------------------------

_MAX_NOTA = 300
_SI = frozenset({'funciono', 'ok', 'bien', 'exito', 'si'})
_NO = frozenset({'fallo', 'mal', 'error', 'no'})
# «- fecha · reutilizado · funcionó|falló», con « · fuente» y « — nota» detrás
# si los escribió casos_resultado, o con texto libre si se escribió a mano
# («falló → se añadió la variante»).
_USO = re.compile(r'- \d{4}-\d{2}-\d{2} · reutilizado · (?P<r>funcionó|falló)\b(?P<resto>.*)$')


def _resultado(valor) -> bool:
    """«funcionó» o «falló» (con o sin tilde) → True o False."""
    normal = similitud.normalizar(valor if isinstance(valor, str) else '').strip()
    if normal in _SI:
        return True
    if normal in _NO:
        return False
    raise CasoError('El resultado es «funcionó» o «falló»')


def _entero(valor) -> int:
    return valor if isinstance(valor, int) else 0


def _usos_del_historial(caso: Caso) -> list[tuple[bool, str]]:
    """`(funcionó, fuente)` de cada reutilización apuntada, en orden."""
    usos = []
    for linea in caso.seccion('Historial').splitlines():
        m = _USO.match(linea.strip())
        if m:
            resto = m['resto']
            fuente = resto[3:].split(' — ')[0].strip() if resto.startswith(' · ') else ''
            usos.append((m['r'] == 'funcionó', fuente))
    return usos


def ultimo_resultado(caso: Caso) -> str:
    """«funcionó», «falló» o vacío: lo que pasó la última vez que se reutilizó."""
    usos = _usos_del_historial(caso)
    return ('funcionó' if usos[-1][0] else 'falló') if usos else ''


def siguiente_estado(estado: str, usos: int, aciertos: int, fallos_seguidos: int,
                     funciono: bool) -> str:
    """El estado tras cerrar un uso, ya contado en `usos` y `aciertos`.

    - Dos fallos seguidos, o menos del 50 % de aciertos con tres usos o más:
      `en-revision`. Deja de ser receta y se ofrece como advertencia.
    - Un `borrador` pasa a `vigente` en su primer uso con éxito.
    - Un `en-revision` vuelve a `vigente` solo si funciona otra vez y ya no
      cumple lo de arriba. Lo normal es que lo arregle quien lo revise.
    - `retirado` no cambia: solo se saca a mano.
    """
    if estado == 'retirado':
        return estado
    if fallos_seguidos >= 2 or (usos >= 3 and aciertos * 2 < usos):
        return 'en-revision'
    if funciono and estado in ('borrador', 'en-revision'):
        return 'vigente'
    return estado if estado in ESTADOS else 'borrador'


# --- biblioteca en el repo de la memoria ----------------------------------------------


def _version(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


def _slug(titulo: str) -> str:
    palabras = similitud.normalizar(titulo).split()[:8]
    slug = '-'.join(palabras)[:60].strip('-')
    return slug or 'caso'


def _parecido_casos(a: Caso, b: Caso) -> float:
    def texto(c):
        return f"{c.meta.get('titulo', '')} {c.seccion('Problema')}"
    return similitud.parecido(texto(a), texto(b))


def _lista(valor) -> list[str]:
    if valor is None:
        return []
    if isinstance(valor, str):
        return [p.strip() for p in valor.split(',') if p.strip()]
    return [str(p).strip() for p in valor if str(p).strip()]


class BibliotecaCasos:
    """Los casos de `casos/` dentro del repo de la memoria."""

    def __init__(self, repo: MemoriaRepo):
        self.repo = repo
        self.carpeta = repo.raiz / 'casos'

    def _ruta(self, id: str) -> Path:
        if not isinstance(id, str) or not _ID.fullmatch(id) or len(id) > 90:
            raise CasoError('Id de caso no válido: AAAA-MM-DD-slug')
        ruta = self.carpeta / id[:4] / (id + '.md')
        if not ruta.resolve().is_relative_to(self.repo.raiz.resolve()):
            raise CasoError('El caso sale de la memoria')
        if ruta.is_symlink():
            raise CasoError('Un caso no puede ser un enlace de fichero')
        return ruta

    def _todos(self) -> tuple[list[Caso], list[str]]:
        casos, ilegibles = [], []
        if not self.carpeta.is_dir():
            return casos, ilegibles
        for ruta in sorted(self.carpeta.rglob('*.md')):
            if ruta.is_symlink():
                continue
            try:
                caso = Caso.desde_texto(ruta.read_text(), ruta=ruta)
                caso.validar()
            except (CasoError, OSError, UnicodeDecodeError):
                ilegibles.append(ruta.stem)
                continue
            casos.append(caso)
        return casos, ilegibles

    def leer(self, id: str) -> dict:
        ruta = self._ruta(id)
        if not ruta.exists():
            return {'ok': False, 'estado': 'no_existe'}
        texto = ruta.read_text()
        return {'ok': True, 'id': id, 'texto': texto[:_MAX_CASO], 'version': _version(texto)}

    def buscar(self, consulta: str, k: int = 3, ambito: str | None = None,
               proyecto: str | None = None) -> dict:
        casos, ilegibles = self._todos()
        salida = {'ok': True, 'casos': buscar_en(casos, consulta or '', k, ambito, proyecto)}
        if ilegibles:
            salida['ilegibles'] = ilegibles
        return salida

    def guardar(self, titulo: str, problema: str, que_funciono: str, fuente: str,
                contexto: str = '', que_se_intento: str = '', resultado: str = '',
                cuando_no_aplica: str = '', ambito: str | None = None, proyecto: str | None = None,
                etiquetas=None, herramientas=None, estado: str = 'borrador') -> dict:
        textos = {'titulo': titulo, 'problema': problema, 'que_funciono': que_funciono,
                  'fuente': fuente, 'contexto': contexto, 'que_se_intento': que_se_intento,
                  'resultado': resultado, 'cuando_no_aplica': cuando_no_aplica}
        for nombre, valor in textos.items():
            if not isinstance(valor, str) or len(valor) > _MAX_CAMPO:
                raise CasoError(f'{nombre} es texto de {_MAX_CAMPO} caracteres como mucho')
            if any(c < ' ' and c not in '\n\t' for c in valor):
                raise CasoError(f'{nombre} lleva caracteres de control')
        for nombre in ('titulo', 'fuente'):
            if '\n' in textos[nombre] or not textos[nombre].strip():
                raise CasoError(f'{nombre} es obligatorio y de una línea')
        if re.search(r'\s#(\s|$)', titulo) or any(c in fuente for c in '[];'):
            raise CasoError('El título no lleva « # » y la fuente no lleva [ ] ;')
        if any(re.search(r'^## ', v, re.M) for v in textos.values()):
            raise CasoError('Un campo no lleva títulos «## »: usa «### » o una lista')
        if estado not in ('borrador', 'vigente'):
            raise CasoError('Un caso se guarda como borrador o vigente')
        if not (self.repo.raiz / '.git').exists():
            raise CasoError('La memoria no está inicializada')
        hoy = self.repo.hoy()
        candidato = Caso.nuevo(
            id=f'{hoy.isoformat()}-{_slug(titulo)}', titulo=titulo.strip(), problema=problema,
            que_funciono=que_funciono, fuente=fuente.strip(), hoy=hoy, contexto=contexto,
            que_se_intento=que_se_intento, resultado=resultado, cuando_no_aplica=cuando_no_aplica,
            ambito=(ambito or None), proyecto=(proyecto or None), etiquetas=_lista(etiquetas),
            herramientas=_lista(herramientas), estado=estado)
        return self.guardar_caso(candidato)

    def guardar_caso(self, candidato: Caso) -> dict:
        """Guarda un caso ya formado (también los que convierte un script) o lo
        fusiona con el más parecido del mismo ámbito y proyecto."""
        candidato.validar()
        meta = candidato.meta
        try:
            _sin_secretos(candidato.texto(), str(meta['fuente']))
        except MemoriaError as exc:
            raise CasoError(str(exc).replace('la memoria', 'un caso')) from None
        if not (self.repo.raiz / '.git').exists():
            raise CasoError('La memoria no está inicializada')
        hoy = self.repo.hoy().isoformat()
        try:
            with self.repo._lock():
                if self.repo._git('status', '--porcelain'):
                    raise CasoError('Hay cambios pendientes en la memoria; revisarlos antes de guardar')
                existentes, _ = self._todos()
                parecido, mejor = 0.0, None
                for caso in existentes:
                    otro = caso.meta
                    if caso.meta.get('estado') == 'retirado':
                        continue
                    if any(meta.get(c) and otro.get(c) and meta[c] != otro[c]
                           for c in ('ambito', 'proyecto')):
                        continue
                    s = _parecido_casos(candidato, caso)
                    if s > parecido:
                        parecido, mejor = s, caso
                if mejor is not None and parecido >= UMBRAL_FUSION:
                    return self._fusionar(mejor, candidato, parecido, hoy)
                ids = {c.id for c in existentes}
                base, n, id = candidato.id, 1, candidato.id
                while id in ids or self._ruta(id).exists():
                    n += 1
                    id = f'{base}-{n}'
                candidato.poner('id', id)
                ruta = self._ruta(id)
                texto = candidato.texto()
                self.repo._escribir(ruta, texto)
                self.repo._commit([str(ruta.relative_to(self.repo.raiz))], f'casos: nuevo {id}')
                return {'ok': True, 'cambio': True, 'id': id, 'fusionado': False,
                        'similitud': round(parecido, 2), 'version': _version(texto)}
        except MemoriaError as exc:
            raise CasoError(str(exc)) from None

    def resultado(self, id: str, resultado: str, nota: str = '', fuente: str = '') -> dict:
        """Cierra un uso del caso (5.5): suma el uso y el acierto o el fallo,
        apunta la línea de historial y cambia el estado (`siguiente_estado`).

        La misma `fuente` con un resultado ya apuntado no cuenta otra vez: el
        vigilante de hilos puede pasar dos veces por el mismo final.
        """
        funciono = _resultado(resultado)
        nota = ' '.join((nota or '').split()) if isinstance(nota, str) else nota
        fuente = (fuente or '').strip() if isinstance(fuente, str) else fuente
        if not isinstance(nota, str) or len(nota) > _MAX_NOTA or (nota and '\n' in nota):
            raise CasoError(f'La nota es una línea de {_MAX_NOTA} caracteres como mucho')
        if not isinstance(fuente, str) or '\n' in fuente or any(c in fuente for c in '[];·'):
            raise CasoError('La fuente es una línea sin [ ] ; ·')
        if any(c < ' ' for c in nota + fuente):
            raise CasoError('La nota lleva caracteres de control')
        nota = nota.replace(' · ', ', ').replace(' — ', ', ')
        try:
            _sin_secretos(f'{nota} {fuente}', fuente or 'casos_resultado')
        except MemoriaError as exc:
            raise CasoError(str(exc).replace('la memoria', 'un caso')) from None
        ruta = self._ruta(id)
        if not (self.repo.raiz / '.git').exists():
            raise CasoError('La memoria no está inicializada')
        try:
            with self.repo._lock():
                if not ruta.exists():
                    return {'ok': False, 'estado': 'no_existe'}
                if self.repo._git('status', '--porcelain'):
                    raise CasoError('Hay cambios pendientes en la memoria; revisarlos antes de guardar')
                caso = Caso.desde_texto(ruta.read_text(), ruta=ruta)
                meta = caso.meta
                antes = str(meta.get('estado') or 'borrador')
                palabra = 'funcionó' if funciono else 'falló'
                if fuente and any(r[1] == fuente for r in _usos_del_historial(caso)):
                    return {'ok': True, 'cambio': False, 'id': id, 'estado': antes, 'antes': antes,
                            'resultado': palabra, 'version': _version(caso.texto())}
                usos = _entero(meta.get('usos')) + 1
                aciertos = _entero(meta.get('aciertos')) + (1 if funciono else 0)
                fallos = _entero(meta.get('fallos')) + (0 if funciono else 1)
                hoy = self.repo.hoy().isoformat()
                linea = f'- {hoy} · reutilizado · {palabra}' + (f' · {fuente}' if fuente else '')
                caso.anadir_linea('Historial', linea + (f' — {nota}' if nota else ''))
                seguidos = 0
                for ok, _ in reversed(_usos_del_historial(caso)):
                    if ok:
                        break
                    seguidos += 1
                estado = siguiente_estado(antes, usos, aciertos, seguidos, funciono)
                for clave, valor in (('usos', usos), ('aciertos', aciertos), ('fallos', fallos),
                                     ('ultima_vez', hoy), ('estado', estado)):
                    caso.poner(clave, valor)
                texto = caso.texto()
                if len(texto) > _MAX_CASO:
                    raise CasoError('El caso ya es demasiado largo; resume su historial a mano')
                self.repo._escribir(ruta, texto)
                cambio = f' → {estado}' if estado != antes else ''
                self.repo._commit([str(ruta.relative_to(self.repo.raiz))],
                                  f'casos: {palabra} en {id}{cambio}')
                return {'ok': True, 'cambio': True, 'id': id, 'estado': estado, 'antes': antes,
                        'resultado': palabra, 'usos': usos, 'aciertos': aciertos, 'fallos': fallos,
                        'version': _version(texto)}
        except MemoriaError as exc:
            raise CasoError(str(exc)) from None

    def _fusionar(self, caso: Caso, nuevo: Caso, parecido: float, hoy: str) -> dict:
        fuente = str(nuevo.meta['fuente'])
        funciono = nuevo.seccion('Qué funcionó')
        if any(l.rstrip().endswith(' · ' + fuente) for l in caso.seccion('Historial').splitlines()):
            return {'ok': True, 'cambio': False, 'id': caso.id, 'fusionado': True,
                    'similitud': round(parecido, 2), 'version': _version(caso.texto())}
        conocidas = [caso.seccion('Qué funcionó')] + caso.seccion('Variantes').splitlines()
        repetida = any(similitud.parecido(funciono, c) >= similitud.UMBRAL or
                       _corto(funciono, 400) in c for c in conocidas)
        if not repetida:
            titulo = str(nuevo.meta.get('titulo', ''))
            caso.anadir_linea('Variantes', f'- {hoy}: {_corto(titulo, 160)}. Funcionó: '
                                           f'{_corto(funciono, 400)}')
        caso.anadir_linea('Historial', f'- {hoy} · {"repetido" if repetida else "variante"} · {fuente}')
        for clave in ('etiquetas', 'herramientas'):
            union = list(dict.fromkeys(_lista(caso.meta.get(clave)) + _lista(nuevo.meta.get(clave))))
            if union != _lista(caso.meta.get(clave)):
                caso.poner(clave, union)
        caso.poner('ultima_vez', hoy)
        texto = caso.texto()
        if len(texto) > _MAX_CASO:
            raise CasoError('El caso ya es demasiado largo; resume sus variantes a mano')
        try:
            _sin_secretos(texto, fuente)
        except MemoriaError as exc:
            raise CasoError(str(exc).replace('la memoria', 'un caso')) from None
        ruta = self._ruta(caso.id)
        self.repo._escribir(ruta, texto)
        self.repo._commit([str(ruta.relative_to(self.repo.raiz))],
                          f'casos: {"repetido" if repetida else "variante"} en {caso.id}')
        return {'ok': True, 'cambio': True, 'id': caso.id, 'fusionado': True,
                'similitud': round(parecido, 2), 'version': _version(texto)}



__all__ = ['BibliotecaCasos', 'Caso', 'CasoError', 'CAMPOS', 'ESTADOS', 'SECCIONES',
           'UMBRAL_FUSION', 'buscar_en', 'cargar_directorio', 'raiz', 'siguiente_estado',
           'terminos', 'ultimo_resultado']
