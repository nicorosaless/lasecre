"""Purga de caducados y commits aislados aunque el repo de memoria esté sucio."""
from datetime import date
import subprocess

import pytest

from lasecre.memoria import MemoriaError, MemoriaRepo


@pytest.fixture
def memoria(tmp_path):
    repo = MemoriaRepo(tmp_path / 'memoria', hoy=lambda: date(2026, 11, 1))
    repo.inicializar('# Memoria\n\n## Índice\n')
    return repo


def commits(memoria):
    return int(memoria._git('rev-list', '--count', 'HEAD'))


def ensuciar(memoria):
    """Un fichero rastreado modificado, uno añadido al índice y otro sin rastrear."""
    (memoria.raiz / 'ajeno.md').write_text('# ajeno\n')
    memoria._commit(['ajeno.md'], 'ajeno')
    (memoria.raiz / 'ajeno.md').write_text('# ajeno\nretocado a mano\n')
    (memoria.raiz / 'preparado.md').write_text('en el índice\n')
    memoria._git('add', '--', 'preparado.md')
    (memoria.raiz / 'suelto.txt').write_text('sin rastrear\n')


def sigue_sucio(memoria):
    estado = subprocess.run(['git', '-C', str(memoria.raiz), 'status', '--porcelain'],
                            capture_output=True, text=True, check=True).stdout
    assert ' M ajeno.md' in estado.splitlines()
    assert 'A  preparado.md' in estado.splitlines()
    assert '?? suelto.txt' in estado.splitlines()
    nombres = memoria._git('log', '--name-only', '--format=').split()
    assert 'preparado.md' not in nombres and 'suelto.txt' not in nombres
    assert memoria._git('show', 'HEAD:ajeno.md') == '# ajeno'


def test_purga_las_caducadas_con_un_commit_y_es_idempotente(memoria):
    memoria.guardar('universidad/sbc', 'practicas', 'SBC sin prácticas.', 'telegram:marta', '2026-11-05')
    memoria.guardar('universidad/sbc', 'profe', 'La profe responde por Atenea.', 'telegram:marta')
    memoria.guardar('preferencias', 'aviso', 'Avisar del examen.', 'telegram:marta', '2026-11-02')
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta', '2026-12-31')
    antes = commits(memoria)
    memoria.hoy = lambda: date(2026, 11, 10)
    salida = memoria.purgar_caducados()
    assert salida['ok'] is True and salida['cambio'] is True
    assert sorted((p['tema'], p['clave']) for p in salida['purgadas']) == [
        ('preferencias', 'aviso'), ('universidad/sbc', 'practicas')]
    assert commits(memoria) == antes + 1
    assert memoria._git('status', '--porcelain') == ''
    sbc = (memoria.raiz / 'universidad/sbc.md').read_text()
    assert 'SBC sin prácticas.' not in sbc and 'La profe responde' in sbc
    pref = (memoria.raiz / 'preferencias.md').read_text()
    assert 'Avisar del examen.' not in pref and 'Solo Gmail.' in pref
    otra = memoria.purgar_caducados()
    assert otra == {'ok': True, 'cambio': False, 'purgadas': [], 'omitidas': []}
    assert commits(memoria) == antes + 1


def test_purgar_simulando_no_escribe_nada(memoria, tmp_path):
    memoria.guardar('preferencias', 'aviso', 'Avisar del examen.', 'telegram:marta', '2026-11-02')
    memoria.hoy = lambda: date(2026, 11, 10)
    (tmp_path / 'memoria.lock').unlink()
    antes = commits(memoria)
    salida = memoria.purgar_caducados(simular=True)
    assert [(p['tema'], p['clave']) for p in salida['purgadas']] == [('preferencias', 'aviso')]
    assert salida['cambio'] is False
    assert 'Avisar del examen.' in (memoria.raiz / 'preferencias.md').read_text()
    assert commits(memoria) == antes and not (tmp_path / 'memoria.lock').exists()


def test_purgar_no_toca_casos_ni_propuestas(memoria):
    caso = memoria.raiz / 'casos/2026/2026-11-01-x.md'
    caso.parent.mkdir(parents=True)
    linea = '- algo [id: x; source: t3:y; added: 2026-01-01; expires: 2026-02-01]\n'
    caso.write_text(linea)
    memoria._commit(['casos/2026/2026-11-01-x.md'], 'caso')
    assert memoria.purgar_caducados()['purgadas'] == []
    assert caso.read_text() == linea


def test_con_el_repo_sucio_guarda_olvida_y_purga_sin_arrastrar_lo_ajeno(memoria):
    ensuciar(memoria)
    antes = commits(memoria)
    assert memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')['cambio'] is True
    assert memoria.guardar('preferencias', 'aviso', 'Avisar.', 'telegram:marta', '2026-11-02')['cambio'] is True
    assert commits(memoria) == antes + 2
    assert set(memoria._git('show', '--name-only', '--format=', 'HEAD~1').split()) == {
        'preferencias.md', 'MEMORY.md'}
    sigue_sucio(memoria)
    assert memoria.olvidar('preferencias', 'correo', memoria.leer('preferencias')['version'])['ok'] is True
    assert memoria._git('show', '--name-only', '--format=', 'HEAD').split() == ['preferencias.md']
    sigue_sucio(memoria)
    memoria.hoy = lambda: date(2026, 11, 10)
    assert [p['clave'] for p in memoria.purgar_caducados()['purgadas']] == ['aviso']
    assert memoria._git('show', '--name-only', '--format=', 'HEAD').split() == ['preferencias.md']
    assert commits(memoria) == antes + 4
    sigue_sucio(memoria)


def test_no_guarda_sobre_una_nota_retocada_a_mano_sin_commit(memoria):
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    ruta = memoria.raiz / 'preferencias.md'
    ruta.write_text(ruta.read_text() + '- retoque a mano\n')
    antes = commits(memoria)
    with pytest.raises(MemoriaError):
        memoria.guardar('preferencias', 'estilo', 'Breve.', 'telegram:marta')
    with pytest.raises(MemoriaError):
        memoria.olvidar('preferencias', 'correo', None)
    assert commits(memoria) == antes
    assert 'retoque a mano' in ruta.read_text()


def test_purgar_salta_la_nota_retocada_y_lo_dice(memoria):
    memoria.guardar('preferencias', 'aviso', 'Avisar.', 'telegram:marta', '2026-11-02')
    memoria.guardar('lecciones', 'viejo', 'Algo viejo.', 'telegram:marta', '2026-11-02')
    ruta = memoria.raiz / 'preferencias.md'
    ruta.write_text(ruta.read_text() + '- retoque a mano\n')
    memoria.hoy = lambda: date(2026, 11, 10)
    salida = memoria.purgar_caducados()
    assert [p['tema'] for p in salida['purgadas']] == ['lecciones']
    assert salida['omitidas'] == ['preferencias']
    assert 'Avisar.' in ruta.read_text() and 'retoque a mano' in ruta.read_text()
