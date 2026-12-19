"""Biblioteca de casos (plan-secre-una, 5.1 y fase 10): formato, guardado y fusión."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import subprocess

import pytest
from tests import privado

from lasecre.casos import BibliotecaCasos, Caso, CasoError, cargar_directorio
from lasecre.memoria import MemoriaRepo

RAIZ = Path(__file__).resolve().parent.parent

EJEMPLO = """---
id: 2026-11-18-ci-tests-rojos
titulo: CI en rojo por un fixture caducado
estado: vigente            # borrador | vigente | en-revision | retirado
ambito: codigo             # correo | uni | agenda | codigo | maquina | t3 | compras | …
proyecto: api-notas
etiquetas: [github-actions, pytest, fixtures]
herramientas: [lanzar_hilo, t3_resumen_hilo]
creado: 2026-11-18
ultima_vez: 2026-11-21
usos: 3
aciertos: 2
fallos: 1
fuente: t3:hilo-ejemplo
---

## Problema
El job «CI / test» falla en main con tres tests rojos y nadie ha tocado ese código.

## Contexto
Monorepo, tests de API contra un fixture con fecha fija. Llegó como cuatro correos de GitHub.

## Qué se intentó
1. Relanzar el job: volvió a fallar.
2. Hilo de tipo `codigo` con Opus medium: se quedó corto y se relanzó en high.

## Qué funcionó
Hilo `codigo_dificil` (Opus high) con el encargo «regenera el fixture y congela la fecha».

## Resultado
Verde en 31 minutos. Rama sin push hasta que se aprobó.

## Cuándo no aplica
Si los tests rojos son del código que cambió el último commit: eso es un fallo real, no el fixture.

## Variantes
- 2026-11-21: mismo síntoma, otra causa (caché de dependencias). Funcionó borrar la caché del job.

## Historial
- 2026-11-18 · resuelto · t3:hilo-ejemplo
- 2026-11-20 · reutilizado · funcionó
- 2026-11-21 · reutilizado · falló → se añadió la variante
"""


# --- formato ------------------------------------------------------------------------


def test_ida_y_vuelta_exacta_del_ejemplo_del_plan():
    caso = Caso.desde_texto(EJEMPLO)
    assert caso.texto() == EJEMPLO
    assert caso.meta['estado'] == 'vigente'          # el comentario no es parte del valor
    assert caso.meta['etiquetas'] == ['github-actions', 'pytest', 'fixtures']
    assert caso.meta['usos'] == 3 and caso.meta['fallos'] == 1
    assert caso.seccion('Qué funcionó').startswith('Hilo `codigo_dificil`')
    assert caso.seccion('Qué se intentó').count('\n') == 1
    assert caso.seccion('Historial').splitlines()[-1].endswith('se añadió la variante')


@pytest.mark.parametrize('retoque', [
    lambda t: t.rstrip('\n'),                                   # sin salto final
    lambda t: t.replace('## Problema\n', '## Problema  \n'),    # espacios tras el título
    lambda t: t.replace('\n## Contexto', '\n\n\n## Contexto'),  # líneas en blanco de más
    lambda t: t.replace('---\n\n## Problema', '---\nUna nota suelta antes.\n\n## Problema'),
    lambda t: t + '\n## Sección propia\nAlgo que añadió alguien a mano.\n',
    lambda t: t.replace('fallos: 1\n', 'fallos: 1\n# un comentario suelto\nextra: algo\n'),
])
def test_ida_y_vuelta_exacta_con_ediciones_a_mano(retoque):
    texto = retoque(EJEMPLO)
    assert Caso.desde_texto(texto).texto() == texto


def test_cambiar_un_campo_solo_toca_su_linea_y_conserva_el_comentario():
    caso = Caso.desde_texto(EJEMPLO)
    caso.poner('estado', 'en-revision')
    caso.poner('usos', 4)
    lineas = caso.texto().splitlines()
    assert 'estado: en-revision            # borrador | vigente | en-revision | retirado' in lineas
    assert 'usos: 4' in lineas
    original = EJEMPLO.splitlines()
    assert sum(a != b for a, b in zip(lineas, original)) == 2


def test_anadir_a_una_seccion_respeta_el_orden_y_las_demas():
    caso = Caso.desde_texto(EJEMPLO)
    caso.anadir_linea('Variantes', '- 2026-11-22: otra salida.')
    assert caso.seccion('Variantes').splitlines()[-1] == '- 2026-11-22: otra salida.'
    assert caso.texto().index('otra salida') < caso.texto().index('## Historial')
    assert Caso.desde_texto(caso.texto()).texto() == caso.texto()


def test_una_seccion_que_falta_se_crea_en_su_sitio():
    caso = Caso.nuevo(id='2026-11-18-algo-roto', titulo='Algo roto', problema='Se rompe.',
                      que_funciono='Arreglarlo.', fuente='prueba:a', hoy=date(2026, 11, 18))
    assert '## Variantes' not in caso.texto()
    caso.anadir_linea('Variantes', '- 2026-11-19: de otra forma.')
    texto = caso.texto()
    assert texto.index('## Qué funcionó') < texto.index('## Variantes') < texto.index('## Historial')


def test_un_caso_nuevo_sale_con_la_plantilla_y_se_relee_igual():
    caso = Caso.nuevo(id='2026-11-18-algo-roto', titulo='Algo roto', problema='Se rompe al arrancar.',
                      que_funciono='Reiniciar el servicio.', fuente='telegram:prueba',
                      ambito='maquina', etiquetas=['systemd'], hoy=date(2026, 11, 18))
    texto = caso.texto()
    assert texto.startswith('---\nid: 2026-11-18-algo-roto\ntitulo: Algo roto\nestado: borrador\n')
    assert 'etiquetas: [systemd]' in texto and 'usos: 0' in texto
    assert '## Historial\n- 2026-11-18 · resuelto · telegram:prueba\n' in texto
    assert Caso.desde_texto(texto).texto() == texto
    assert Caso.desde_texto(texto).meta['etiquetas'] == ['systemd']


@pytest.mark.parametrize('roto', [
    'sin cabecera\n## Problema\nx\n',
    EJEMPLO.replace('estado: vigente', 'estado: quizas'),
    EJEMPLO.replace('id: 2026-11-18-ci-tests-rojos', 'id: ../fuera'),
    EJEMPLO.replace('creado: 2026-11-18', 'creado: ayer'),
    EJEMPLO.replace('fuente: t3:hilo-ejemplo\n', ''),
    EJEMPLO.replace('## Problema\nEl job', '## Problema\n\n## Nada\nEl job'),
])
def test_un_caso_mal_formado_se_rechaza(roto):
    with pytest.raises(CasoError):
        Caso.desde_texto(roto).validar()


@privado.ficheros("config/casos-semilla")
def test_la_semilla_del_repo_se_lee_y_valida():
    for carpeta in (RAIZ / 'config' / 'casos-semilla',):
        casos = cargar_directorio(carpeta)
        assert casos, carpeta
        for caso in casos:
            caso.validar()
            assert caso.texto() == caso.ruta.read_text()


# --- guardado en el repo de la memoria -------------------------------------------------


@pytest.fixture
def biblio(tmp_path):
    repo = MemoriaRepo(tmp_path / 'memoria', hoy=lambda: date(2026, 11, 21))
    repo.inicializar('# Memoria\n')
    return BibliotecaCasos(repo)


def _commits(repo):
    return int(repo._git('rev-list', '--count', 'HEAD'))


def _guardar(biblio, **campos):
    base = dict(titulo='CI en rojo por un fixture caducado',
                problema='Los tests de la API fallan en main sin cambios en ese código.',
                que_funciono='Regenerar el fixture y congelar la fecha.',
                fuente='t3:hilo-uno', ambito='codigo', proyecto='api-notas',
                etiquetas=['ci', 'fixtures'])
    base.update(campos)
    return biblio.guardar(**base)


def test_guardar_escribe_en_casos_del_repo_y_hace_commit(biblio):
    antes = _commits(biblio.repo)
    salida = _guardar(biblio)
    assert salida['ok'] and salida['cambio'] and not salida['fusionado']
    assert salida['id'] == '2026-11-21-ci-en-rojo-por-un-fixture-caducado'
    ruta = biblio.repo.raiz / 'casos' / '2026' / (salida['id'] + '.md')
    assert ruta.exists() and oct(ruta.stat().st_mode)[-3:] == '600'
    assert _commits(biblio.repo) == antes + 1
    assert biblio.repo._git('status', '--porcelain') == ''
    assert 'casos' in biblio.repo._git('log', '-1', '--format=%s')
    leido = biblio.leer(salida['id'])
    assert leido['ok'] and leido['texto'] == ruta.read_text() and leido['version']
    assert Caso.desde_texto(leido['texto']).meta['estado'] == 'borrador'


def test_leer_un_caso_que_no_existe_o_con_id_raro(biblio):
    assert biblio.leer('2026-01-01-nada')['estado'] == 'no_existe'
    with pytest.raises(CasoError):
        biblio.leer('../../MEMORY')


def test_sin_memoria_inicializada_no_guarda(tmp_path):
    biblio = BibliotecaCasos(MemoriaRepo(tmp_path / 'nada'))
    with pytest.raises(CasoError):
        _guardar(biblio)


@pytest.mark.parametrize('campo,valor', [
    ('contexto', 'La API usa token: ghp_abcdefghijklmnop para leer.'),
    ('que_funciono', 'Entrar con el código 482913 que llegó por SMS.'),
    ('problema', 'Se pegó eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.firma en el chat.'),
    ('resultado', 'Quedó la clave -----BEGIN PRIVATE KEY----- en un fichero.'),
    ('fuente', 'https://accounts.google.com/o/oauth2/auth'),
    ('fuente', 'https://ejemplo.org/callback?code=abc'),
])
def test_un_caso_con_secretos_o_codigos_se_rechaza_sin_escribir(biblio, campo, valor):
    antes = _commits(biblio.repo)
    with pytest.raises(CasoError) as error:
        _guardar(biblio, **{campo: valor})
    assert valor not in str(error.value)
    assert _commits(biblio.repo) == antes
    assert not (biblio.repo.raiz / 'casos').exists()


def test_con_cambios_pendientes_en_la_memoria_no_guarda(biblio):
    (biblio.repo.raiz / 'MEMORY.md').write_text('# Memoria\nretocado a mano\n')
    with pytest.raises(CasoError):
        _guardar(biblio)


def test_uno_muy_parecido_se_fusiona_como_variante_y_no_duplica(biblio):
    primero = _guardar(biblio)
    antes = _commits(biblio.repo)
    segundo = _guardar(biblio, titulo='CI en rojo por fixture caducado',
                       problema='Los tests de la API fallan en main sin cambios en el código.',
                       que_funciono='Borrar la caché de dependencias del job.',
                       fuente='t3:hilo-dos', etiquetas=['ci', 'cache'])
    assert segundo['fusionado'] and segundo['id'] == primero['id'] and segundo['similitud'] >= 0.6
    assert len(list((biblio.repo.raiz / 'casos').rglob('*.md'))) == 1
    assert _commits(biblio.repo) == antes + 1
    caso = Caso.desde_texto(biblio.leer(primero['id'])['texto'])
    assert 'Borrar la caché de dependencias del job.' in caso.seccion('Variantes')
    assert caso.seccion('Historial').splitlines()[-1] == '- 2026-11-21 · variante · t3:hilo-dos'
    assert caso.meta['etiquetas'] == ['ci', 'fixtures', 'cache']
    assert caso.seccion('Qué funcionó') == 'Regenerar el fixture y congelar la fecha.'


def test_repetir_la_misma_solucion_solo_anade_historial_y_la_misma_fuente_nada(biblio):
    primero = _guardar(biblio)
    otra = _guardar(biblio, fuente='t3:hilo-tres')
    caso = Caso.desde_texto(biblio.leer(primero['id'])['texto'])
    assert otra['fusionado'] and 'Variantes' not in caso.secciones()
    assert caso.seccion('Historial').splitlines()[-1] == '- 2026-11-21 · repetido · t3:hilo-tres'
    antes = _commits(biblio.repo)
    assert _guardar(biblio, fuente='t3:hilo-tres')['cambio'] is False
    assert _commits(biblio.repo) == antes


def test_una_fuente_que_empieza_como_otra_no_cuenta_como_la_misma(biblio):
    primero = _guardar(biblio, fuente='t3:hilo-uno-b')
    assert _guardar(biblio, fuente='t3:hilo-uno')['cambio'] is True
    historial = Caso.desde_texto(biblio.leer(primero['id'])['texto']).seccion('Historial')
    assert historial.splitlines()[-1] == '- 2026-11-21 · repetido · t3:hilo-uno'


def test_uno_distinto_o_de_otro_proyecto_es_un_caso_aparte(biblio):
    _guardar(biblio)
    otro = _guardar(biblio, titulo='El servidor local no arranca: puerto en uso',
                    problema='Al lanzar el servidor dice address already in use.',
                    que_funciono='Parar por PID el servidor propio olvidado.')
    mismo_en_otro = _guardar(biblio, proyecto='tienda-demo')
    assert not otro['fusionado'] and not mismo_en_otro['fusionado']
    assert mismo_en_otro['id'] == '2026-11-21-ci-en-rojo-por-un-fixture-caducado-2'
    assert len(list((biblio.repo.raiz / 'casos').rglob('*.md'))) == 3


def test_guardar_valida_los_campos(biblio):
    for malo in (dict(titulo=''), dict(estado='retirado'), dict(ambito='Con Espacios'),
                 dict(titulo='Dos\nlíneas'), dict(etiquetas=['bien', 'mal etiqueta']),
                 dict(problema='x' * 3000), dict(contexto='Antes.\n## Qué funcionó\nOtra cosa.'),
                 dict(titulo='Acaba en #')):
        with pytest.raises(CasoError):
            _guardar(biblio, **malo)


def test_la_memoria_no_confunde_los_casos_con_notas(biblio):
    biblio.repo.guardar('lecciones', 'ci', 'El fixture caducado pone la CI en rojo.', 'prueba:a')
    _guardar(biblio)
    notas = biblio.repo.buscar('fixture')['notas']
    assert [n['tema'] for n in notas] == ['lecciones']


def test_buscar_en_el_repo_devuelve_puntuacion_y_por_que(biblio):
    _guardar(biblio)
    _guardar(biblio, titulo='El servidor local no arranca: puerto en uso',
             problema='Al lanzar el servidor dice address already in use.',
             que_funciono='Parar por PID el servidor propio olvidado.', etiquetas=['puertos'])
    salida = biblio.buscar('los tests de la api se han puesto rojos por un fixture', k=2)
    assert salida['ok']
    primero = salida['casos'][0]
    assert primero['id'] == '2026-11-21-ci-en-rojo-por-un-fixture-caducado'
    assert 0 < primero['puntuacion'] <= 1.5
    assert 'fixture' in primero['por_que']
    assert primero['que_funciono'] == 'Regenerar el fixture y congelar la fecha.'
    assert len(salida['casos']) <= 2


def test_buscar_sin_casos_o_sin_palabras(biblio):
    assert biblio.buscar('lo que sea')['casos'] == []
    _guardar(biblio)
    assert biblio.buscar('   ')['casos'] == []


def test_un_fichero_roto_a_mano_no_tumba_la_busqueda(biblio):
    _guardar(biblio)
    roto = biblio.repo.raiz / 'casos' / '2026' / '2026-11-20-roto.md'
    roto.write_text('esto no es un caso\n')
    subprocess.run(['git', '-C', str(biblio.repo.raiz), 'add', '-A'], check=True)
    subprocess.run(['git', '-C', str(biblio.repo.raiz), '-c', 'user.name=t', '-c', 'user.email=t@t',
                    'commit', '-qm', 'roto'], check=True)
    salida = biblio.buscar('fixture caducado')
    assert salida['casos'] and salida['ilegibles'] == ['2026-11-20-roto']


# --- fase 11: resultados y estados (5.5) ----------------------------------------------
#
# borrador → vigente al primer uso con éxito; dos fallos seguidos, o menos del
# 50 % de aciertos con tres usos o más → en-revision; un retirado no cambia.

from lasecre.casos import siguiente_estado  # noqa: E402


def _caso_de(biblio, salida):
    return Caso.desde_texto(biblio.leer(salida['id'])['texto'])


@pytest.mark.parametrize('estado,usos,aciertos,seguidos,funciono,esperado', [
    ('borrador', 1, 1, 0, True, 'vigente'),        # primer éxito
    ('borrador', 1, 0, 1, False, 'borrador'),      # un fallo aún no basta
    ('borrador', 2, 0, 2, False, 'en-revision'),   # dos fallos seguidos
    ('vigente', 5, 4, 1, False, 'vigente'),
    ('vigente', 6, 4, 2, False, 'en-revision'),
    ('vigente', 3, 1, 1, False, 'en-revision'),    # 1 de 3: menos del 50 %
    ('vigente', 4, 2, 0, True, 'vigente'),         # justo el 50 %
    ('en-revision', 3, 1, 0, True, 'en-revision'),  # aún por debajo del 50 %
    ('en-revision', 4, 2, 0, True, 'vigente'),     # vuelve a funcionar y llega al 50 %
    ('retirado', 9, 9, 0, True, 'retirado'),
])
def test_la_maquina_de_estados(estado, usos, aciertos, seguidos, funciono, esperado):
    assert siguiente_estado(estado, usos, aciertos, seguidos, funciono) == esperado


def test_el_primer_exito_promueve_un_borrador(biblio):
    salida = _guardar(biblio)
    antes = _commits(biblio.repo)
    r = biblio.resultado(salida['id'], 'funcionó', fuente='t3:hilo-dos')
    assert r['ok'] and r['cambio'] and r['antes'] == 'borrador' and r['estado'] == 'vigente'
    caso = _caso_de(biblio, salida)
    assert caso.meta['estado'] == 'vigente'
    assert (caso.meta['usos'], caso.meta['aciertos'], caso.meta['fallos']) == (1, 1, 0)
    assert caso.seccion('Historial').splitlines()[-1] == '- 2026-11-21 · reutilizado · funcionó · t3:hilo-dos'
    assert _commits(biblio.repo) == antes + 1
    assert 'funcionó' in biblio.repo._git('log', '-1', '--format=%s')


def test_dos_fallos_seguidos_llevan_a_revision_y_se_ofrece_como_advertencia(biblio):
    salida = _guardar(biblio, estado='vigente')
    uno = biblio.resultado(salida['id'], 'falló', nota='el fixture no era la causa', fuente='t3:a')
    assert uno['estado'] == 'vigente'
    dos = biblio.resultado(salida['id'], 'fallo', fuente='t3:b')
    assert dos['estado'] == 'en-revision' and dos['antes'] == 'vigente'
    caso = _caso_de(biblio, salida)
    assert caso.meta['fallos'] == 2 and caso.meta['usos'] == 2
    historial = caso.seccion('Historial').splitlines()
    assert historial[-2] == '- 2026-11-21 · reutilizado · falló · t3:a — el fixture no era la causa'
    [fila] = biblio.buscar('los tests de la api fallan por un fixture caducado')['casos']
    assert fila['estado'] == 'en-revision' and fila['ultimo'] == 'falló'
    assert 'en revisión' in fila['por_que']


def test_un_exito_entre_dos_fallos_corta_la_racha(biblio):
    salida = _guardar(biblio, estado='vigente')
    for resultado, fuente in (('funcionó', 't3:a'), ('falló', 't3:b'), ('funcionó', 't3:c'),
                              ('falló', 't3:d')):
        r = biblio.resultado(salida['id'], resultado, fuente=fuente)
    assert r['estado'] == 'vigente'          # 2 de 4 y nunca dos fallos seguidos
    caso = _caso_de(biblio, salida)
    assert (caso.meta['usos'], caso.meta['aciertos'], caso.meta['fallos']) == (4, 2, 2)


def test_el_mismo_resultado_de_la_misma_fuente_no_cuenta_dos_veces(biblio):
    salida = _guardar(biblio)
    biblio.resultado(salida['id'], 'funcionó', fuente='t3:hilo-dos')
    antes = _commits(biblio.repo)
    otra = biblio.resultado(salida['id'], 'funcionó', fuente='t3:hilo-dos')
    assert otra['ok'] and otra['cambio'] is False
    assert _caso_de(biblio, salida).meta['usos'] == 1 and _commits(biblio.repo) == antes


def test_resultado_valida_lo_que_recibe(biblio):
    salida = _guardar(biblio)
    for malo in (dict(resultado='a medias'), dict(nota='con \x07 control'), dict(nota='x' * 400),
                 dict(nota='con el código 482913'), dict(fuente='a;b')):
        args = dict(id=salida['id'], resultado='falló') | malo
        with pytest.raises(CasoError) as error:
            biblio.resultado(**args)
        assert '482913' not in str(error.value)
    assert biblio.resultado('2026-01-01-no-existe', 'funcionó')['ok'] is False
    assert _caso_de(biblio, salida).meta['usos'] == 0


def test_un_retirado_apunta_el_uso_pero_no_cambia_de_estado(biblio):
    salida = _guardar(biblio)
    ruta = biblio.repo.raiz / 'casos' / '2026' / (salida['id'] + '.md')
    ruta.write_text(ruta.read_text().replace('estado: borrador', 'estado: retirado'))
    biblio.repo._commit([str(ruta.relative_to(biblio.repo.raiz))], 'retirar a mano')
    r = biblio.resultado(salida['id'], 'funcionó', fuente='t3:x')
    assert r['estado'] == 'retirado' and _caso_de(biblio, salida).meta['usos'] == 1

def test_las_lineas_de_historial_escritas_a_mano_tambien_cuentan():
    from lasecre.casos import ultimo_resultado
    caso = Caso.desde_texto(EJEMPLO)
    assert ultimo_resultado(caso) == 'falló'   # «falló → se añadió la variante»
    sin_usos = Caso.desde_texto(EJEMPLO.replace('· reutilizado ·', '· otro ·'))
    assert ultimo_resultado(sin_usos) == ''
