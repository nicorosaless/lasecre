"""Búsqueda BM25 en la memoria: códigos técnicos, ranking y consultas vacías."""
from datetime import date

import pytest

from lasecre.memoria import MemoriaRepo


@pytest.fixture
def memoria(tmp_path):
    repo = MemoriaRepo(tmp_path / 'memoria', hoy=lambda: date(2026, 11, 30))
    repo.inicializar('# Memoria\n\n## Índice\n')
    return repo


def temas(memoria, consulta):
    return [n['tema'] for n in memoria.buscar(consulta)['notas']]


def test_encuentra_codigos_de_error_y_de_practica(memoria):
    memoria.guardar('maquina', 'proxy', 'El proxy de CLIs devuelve 429 cuando se acaba la cuota.', 'telegram:marta')
    memoria.guardar('maquina', 'puerto', 'El servidor de modelos escucha en el 8317.', 'telegram:marta')
    memoria.guardar('universidad/sbc', 'entrega', 'La P3 de SBC se entrega por Atenea.', 'telegram:marta')
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    assert temas(memoria, '429') == ['maquina']
    assert temas(memoria, 'error 429 del proxy') == ['maquina']
    assert temas(memoria, '8317') == ['maquina']
    assert temas(memoria, 'P3') == ['universidad/sbc']
    assert temas(memoria, 'p3 sbc') == ['universidad/sbc']
    assert temas(memoria, '503') == []


def test_ordena_por_relevancia_no_por_ruta(memoria):
    memoria.guardar('accesos', 'chrome', 'El Chrome persistente sirve para el Racó.', 'telegram:marta')
    memoria.guardar('accesos', 'vpn', 'La VPN de la UPC no hace falta en casa.', 'telegram:marta')
    memoria.guardar('accesos', 'ssh', 'Por SSH se entra con Tailscale.', 'telegram:marta')
    memoria.guardar('universidad/practicas', 'sbc', 'Las prácticas de SBC salen en el Racó.', 'telegram:marta')
    memoria.guardar('universidad/practicas', 'raco', 'El Racó publica las prácticas los lunes.', 'telegram:marta')
    # Por ruta saldría antes «accesos»; el Racó pesa más donde sale dos veces.
    assert temas(memoria, 'racó') == ['universidad/practicas', 'accesos']
    # Dos palabras se piden las dos, con o sin plural.
    assert temas(memoria, 'práctica del racó') == ['universidad/practicas']


def test_una_consulta_larga_no_exige_todas_las_palabras(memoria):
    memoria.guardar('maquina', 'proxy', 'El proxy de CLIs devuelve 429 cuando se acaba la cuota.', 'telegram:marta')
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    assert temas(memoria, 'qué hago si el proxy devuelve un 429 otra vez') == ['maquina']


def test_consulta_vacia_o_solo_palabras_vacias(memoria):
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    assert memoria.buscar('') == {'ok': True, 'notas': []}
    assert memoria.buscar('   ') == {'ok': True, 'notas': []}
    assert memoria.buscar('de la que') == {'ok': True, 'notas': []}


def test_no_busca_en_casos_propuestas_indice_ni_dreams(memoria):
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    for ruta in ('casos/2026/2026-11-30-gmail.md', 'propuestas/gmail.md', 'DREAMS.md'):
        destino = memoria.raiz / ruta
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text('# gmail\n- gmail gmail gmail\n')
    (memoria.raiz / 'MEMORY.md').write_text('# Memoria\n- gmail [[preferencias]]\n')
    assert temas(memoria, 'gmail') == ['preferencias']


def test_devuelve_como_mucho_ocho_notas_con_su_forma(memoria):
    for n in range(10):
        memoria.guardar(f'tema-{chr(97 + n)}', 'clave', f'Nota de prueba numero {n} sobre gmail.', 'telegram:marta')
    salida = memoria.buscar('gmail')
    assert salida['ok'] is True and len(salida['notas']) == 8
    assert set(salida['notas'][0]) >= {'ok', 'tema', 'texto', 'version', 'enlaces'}
