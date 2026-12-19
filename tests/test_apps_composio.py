"""Todoist, Google Calendar y Gmail en una llamada: argv de Composio y respuestas enlatadas."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from ayudas import instalar_stub

from lasecre.composio import Composio
from lasecre.cua import CuaDriver
from lasecre.peticiones import Peticiones
from lasecre.rutas import Rutas
from lasecre.servicio import SecretariaError, Servicio

DUENO = 'marta@gmail.com'
OTRA = 'irene@example.com'
PRUEBAS = 'cal-pruebas@group.calendar.google.com'


class ComposioFalso:
    """Registra cada argv y contesta por slug; una lista se consume en orden."""

    def __init__(self, respuestas: dict):
        self.respuestas = respuestas
        self.llamadas: list[list[str]] = []

    def __call__(self, argv, **_kwargs):
        self.llamadas.append(argv)
        respuesta = self.respuestas[argv[2]]
        if isinstance(respuesta, list):
            respuesta = respuesta.pop(0)
        if callable(respuesta):  # por cuenta o por datos: las cuentas van en paralelo
            respuesta = respuesta(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps(respuesta), '')

    def datos(self, slug: str, n: int = 0) -> dict:
        argv = [a for a in self.llamadas if a[2] == slug][n]
        return json.loads(argv[argv.index('-d') + 1])

    def cuenta(self, slug: str, n: int = 0) -> str | None:
        argv = [a for a in self.llamadas if a[2] == slug][n]
        return argv[argv.index('--account') + 1] if '--account' in argv else None

    def slugs(self) -> list[str]:
        return [a[2] for a in self.llamadas]


def ok(data):
    return {'successful': True, 'data': data, 'error': None}


PROYECTOS = ok({'projects': [{'id': 'p1', 'name': 'Pruebas'}, {'id': 'p2', 'name': 'Inbox'},
                             {'id': 'p3', 'name': 'Matemáticas'}], 'next_cursor': None})
CALENDARIOS = ok({'calendars': [{'id': PRUEBAS, 'summary': 'Secre pruebas'},
                                {'id': DUENO, 'summary': DUENO, 'primary': True}]})


def tarea(id='t1', contenido='Comprar pan', proyecto='p1', due=None, prioridad=1, descripcion=''):
    return {'id': id, 'content': contenido, 'project_id': proyecto, 'due': due,
            'priority': prioridad, 'description': descripcion}


def evento(id='e1', inicio='2026-10-15T15:00:00Z', fin='2026-10-15T16:00:00Z', titulo='Prueba'):
    clave = 'date' if len(inicio) == 10 else 'dateTime'
    return {'id': id, 'summary': titulo, 'start': {clave: inicio}, 'end': {clave: fin}}


@pytest.fixture
def montar(tmp_path, reloj):
    abiertos = []

    def _montar(respuestas):
        falso = ComposioFalso(respuestas)
        stub, _registro, entorno = instalar_stub(tmp_path)
        rutas = Rutas(raiz_estado=tmp_path / 'estado')
        servicio = Servicio(rutas, driver=CuaDriver(binario=stub, entorno=entorno), reloj=reloj.ahora,
                            propietario=7, intervalo_s=0.01, composio=Composio(ejecutar=falso))
        (rutas.raiz_estado / 'calendarios.json').write_text(json.dumps({'dueno': DUENO, 'otra': OTRA}))
        abiertos.append(servicio)
        return servicio, falso

    yield _montar
    for servicio in abiertos:
        servicio.cerrar()


# --- Composio ---------------------------------------------------------------


def test_un_fallo_de_composio_es_un_error_con_su_motivo(montar):
    servicio, _ = montar({'TODOIST_CLOSE_TASK': {'successful': False, 'data': {},
                                                 'error': 'Invalid task ID format: 0000'}})
    with pytest.raises(SecretariaError, match='Invalid task ID format'):
        servicio.todoist_cerrar('0000')


def test_una_salida_ilegible_no_equivale_a_nada(tmp_path):
    def roto(argv, **_kw):
        return subprocess.CompletedProcess(argv, 1, '', 'boom')
    with pytest.raises(Exception, match='TODOIST_GET_ALL_TASKS'):
        Composio(ejecutar=roto).ejecutar('TODOIST_GET_ALL_TASKS', {})


def test_lee_la_salida_guardada_en_fichero(tmp_path):
    fichero = tmp_path / 'salida.json'
    fichero.write_text(json.dumps(ok({'messageId': 'm1'})))

    def guardado(argv, **_kw):
        return subprocess.CompletedProcess(argv, 0, json.dumps(
            {'successful': True, 'storedInFile': True, 'outputFilePath': str(fichero)}), '')
    assert Composio(ejecutar=guardado).ejecutar('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID', {}) == {'messageId': 'm1'}


# --- Todoist ----------------------------------------------------------------


def test_lista_tareas_con_filtro_proyecto_por_nombre_y_paginas(montar):
    servicio, falso = montar({
        'TODOIST_GET_ALL_PROJECTS': PROYECTOS,
        'TODOIST_GET_ALL_TASKS': [
            ok({'tasks': [tarea(due={'date': '2026-10-16T15:30:00Z', 'timezone': 'Europe/Madrid'},
                                prioridad=4, descripcion='x' * 500)], 'next_cursor': 'c2'}),
            ok({'tasks': [tarea(id='t2', proyecto='p3', due={'date': '2026-10-17'})], 'next_cursor': None}),
        ]})
    salida = servicio.todoist_tareas('today & #Pruebas')
    assert falso.datos('TODOIST_GET_ALL_TASKS')['filter'] == 'today & #Pruebas'
    assert falso.datos('TODOIST_GET_ALL_TASKS', 1)['cursor'] == 'c2'
    assert falso.cuenta('TODOIST_GET_ALL_TASKS') is None
    primera, segunda = salida['tareas']
    assert primera['proyecto'] == 'Pruebas' and primera['vence'] == '2026-10-16T17:30'
    assert primera['prioridad'] == 1 and len(primera['descripcion']) <= 200
    assert segunda['proyecto'] == 'Matemáticas' and segunda['vence'] == '2026-10-17'
    assert salida['completo'] is True


def test_sin_filtro_no_manda_filter(montar):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': PROYECTOS,
                              'TODOIST_GET_ALL_TASKS': ok({'tasks': [], 'next_cursor': None})})
    assert servicio.todoist_tareas()['tareas'] == []
    assert 'filter' not in falso.datos('TODOIST_GET_ALL_TASKS')


@pytest.mark.parametrize('vence, esperado', [
    ('2026-10-16', {'due_date': '2026-10-16'}),
    ('2026-10-16T17:30', {'due_datetime': '2026-10-16T15:30:00Z'}),
    ('2026-12-01T09:00', {'due_datetime': '2026-12-01T08:00:00Z'}),
    ('el viernes a las 9', {'due_string': 'el viernes a las 9', 'due_lang': 'es'}),
])
def test_crear_traduce_vence_al_campo_de_todoist(montar, vence, esperado):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': PROYECTOS,
                              'TODOIST_CREATE_TASK': ok(tarea(due={'date': '2026-10-16'}))})
    servicio.todoist_crear('Comprar pan', proyecto='pruebas', vence=vence)
    datos = falso.datos('TODOIST_CREATE_TASK')
    assert {k: v for k, v in datos.items() if k.startswith('due')} == esperado
    assert datos['project_id'] == 'p1'


def test_crear_resuelve_proyecto_sin_acentos_y_anota_recibo(montar):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': PROYECTOS,
                              'TODOIST_CREATE_TASK': ok(tarea(proyecto='p3'))})
    salida = servicio.todoist_crear('Repasar', proyecto='MATEMATICAS', prioridad=1, descripcion='tema 3')
    datos = falso.datos('TODOIST_CREATE_TASK')
    assert datos == {'content': 'Repasar', 'project_id': 'p3', 'priority': 4, 'description': 'tema 3'}
    assert salida['ok'] and salida['proyecto'] == 'Matemáticas' and salida['vence'] is None


def test_proyecto_desconocido_lista_los_que_hay(montar):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': [PROYECTOS, PROYECTOS]})
    with pytest.raises(SecretariaError, match='Pruebas, Inbox, Matemáticas'):
        servicio.todoist_crear('x', proyecto='Física')
    assert 'TODOIST_CREATE_TASK' not in falso.slugs()


def test_los_proyectos_se_leen_una_vez_por_proceso(montar):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': PROYECTOS,
                              'TODOIST_CREATE_TASK': ok(tarea())})
    servicio.todoist_crear('a', proyecto='Pruebas')
    servicio.todoist_crear('b', proyecto='Pruebas')
    assert falso.slugs().count('TODOIST_GET_ALL_PROJECTS') == 1


def test_actualizar_cerrar(montar):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': PROYECTOS,
                              'TODOIST_UPDATE_TASK': ok(tarea(contenido='Nuevo')),
                              'TODOIST_CLOSE_TASK': ok({})})
    salida = servicio.todoist_actualizar('t1', contenido='Nuevo', vence='2026-10-20')
    assert falso.datos('TODOIST_UPDATE_TASK') == {'task_id': 't1', 'content': 'Nuevo', 'due_date': '2026-10-20'}
    assert salida['contenido'] == 'Nuevo'
    assert servicio.todoist_cerrar('t1') == {'ok': True, 'id': 't1', 'cerrada': True}


def test_actualizar_sin_cambios_es_un_error(montar):
    servicio, _ = montar({})
    with pytest.raises(SecretariaError, match='nada que cambiar'):
        servicio.todoist_actualizar('t1')


def test_borrar_tarea_sin_peticion_explicita_pide_aprobacion(montar):
    servicio, falso = montar({'TODOIST_GET_ALL_PROJECTS': PROYECTOS, 'TODOIST_GET_TASK': ok(tarea()),
                              'TODOIST_DELETE_TASK': ok({'success': True})})
    pedidas = []
    servicio.solicitar_aprobacion = lambda accion, detalle: pedidas.append((accion, detalle)) or {
        'ok': False, 'aprobado': False, 'estado': 'fallida'}
    salida = servicio.todoist_borrar('t1')
    assert salida['ok'] is False and pedidas[0][0] == 'borrar' and 'Comprar pan' in pedidas[0][1]
    assert 'TODOIST_DELETE_TASK' not in falso.slugs()


def test_borrar_tarea_con_peticion_explicita_borra_sin_preguntar(montar):
    servicio, falso = montar({'TODOIST_DELETE_TASK': ok({'success': True})})
    servicio.solicitar_aprobacion = lambda *a: pytest.fail('no debía pedir aprobación')
    Peticiones(servicio.rutas.raiz_estado).anotar('Borra la tarea de comprar pan', servicio.reloj())
    assert servicio.todoist_borrar('t1', peticion_explicita='borra la tarea de comprar pan') == {
        'ok': True, 'id': 't1', 'borrada': True}
    assert falso.datos('TODOIST_DELETE_TASK') == {'task_id': 't1'}


# --- Calendar ---------------------------------------------------------------


def test_crear_evento_con_hora_de_madrid_sin_meet_y_cuenta_google(montar):
    servicio, falso = montar({'GOOGLECALENDAR_LIST_CALENDARS': CALENDARIOS,
                              'GOOGLECALENDAR_CREATE_EVENT': ok({'response_data': evento()})})
    salida = servicio.calendario_crear('Prueba', '2026-10-15T17:00', '2026-10-15T18:00',
                                       calendario='secre PRUEBAS', ubicacion='Casa')
    datos = falso.datos('GOOGLECALENDAR_CREATE_EVENT')
    assert datos == {'calendar_id': PRUEBAS, 'summary': 'Prueba', 'start_datetime': '2026-10-15T17:00:00',
                     'end_datetime': '2026-10-15T18:00:00', 'timezone': 'Europe/Madrid',
                     'create_meeting_room': False, 'location': 'Casa'}
    assert falso.cuenta('GOOGLECALENDAR_CREATE_EVENT') == 'google'
    assert salida['inicio'] == '2026-10-15T17:00' and salida['fin'] == '2026-10-15T18:00'


def test_crear_evento_de_dia_completo_y_cuenta_upc(montar):
    servicio, falso = montar({'GOOGLECALENDAR_CREATE_EVENT': ok({'response_data': evento(
        inicio='2026-10-15', fin='2026-10-16')})})
    salida = servicio.calendario_crear('Fiesta', '2026-10-15', '2026-10-16', cuenta='upc')
    datos = falso.datos('GOOGLECALENDAR_CREATE_EVENT')
    assert datos['start_date'] == '2026-10-15' and datos['end_date'] == '2026-10-16'
    assert datos['calendar_id'] == 'primary' and falso.cuenta('GOOGLECALENDAR_CREATE_EVENT') == 'upc'
    assert salida['dia_completo'] is True


def test_el_calendario_de_dueno_es_el_por_defecto(montar):
    servicio, falso = montar({'GOOGLECALENDAR_CREATE_EVENT': ok({'response_data': evento()})})
    servicio.calendario_crear('x', '2026-10-15T17:00', '2026-10-15T18:00')
    assert falso.datos('GOOGLECALENDAR_CREATE_EVENT')['calendar_id'] == DUENO


@pytest.mark.parametrize('calendario', ['otra', OTRA])
def test_no_escribe_en_el_calendario_de_la_otra_persona(montar, calendario):
    servicio, falso = montar({})
    with pytest.raises(SecretariaError, match='otra persona'):
        servicio.calendario_crear('x', '2026-10-15T17:00', '2026-10-15T18:00', calendario=calendario)
    with pytest.raises(SecretariaError, match='otra persona'):
        servicio.calendario_borrar('e1', calendario=calendario, peticion_explicita='sí')
    assert falso.llamadas == []


def test_fechas_mal_formadas_o_fin_antes_de_inicio(montar):
    servicio, _ = montar({})
    with pytest.raises(SecretariaError, match='YYYY-MM-DD'):
        servicio.calendario_crear('x', 'mañana a las 5', '2026-10-15T18:00')
    with pytest.raises(SecretariaError, match='posterior'):
        servicio.calendario_crear('x', '2026-10-15T18:00', '2026-10-15T17:00')


def test_buscar_eventos_lee_a_la_otra_persona_y_normaliza_horas(montar):
    servicio, falso = montar({'GOOGLECALENDAR_EVENTS_LIST': ok({'items': [evento()], 'nextPageToken': None})})
    salida = servicio.calendario_buscar(desde='2026-10-15', hasta='2026-10-16', consulta='Prueba',
                                        calendario='otra')
    datos = falso.datos('GOOGLECALENDAR_EVENTS_LIST')
    assert datos['calendarId'] == OTRA and datos['query'] == 'Prueba' and datos['singleEvents'] is True
    assert datos['timeMin'] == '2026-10-15T00:00:00+02:00' and datos['timeMax'] == '2026-10-16T00:00:00+02:00'
    assert salida['eventos'] == [{'id': 'e1', 'titulo': 'Prueba', 'inicio': '2026-10-15T17:00',
                                  'fin': '2026-10-15T18:00', 'calendario': 'otra', 'dia_completo': False}]


def test_buscar_rechaza_mas_de_90_dias(montar):
    servicio, _ = montar({})
    with pytest.raises(SecretariaError, match='90'):
        servicio.calendario_buscar(desde='2026-01-01', hasta='2026-06-01')


def test_mover_conserva_la_duracion(montar):
    servicio, falso = montar({
        'GOOGLECALENDAR_EVENTS_GET': ok(evento(inicio='2026-10-15T15:00:00Z', fin='2026-10-15T16:30:00Z')),
        'GOOGLECALENDAR_PATCH_EVENT': ok(evento(inicio='2026-10-15T17:00:00Z', fin='2026-10-15T18:30:00Z'))})
    salida = servicio.calendario_modificar('e1', inicio='2026-10-15T19:00')
    datos = falso.datos('GOOGLECALENDAR_PATCH_EVENT')
    assert datos == {'calendar_id': DUENO, 'event_id': 'e1', 'start_time': '2026-10-15T19:00:00',
                     'end_time': '2026-10-15T20:30:00', 'timezone': 'Europe/Madrid'}
    assert salida['inicio'] == '2026-10-15T19:00' and salida['fin'] == '2026-10-15T20:30'


def test_modificar_con_inicio_y_fin_no_lee_el_evento(montar):
    servicio, falso = montar({'GOOGLECALENDAR_PATCH_EVENT': ok(evento())})
    servicio.calendario_modificar('e1', inicio='2026-10-15T17:00', fin='2026-10-15T18:00', titulo='Otro')
    assert falso.slugs() == ['GOOGLECALENDAR_PATCH_EVENT']
    assert falso.datos('GOOGLECALENDAR_PATCH_EVENT')['summary'] == 'Otro'


def test_borrar_evento_sin_peticion_explicita_pide_aprobacion(montar):
    servicio, falso = montar({'GOOGLECALENDAR_EVENTS_GET': ok(evento(titulo='Cena')),
                              'GOOGLECALENDAR_DELETE_EVENT': ok({'response_data': {'status': 'success'}})})
    pedidas = []
    servicio.solicitar_aprobacion = lambda accion, detalle: pedidas.append((accion, detalle)) or {
        'ok': True, 'aprobado': True, 'estado': 'trabajando'}
    assert servicio.calendario_borrar('e1')['ok'] is True
    assert pedidas[0][0] == 'borrar' and 'Cena' in pedidas[0][1]
    assert falso.datos('GOOGLECALENDAR_DELETE_EVENT') == {'calendar_id': DUENO, 'event_id': 'e1'}


# --- Gmail ------------------------------------------------------------------


def correo(id, fecha, cuerpo='Hola ' * 100):
    return {'messageId': id, 'sender': 'a@b.c', 'subject': f'Asunto {id}', 'messageTimestamp': fecha,
            'preview': {'body': cuerpo, 'subject': f'Asunto {id}'}, 'messageText': ''}


def test_buscar_correo_sin_cuerpo_y_con_cuenta(montar):
    servicio, falso = montar({'GMAIL_FETCH_EMAILS': ok({'messages': [correo('m1', '2026-10-13T10:00:00Z')]})})
    salida = servicio.correo_buscar('from:upc', maximo=99, incluir_cuerpo=0)
    datos = falso.datos('GMAIL_FETCH_EMAILS')
    assert datos == {'query': 'from:upc', 'max_results': 25, 'user_id': 'me',
                     'include_payload': False, 'verbose': False}
    assert falso.cuenta('GMAIL_FETCH_EMAILS') == 'google'
    m = salida['correos'][0]
    assert m['id'] == 'm1' and m['asunto'] == 'Asunto m1' and m['cuenta'] == 'google'
    assert len(m['extracto']) <= 200


def por_cuenta(respuestas: dict):
    def responder(argv):
        respuesta = respuestas[argv[argv.index('--account') + 1]]
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta
    return responder


def test_buscar_correo_en_ambas_cuentas_marca_la_cuenta(montar):
    servicio, falso = montar({'GMAIL_FETCH_EMAILS': por_cuenta({
        'google': ok({'messages': [correo('g1', '2026-10-13T08:00:00Z'), correo('g2', '2026-10-13T10:00:00Z')]}),
        'upc': ok({'messages': [correo('u1', '2026-10-13T09:00:00Z')]})})})
    salida = servicio.correo_buscar(cuenta='ambas', maximo=2)
    assert sorted(falso.cuenta('GMAIL_FETCH_EMAILS', i) for i in (0, 1)) == ['google', 'upc']
    assert falso.datos('GMAIL_FETCH_EMAILS', 1)['max_results'] == 2
    assert [(m['id'], m['cuenta']) for m in salida['correos']] == [
        ('g2', 'google'), ('u1', 'upc'), ('g1', 'google')]
    assert salida['completo'] is True and 'errores' not in salida


def test_buscar_correo_en_ambas_con_una_cuenta_caida_lo_dice(montar):
    servicio, _ = montar({'GMAIL_FETCH_EMAILS': por_cuenta({
        'google': ok({'messages': [correo('g1', '2026-10-13T08:00:00Z')]}),
        'upc': {'successful': False, 'data': {}, 'error': 'token caducado'}})})
    salida = servicio.correo_buscar(cuenta='ambas')
    assert [m['id'] for m in salida['correos']] == ['g1']
    assert salida['completo'] is False
    assert 'token caducado' in salida['errores']['upc']


def test_buscar_correo_con_todas_las_cuentas_caidas_es_un_error(montar):
    servicio, _ = montar({'GMAIL_FETCH_EMAILS': por_cuenta({
        'google': {'successful': False, 'data': {}, 'error': 'sin red'},
        'upc': {'successful': False, 'data': {}, 'error': 'token caducado'}})})
    with pytest.raises(SecretariaError, match='token caducado'):
        servicio.correo_buscar(cuenta='ambas')


def test_buscar_correo_da_el_hilo_y_si_hay_adjuntos(montar):
    servicio, _ = montar({'GMAIL_FETCH_EMAILS': ok({'messages': [
        {**correo('m1', '2026-10-13T10:00:00Z'), 'threadId': 't1', 'attachmentList': [{'filename': 'a.pdf'}]},
        {**correo('m2', '2026-10-13T09:00:00Z'), 'threadId': 't2'}]})})
    correos = servicio.correo_buscar()['correos']
    assert [(m['thread_id'], m['tiene_adjuntos']) for m in correos] == [('t1', True), ('t2', False)]


def test_buscar_correo_con_consulta_trae_ya_el_texto_de_los_tres_primeros(montar):
    """Composio con `verbose` da el texto en la misma llamada (0,7 s): sin
    `incluir_cuerpo`, una búsqueda con consulta ya lo trae y no hace falta
    `correo_leer`, que costaba una ronda del modelo."""
    lista = [{**correo(f'm{i}', f'2026-10-13T1{i}:00:00Z'), 'messageText': f'cuerpo {i} ' + 'y' * 5000}
             for i in range(6)]
    servicio, falso = montar({'GMAIL_FETCH_EMAILS': ok({'messages': lista})})
    correos = servicio.correo_buscar('from:link.com')['correos']
    assert falso.datos('GMAIL_FETCH_EMAILS')['verbose'] is True
    assert falso.datos('GMAIL_FETCH_EMAILS')['include_payload'] is False
    assert falso.slugs() == ['GMAIL_FETCH_EMAILS']
    con_texto = [m for m in correos if 'texto' in m]
    assert [m['id'] for m in con_texto] == ['m5', 'm4', 'm3']
    assert len(con_texto[0]['texto']) == 4000  # el primero, casi entero
    assert all(len(m['texto']) == 1500 for m in con_texto[1:])
    assert all(m['recortado'] for m in con_texto)


def test_buscar_correo_con_cuerpo_lee_aparte_los_que_vienen_sin_texto(montar):
    def mensaje(argv):
        datos = json.loads(argv[argv.index('-d') + 1])
        return ok({**correo(datos['message_id'], '2026-10-13T10:00:00Z'), 'messageText': 'y' * 3000})

    servicio, falso = montar({
        'GMAIL_FETCH_EMAILS': ok({'messages': [correo(f'm{i}', f'2026-10-13T1{i}:00:00Z') for i in range(8)]}),
        'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': mensaje})
    correos = servicio.correo_buscar(incluir_cuerpo=99)['correos']
    con_texto = [m for m in correos if 'texto' in m]
    assert len(con_texto) == 5  # tope: 5 correos
    assert [m['id'] for m in con_texto] == [m['id'] for m in correos[:5]]
    assert len(con_texto[0]['texto']) == 3000 and not con_texto[0]['recortado']
    assert all(len(m['texto']) == 1500 and m['recortado'] for m in con_texto[1:])
    assert falso.slugs().count('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID') == 5


def test_buscar_correo_sin_incluir_cuerpo_no_lee_nada_mas(montar):
    servicio, falso = montar({'GMAIL_FETCH_EMAILS': ok({'messages': [correo('m1', '2026-10-13T10:00:00Z')]})})
    servicio.correo_buscar()
    assert falso.slugs() == ['GMAIL_FETCH_EMAILS']


def test_buscar_correo_con_cuerpo_y_una_lectura_fallida_sigue(montar):
    def mensaje(argv):
        datos = json.loads(argv[argv.index('-d') + 1])
        if datos['message_id'] == 'm1':
            return {'successful': False, 'data': {}, 'error': 'borrado'}
        return ok({**correo(datos['message_id'], '2026-10-13T10:00:00Z'), 'messageText': 'hola'})

    servicio, _ = montar({
        'GMAIL_FETCH_EMAILS': ok({'messages': [correo('m1', '2026-10-13T11:00:00Z'), correo('m2', '2026-10-13T10:00:00Z')]}),
        'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': mensaje})
    m1, m2 = servicio.correo_buscar(incluir_cuerpo=2)['correos']
    assert 'texto' not in m1 and 'borrado' in m1['texto_error']
    assert m2['texto'] == 'hola' and m2['recortado'] is False


def test_leer_correo_devuelve_texto_recortado(montar):
    servicio, falso = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': ok({
        **correo('m1', '2026-10-13T10:00:00Z'), 'to': 'yo@x', 'messageText': 'x' * 9000,
        'attachmentList': [{'filename': 'a.pdf'}], 'payload': {'parts': []}})})
    salida = servicio.correo_leer('m1', cuenta='upc')
    assert falso.datos('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID') == {'message_id': 'm1', 'format': 'full',
                                                                'user_id': 'me'}
    assert falso.cuenta('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID') == 'upc'
    assert len(salida['texto']) == 4000 and salida['recortado'] is True
    assert salida['adjuntos'] == ['a.pdf'] and 'payload' not in salida


def test_leer_correo_sin_message_text_usa_la_parte_de_texto(montar):
    import base64
    plano = base64.urlsafe_b64encode('Hola la persona'.encode()).decode()
    servicio, _ = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': ok({
        **correo('m1', '2026-10-13T10:00:00Z'), 'messageText': '',
        'payload': {'mimeType': 'multipart/alternative', 'parts': [
            {'mimeType': 'text/html', 'body': {'data': ''}},
            {'mimeType': 'text/plain', 'body': {'data': plano}}]}})})
    assert servicio.correo_leer('m1')['texto'] == 'Hola la persona'


def leer_por_id(fallan=()):
    def responder(argv):
        datos = json.loads(argv[argv.index('-d') + 1])
        if datos['message_id'] in fallan:
            return {'successful': False, 'data': {}, 'error': 'borrado'}
        return ok({**correo(datos['message_id'], '2026-10-13T10:00:00Z'), 'messageText': 'x' * 9000,
                   'threadId': 't-' + datos['message_id']})
    return responder


def test_leer_varios_correos_en_una_llamada(montar):
    """`correo_leer` ×2 seguidas era la secuencia más repetida (36 en el
    registro del 10 de diciembre): una ronda del modelo por correo."""
    servicio, falso = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': leer_por_id()})
    salida = servicio.correo_leer(mensaje_ids=['m1', 'm2', 'm3'], cuenta='upc')
    assert falso.slugs().count('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID') == 3
    assert salida['ok'] is True and salida['completo'] is True
    assert [m['id'] for m in salida['correos']] == ['m1', 'm2', 'm3']
    assert all(m['cuenta'] == 'upc' and len(m['texto']) == 4000 and m['recortado']
               for m in salida['correos'])
    assert salida['correos'][1]['thread_id'] == 't-m2'


def test_leer_varios_correos_con_uno_fallido_sigue_y_lo_dice(montar):
    servicio, _ = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': leer_por_id(fallan={'m2'})})
    salida = servicio.correo_leer(mensaje_ids=['m1', 'm2'])
    assert [m['id'] for m in salida['correos']] == ['m1']
    assert salida['completo'] is False and 'borrado' in salida['errores']['m2']


def test_leer_varios_correos_todos_fallidos_es_un_error(montar):
    servicio, _ = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': leer_por_id(fallan={'m1', 'm2'})})
    with pytest.raises(SecretariaError, match='borrado'):
        servicio.correo_leer(mensaje_ids=['m1', 'm2'])


def test_leer_correo_acepta_una_lista_en_mensaje_id_y_quita_repetidos(montar):
    servicio, falso = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': leer_por_id()})
    salida = servicio.correo_leer(['m1', ' m1 ', 'm2'])
    assert [m['id'] for m in salida['correos']] == ['m1', 'm2']
    assert falso.slugs().count('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID') == 2


def test_leer_correo_con_mas_de_cinco_ids_lo_dice_sin_leer(montar):
    servicio, falso = montar({'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID': leer_por_id()})
    with pytest.raises(SecretariaError, match='5'):
        servicio.correo_leer(mensaje_ids=[f'm{i}' for i in range(6)])
    assert falso.slugs() == []


def test_leer_correo_sin_ningun_id_es_un_error(montar):
    servicio, _ = montar({})
    with pytest.raises(SecretariaError, match='id'):
        servicio.correo_leer(mensaje_ids=[])


def test_buscar_correo_da_el_extracto_aunque_solo_venga_el_snippet(montar):
    """Sin `preview` ni texto (la API de Gmail pura), el `snippet` es el extracto."""
    m = {'messageId': 'm1', 'sender': 'a@b.c', 'subject': 'Beca', 'messageTimestamp': '2026-10-13T10:00:00Z',
         'snippet': 'Te confirmamos la beca &amp; el importe   de 300 €'}
    servicio, _ = montar({'GMAIL_FETCH_EMAILS': ok({'messages': [m]})})
    (salida,) = servicio.correo_buscar()['correos']
    assert salida['extracto'] == 'Te confirmamos la beca & el importe de 300 €'
    assert (salida['de'], salida['asunto'], salida['fecha']) == ('a@b.c', 'Beca', '2026-10-13T10:00:00Z')


def test_cuenta_de_correo_desconocida(montar):
    servicio, _ = montar({})
    with pytest.raises(SecretariaError, match='google'):
        servicio.correo_buscar(cuenta='hotmail')
