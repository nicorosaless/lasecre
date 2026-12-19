from datetime import date
from pathlib import Path
import subprocess
import pytest
from tests import privado

from lasecre.memoria import MemoriaRepo, MemoriaError


def test_recupera_una_preferencia_en_otra_instancia_y_conserva_su_fuente(tmp_path):
    repo = MemoriaRepo(tmp_path / 'memoria')
    repo.inicializar('# Memoria\n\n## Índice\n- [[preferencias]]\n')
    repo.guardar('preferencias', 'correo', 'La persona quiere solo Gmail personal.', 'telegram:peticion-marta')
    nuevo = MemoriaRepo(tmp_path / 'memoria')
    resultado = nuevo.buscar('Gmail')
    assert resultado['notas'][0]['tema'] == 'preferencias'
    assert 'La persona quiere solo Gmail personal.' in resultado['notas'][0]['texto']
    assert 'source: telegram:peticion-marta' in resultado['notas'][0]['texto']
    assert subprocess.check_output(['git', '-C', str(repo.raiz), 'rev-list', '--count', 'HEAD'], text=True).strip() == '2'


@pytest.fixture
def memoria(tmp_path):
    repo = MemoriaRepo(tmp_path / 'memoria', hoy=lambda: date(2026, 10, 6))
    repo.inicializar('# Memoria\n\n## Índice\n')
    return repo


def test_corrige_un_recuerdo_sin_duplicarlo_y_no_commit_si_no_cambia(memoria):
    memoria.guardar('preferencias', 'correo', 'La persona quiere correo UPC.', 'telegram:primera-peticion')
    memoria.guardar('preferencias', 'correo', 'La persona quiere solo Gmail.', 'telegram:correccion',
        version_leida=memoria.leer('preferencias')['version'])
    memoria.guardar('preferencias', 'estilo', 'Respuestas breves.', 'telegram:preferencia')
    n = memoria._git('rev-list', '--count', 'HEAD')
    assert memoria.guardar('preferencias', 'correo', 'La persona quiere solo Gmail.', 'telegram:correccion')['cambio'] is False
    assert memoria._git('rev-list', '--count', 'HEAD') == n
    texto = memoria.leer('preferencias')['texto']
    assert texto.count('id: correo;') == 1
    assert 'correo UPC' not in texto
    assert 'solo Gmail' in texto


def test_observacion_caducada_no_aparece_en_lectura_o_busqueda(memoria):
    memoria.guardar('universidad/sbc', 'practicas', 'SBC no tiene prácticas publicadas.', 'https://raco.fib.upc.edu/practiques/llista.jsp?espai=270424', '2026-10-06')
    assert memoria.buscar('prácticas')['notas']
    memoria.hoy = lambda: date(2026, 10, 7)
    assert memoria.buscar('prácticas')['notas'] == []
    assert 'no tiene prácticas' not in memoria.leer('universidad/sbc')['texto']
    assert 'no tiene prácticas' in (memoria.raiz / 'universidad/sbc.md').read_text()


@pytest.mark.parametrize('texto,fuente', [
    ('password=ejemplo-no-real', 'telegram:peticion'),
    ('Mi contraseña es ejemplo-no-real', 'telegram:peticion'),
    ('El código es 123456', 'telegram:peticion'),
    ('otpauth://totp/UPC?secret=JBSWY3DPEHPK3PXP', 'telegram:peticion'),
    ('Nota normal', 'https://login.upc.edu/realms/upc/auth?code=secreto'),
])
def test_no_guarda_secretos_ni_en_el_historial(memoria, texto, fuente):
    with pytest.raises(MemoriaError):
        memoria.guardar('preferencias', 'secreto', texto, fuente)
    assert memoria._git('rev-list', '--count', 'HEAD') == '1'
    assert not (memoria.raiz / 'preferencias.md').exists()


def test_no_lee_ni_escribe_fuera_del_repo_por_ruta_o_enlace(memoria, tmp_path):
    ajeno = tmp_path / 'ajeno.md'; ajeno.write_text('contenido ajeno')
    (memoria.raiz / 'escape.md').symlink_to(ajeno)
    for ruta in ['../ajeno', 'escape']:
        with pytest.raises(MemoriaError): memoria.leer(ruta)
    assert ajeno.read_text() == 'contenido ajeno'


def test_no_incluye_cambios_ajenos_en_un_commit(memoria):
    (memoria.raiz / 'ajeno.md').write_text('cambio pendiente')
    assert memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')['cambio'] is True
    assert memoria._git('rev-list', '--count', 'HEAD') == '2'
    assert '?? ajeno.md' in memoria._git('status', '--porcelain').splitlines()
    assert 'ajeno.md' not in memoria._git('show', '--name-only', '--format=', 'HEAD').split()


@privado.ficheros("scripts/secre-memoria.py")
def test_instalador_preserva_correcciones(tmp_path):
    import subprocess
    import sys
    repo = Path(__file__).resolve().parents[1]
    estado, perfil = tmp_path / 'estado', tmp_path / 'perfil'
    comando = [sys.executable, str(repo / 'scripts/secre-memoria.py'),
               '--estado', str(estado), '--perfil', str(perfil)]
    subprocess.run(comando, check=True, capture_output=True)
    memoria = MemoriaRepo(estado / 'memoria')
    memoria.guardar('preferencias', 'correo', 'Preferencia corregida para esta prueba.', 'prueba:instalador',
        version_leida=memoria.leer('preferencias')['version'])
    subprocess.run(comando, check=True, capture_output=True)
    assert 'Preferencia corregida' in memoria.leer('preferencias')['texto']
    assert (perfil / 'memories/MEMORY.md').resolve() == estado / 'memoria/MEMORY.md'
    assert memoria._git('remote') == ''


def test_busca_igual_con_o_sin_tildes_y_mayusculas(memoria):
    memoria.guardar('accesos', 'raco', 'Racó usa el Chrome persistente de Ubuntu.', 'telegram:marta')
    memoria.guardar('lecciones', 'lista', 'Sin prácticas en Racó es un resultado válido.', 'telegram:marta')
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    temas = lambda c: [n['tema'] for n in memoria.buscar(c)['notas']]
    assert temas('raco') == temas('Racó') == temas('RACÓ') == ['accesos', 'lecciones']
    assert temas('practicas raco') == ['lecciones']
    assert temas('raco gmail') == []


def test_rechaza_guardar_sobre_una_version_vieja_y_devuelve_la_actual(memoria):
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    vista = memoria.leer('preferencias')
    otra = memoria.leer('lecciones')
    memoria.guardar('preferencias', 'estilo', 'Respuestas breves.', 'telegram:marta')
    n = memoria._git('rev-list', '--count', 'HEAD')
    conflicto = memoria.guardar('preferencias', 'correo', 'Gmail y UPC.', 'telegram:marta',
        version_leida=vista['version'])
    assert conflicto['ok'] is False and conflicto['estado'] == 'conflicto'
    assert 'Respuestas breves.' in conflicto['actual']
    assert conflicto['version'] == memoria.leer('preferencias')['version'] != vista['version']
    assert memoria._git('rev-list', '--count', 'HEAD') == n
    assert 'Gmail y UPC.' not in memoria.leer('preferencias')['texto']
    assert memoria.guardar('lecciones', 'lista', 'Lista vacía es válida.', 'telegram:marta',
        version_leida=otra['version'])['ok'] is True
    assert memoria.guardar('preferencias', 'correo', 'Gmail y UPC.', 'telegram:marta',
        version_leida=conflicto['version'])['cambio'] is True


def test_sobrescribir_una_clave_vigente_exige_haberla_leido(memoria):
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    n = memoria._git('rev-list', '--count', 'HEAD')
    salida = memoria.guardar('preferencias', 'correo', 'Gmail y UPC.', 'telegram:marta')
    assert salida['ok'] is False and salida['estado'] == 'conflicto'
    assert 'Solo Gmail.' in salida['actual']
    assert memoria._git('rev-list', '--count', 'HEAD') == n
    assert memoria.guardar('preferencias', 'estilo', 'Breve.', 'telegram:marta')['ok'] is True


def test_olvidar_retira_la_entrada_con_su_commit(memoria):
    memoria.guardar('preferencias', 'correo', 'Solo Gmail.', 'telegram:marta')
    memoria.guardar('preferencias', 'estilo', 'Breve.', 'telegram:marta')
    salida = memoria.olvidar('preferencias', 'correo', memoria.leer('preferencias')['version'])
    assert salida['ok'] is True
    texto = memoria.leer('preferencias')['texto']
    assert 'Solo Gmail.' not in texto and 'Breve.' in texto
    assert memoria._git('log', '-1', '--format=%s') == 'olvidar preferencias/correo'
    assert memoria.olvidar('preferencias', 'correo', None)['estado'] == 'no_existe'
