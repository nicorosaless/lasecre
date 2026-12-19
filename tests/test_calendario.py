from datetime import datetime
import json
import subprocess
import pytest
from lasecre.calendario import Calendarios, CalendarioError


def ejecutar(datos):
    def run(cmd, **kwargs):
        parametros = json.loads(cmd[-1])
        cid = parametros['calendarId']
        assert parametros['singleEvents'] is True
        assert parametros['timeZone'] == 'Europe/Madrid'
        assert parametros['timeMin'] == '2026-10-24T00:00:00+02:00'
        assert parametros['timeMax'] == '2026-10-27T00:00:00+01:00'
        return subprocess.CompletedProcess(cmd, 0, json.dumps({'successful':True,'data':datos(cid,parametros)}), '')
    return run


def test_filtra_persona_y_pagina_sin_perder_dias_completos():
    def datos(cid, params):
        assert cid == 'otra@example.invalid'
        if 'pageToken' not in params:
            return {'items':[{'id':'a','start':{'date':'2026-10-24'},'end':{'date':'2026-10-25'}}], 'nextPageToken':'segunda'}
        return {'items':[{'id':'b','start':{'dateTime':'2026-10-26T10:00:00+01:00'},'end':{'dateTime':'2026-10-26T11:00:00+01:00'}}]}
    c=Calendarios({'dueno':'dueno@example.invalid','otra':'otra@example.invalid'}, ejecutar=ejecutar(datos))
    result=c.consultar('otra','2026-10-24','2026-10-27')
    assert [e['persona'] for e in result['eventos']] == ['otra','otra']
    assert result['conteos'] == {'otra':2}
    assert result['eventos'][0]['dia_completo'] is True
    assert result['eventos'][1]['inicio'] == '2026-10-26T10:00:00+01:00'


def test_ambos_conserva_origen_de_cada_evento():
    c=Calendarios({'dueno':'dueno@example.invalid','otra':'otra@example.invalid'}, ejecutar=ejecutar(lambda *_:{'items':[{'id':'a','start':{'date':'2026-10-24'},'end':{'date':'2026-10-25'}}]}))
    result=c.consultar('ambos','2026-10-24','2026-10-27')
    assert result['conteos'] == {'dueno':1,'otra':1}
    assert {e['persona'] for e in result['eventos']} == {'dueno','otra'}


@pytest.mark.parametrize('persona,desde,hasta', [('otro','2026-10-24','2026-10-27'),('dueno','2026-10-27','2026-10-24'),('dueno','2026-10-24','2027-10-27'),('dueno','hoy','mañana')])
def test_rechaza_consultas_invalidas_antes_de_la_red(persona,desde,hasta):
    def nunca(*args, **kw): pytest.fail('No debe invocar Composio')
    with pytest.raises(CalendarioError):
        Calendarios({'dueno':'n','otra':'c'},ejecutar=nunca).consultar(persona,desde,hasta)


def test_error_de_un_calendario_no_parece_disponibilidad_libre():
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd,0,json.dumps({'successful':False,'error':'fallo privado'}),'')
    with pytest.raises(CalendarioError):
        Calendarios({'dueno':'n','otra':'c'},ejecutar=run).consultar('ambos','2026-10-24','2026-10-27')


def test_paginacion_que_no_avanza_no_cuelga_el_agente():
    c=Calendarios({'dueno':'n'},ejecutar=ejecutar(lambda *_:{'items':[], 'nextPageToken':'repetido'}))
    with pytest.raises(CalendarioError, match='no avanza'):
        c.consultar('dueno','2026-10-24','2026-10-27')


def test_respuesta_incompleta_no_parece_agenda_vacia():
    c=Calendarios({'dueno':'n'},ejecutar=ejecutar(lambda *_:{}))
    with pytest.raises(CalendarioError, match='incompleta'):
        c.consultar('dueno','2026-10-24','2026-10-27')


def test_lee_siempre_con_la_cuenta_google():
    """Caso real (2026-11-18): Composio tiene dos cuentas de Calendar y sin
    --account a veces elegía la de la UPC, que no ve el calendario de Gmail de
    la persona («Calendar not found»)."""
    ordenes = []
    def run(cmd, **kwargs):
        ordenes.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({'successful': True, 'data': {'items': []}}), '')
    Calendarios({'dueno': 'n'}, ejecutar=run).consultar('dueno', '2026-10-24', '2026-10-27')
    assert ordenes and all(c[c.index('--account') + 1] == 'google' for c in ordenes)


class ComposioDoble:
    """Hace de `lasecre.composio.Composio`: registra cuenta y datos de cada llamada."""

    def __init__(self, datos, barrera=None):
        self.datos, self.barrera, self.llamadas = datos, barrera, []

    def ejecutar(self, slug, params, cuenta=None, timeout_s=None):
        assert timeout_s is not None and timeout_s <= 30  # el tope de 60 s se reparte por página
        self.llamadas.append((slug, params['calendarId'], cuenta))
        if self.barrera:
            self.barrera.wait()  # en serie no se abriría: las dos personas van a la vez
        respuesta = self.datos(params['calendarId'], params)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta


def test_con_composio_lee_las_dos_personas_a_la_vez_con_la_cuenta_google():
    import threading
    doble = ComposioDoble(lambda cid, _p: {'items': [{'id': cid, 'start': {'date': '2026-10-24'}, 'end': {'date': '2026-10-25'}}]},
                          barrera=threading.Barrier(2, timeout=5))
    c = Calendarios({'dueno': 'dueno@example.invalid', 'otra': 'otra@example.invalid'}, composio=doble,
                    ejecutar=lambda *a, **k: pytest.fail('no debía usar la CLI'))
    result = c.consultar('ambos', '2026-10-24', '2026-10-27')
    assert result['conteos'] == {'dueno': 1, 'otra': 1}
    assert sorted(doble.llamadas) == [('GOOGLECALENDAR_EVENTS_LIST', 'dueno@example.invalid', 'google'),
                                      ('GOOGLECALENDAR_EVENTS_LIST', 'otra@example.invalid', 'google')]


def test_con_composio_un_fallo_de_una_persona_no_parece_agenda_libre():
    from lasecre.composio import ComposioError

    def datos(cid, _p):
        if cid == 'otra@example.invalid':
            return ComposioError('Calendar not found')
        return {'items': []}

    c = Calendarios({'dueno': 'dueno@example.invalid', 'otra': 'otra@example.invalid'}, composio=ComposioDoble(datos))
    with pytest.raises(CalendarioError, match='no equivale a una agenda libre.*Calendar not found'):
        c.consultar('ambos', '2026-10-24', '2026-10-27')
