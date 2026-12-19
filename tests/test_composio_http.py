"""Composio por HTTP: misma salida que la CLI, una conexión reutilizada y la CLI de respaldo."""
from __future__ import annotations

import http.client
import json
import subprocess
import threading

import pytest

from lasecre.composio import ClienteHTTP, Composio, ComposioError, en_paralelo

CUENTAS = [
    {'id': 'ca_g_cal', 'alias': 'google', 'status': 'ACTIVE', 'user_id': 'consumer-1', 'toolkit': {'slug': 'googlecalendar'}},
    {'id': 'ca_u_cal', 'alias': 'upc', 'status': 'ACTIVE', 'user_id': 'consumer-1', 'toolkit': {'slug': 'googlecalendar'}},
    {'id': 'ca_g_mail', 'alias': 'google', 'status': 'ACTIVE', 'user_id': 'consumer-1', 'toolkit': {'slug': 'gmail'}},
    {'id': 'ca_viejo', 'alias': 'google', 'status': 'EXPIRED', 'user_id': 'consumer-1', 'toolkit': {'slug': 'gmail'}},
    {'id': 'ca_todo', 'alias': 'personal', 'status': 'ACTIVE', 'user_id': 'consumer-1', 'toolkit': {'slug': 'todoist'}},
    {'id': 'ca_drive', 'alias': None, 'status': 'ACTIVE', 'user_id': 'consumer-1', 'toolkit': {'slug': 'one_drive'}},
]


class Respuesta:
    def __init__(self, estado: int, cuerpo):
        self.status = estado
        self._cuerpo = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()

    def read(self):
        return self._cuerpo


class Servidor:
    """Hace de backend.composio.dev: registra cada petición y cuenta las conexiones abiertas.

    Fallos de red que se pueden programar:
    - `sin_conexion`: connect() rechazado (la petición no sale).
    - `cortes`: la respuesta no llega tras enviar (RemoteDisconnected).
    - `timeouts`: la respuesta no llega a tiempo tras enviar.
    - `caducar()`: el servidor cierra las conexiones abiertas; la siguiente
      petición por una de ellas falla sin llegar.
    """

    def __init__(self, ejecutar=None, cuentas=None):
        self.peticiones: list[tuple[str, str, dict | None, dict]] = []
        self.conexiones = 0
        self.ejecutar = ejecutar or (lambda slug, cuerpo: (200, {'successful': True, 'data': {'slug': slug}, 'error': None}))
        self.cuentas = cuentas if cuentas is not None else CUENTAS
        self.sin_conexion = 0
        self.conexion_lenta = 0
        self.cortes = 0
        self.timeouts = 0
        self.vivas: list = []
        self._cerrojo = threading.Lock()

    def caducar(self):
        for c in self.vivas:
            c.caducada = True

    def _gastar(self, nombre):
        with self._cerrojo:
            if getattr(self, nombre):
                setattr(self, nombre, getattr(self, nombre) - 1)
                return True
        return False

    def conectar(self, host, timeout):
        servidor = self

        class Conexion:
            def __init__(self):
                self._pendiente = None
                self.caducada = False
                self.timeout = timeout

            def connect(self):
                if servidor._gastar('conexion_lenta'):
                    raise TimeoutError('timed out')
                if servidor._gastar('sin_conexion'):
                    raise ConnectionRefusedError('rechazada')
                with servidor._cerrojo:
                    servidor.conexiones += 1
                    servidor.vivas.append(self)

            def request(self, metodo, ruta, body=None, headers=None):
                if self.caducada:
                    raise http.client.RemoteDisconnected('cerrada por el servidor')
                cuerpo = json.loads(body) if body else None
                servidor.peticiones.append((metodo, ruta, cuerpo, headers or {}))
                self._pendiente = servidor.responder(metodo, ruta, cuerpo, headers or {})

            def getresponse(self):
                if servidor._gastar('timeouts'):
                    raise TimeoutError('timed out')
                if servidor._gastar('cortes'):
                    raise http.client.RemoteDisconnected('cortada')
                return self._pendiente

            def close(self):
                pass

        return Conexion()

    def responder(self, metodo, ruta, cuerpo, cabeceras):
        if ruta == '/api/v3/org/consumer/project/resolve':
            return Respuesta(200, {'project_nano_id': 'pr_nano', 'project_id': 'interno', 'consumer_user_id': 'consumer-1'})
        if ruta.startswith('/api/v3.1/connected_accounts'):
            return Respuesta(200, {'items': self.cuentas, 'next_cursor': None})
        if ruta.startswith('/api/v3.1/tools/execute/'):
            estado, datos = self.ejecutar(ruta.rsplit('/', 1)[1], cuerpo)
            return Respuesta(estado, datos)
        return Respuesta(404, {'error': {'message': 'ruta desconocida'}})

    def ejecuciones(self):
        return [(r.rsplit('/', 1)[1], c, h) for m, r, c, h in self.peticiones if '/tools/execute/' in r]


def cliente(servidor, **kw):
    return ClienteHTTP({'api_key': 'clave', 'org_id': 'org_1', 'base_url': 'https://backend.composio.dev'},
                       conectar=servidor.conectar, **kw)


def sin_cli(argv, **_kw):
    raise AssertionError(f'no debía usar la CLI: {argv}')


def test_ejecuta_por_http_con_la_cuenta_del_alias_y_las_cabeceras():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    assert composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', {'maxResults': 1}, 'upc') == {'slug': 'GOOGLECALENDAR_EVENTS_LIST'}
    slug, cuerpo, cabeceras = servidor.ejecuciones()[0]
    assert cuerpo == {'arguments': {'maxResults': 1}, 'user_id': 'consumer-1', 'connected_account_id': 'ca_u_cal'}
    assert cabeceras['x-user-api-key'] == 'clave' and cabeceras['x-org-id'] == 'org_1'
    assert cabeceras['x-project-id'] == 'pr_nano'


def test_el_alias_ignora_las_cuentas_caducadas():
    servidor = Servidor()
    Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    assert servidor.ejecuciones()[0][1]['connected_account_id'] == 'ca_g_mail'


def test_sin_cuenta_usa_la_unica_activa_del_toolkit():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    composio.ejecutar('TODOIST_GET_ALL_TASKS', {})
    composio.ejecutar('ONE_DRIVE_LIST_ITEMS', {})
    assert [c.get('connected_account_id') for _, c, _ in servidor.ejecuciones()] == ['ca_todo', 'ca_drive']


def test_sin_cuenta_y_con_varias_activas_deja_elegir_a_composio():
    servidor = Servidor()
    Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GOOGLECALENDAR_EVENTS_LIST', {})
    cuerpo = servidor.ejecuciones()[0][1]
    assert 'connected_account_id' not in cuerpo and cuerpo['user_id'] == 'consumer-1'


def test_un_alias_que_no_existe_dice_cuales_hay():
    servidor = Servidor()
    with pytest.raises(ComposioError, match='google.*upc|upc.*google'):
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, 'hotmail')


def test_un_alias_nuevo_relee_las_cuentas_una_vez():
    servidor = Servidor(cuentas=list(CUENTAS))
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    servidor.cuentas.append({'id': 'ca_u_mail', 'alias': 'upc', 'status': 'ACTIVE', 'user_id': 'consumer-1',
                             'toolkit': {'slug': 'gmail'}})
    composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'upc')
    lecturas = [r for _, r, _, _ in servidor.peticiones if 'connected_accounts' in r]
    assert len(lecturas) == 2
    assert servidor.ejecuciones()[1][1]['connected_account_id'] == 'ca_u_mail'


def test_reutiliza_la_conexion_y_resuelve_proyecto_y_cuentas_una_vez():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    for _ in range(5):
        composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    assert servidor.conexiones == 1
    rutas = [r for _, r, _, _ in servidor.peticiones]
    assert rutas.count('/api/v3/org/consumer/project/resolve') == 1
    assert sum('connected_accounts' in r for r in rutas) == 1


def test_una_lectura_por_conexiones_caducadas_abre_una_nueva_sin_ir_a_la_cli():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    for _ in range(3):  # tres a la vez dejan varias conexiones en el pool
        en_paralelo({str(i): (lambda: composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')) for i in range(3)})
    antes = servidor.conexiones
    servidor.caducar()  # tras un rato parado, el servidor las cerró todas
    assert composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google') == {'slug': 'GMAIL_FETCH_EMAILS'}
    assert servidor.conexiones == antes + 1


def test_sin_poder_conectar_vuelve_a_la_cli():
    servidor = Servidor()
    servidor.sin_conexion = 99
    usadas = []

    def cli(argv, **_kw):
        usadas.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps({'successful': True, 'data': {'por': 'cli'}}), '')

    assert Composio(ejecutar=cli, http=cliente(servidor)).ejecutar('GMAIL_FETCH_EMAILS', {}, 'upc') == {'por': 'cli'}
    assert usadas[0][:3] == ['composio', 'execute', 'GMAIL_FETCH_EMAILS'] and usadas[0][-2:] == ['--account', 'upc']


def cli_que_registra(usadas):
    def cli(argv, **_kw):
        usadas.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps({'successful': True, 'data': {'por': 'cli'}}), '')
    return cli


def test_una_escritura_cortada_tras_enviarla_no_se_repite_ni_va_a_la_cli():
    servidor = Servidor()
    usadas = []
    composio = Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor))
    composio.ejecutar('TODOIST_GET_ALL_TASKS', {})  # proyecto y cuentas ya resueltos
    servidor.cortes = 1
    with pytest.raises(ComposioError, match='no sé si se hizo'):
        composio.ejecutar('TODOIST_CREATE_TASK', {'content': 'pan'})
    assert [s for s, _, _ in servidor.ejecuciones()].count('TODOIST_CREATE_TASK') == 1
    assert usadas == []


def test_una_escritura_va_siempre_por_una_conexion_nueva():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    composio.ejecutar('TODOIST_GET_ALL_TASKS', {})
    antes = servidor.conexiones
    servidor.caducar()  # aunque el pool tenga una caducada, la escritura no la toca
    composio.ejecutar('GOOGLECALENDAR_CREATE_EVENT', {}, 'google')
    assert servidor.conexiones == antes + 1
    assert [s for s, _, _ in servidor.ejecuciones()].count('GOOGLECALENDAR_CREATE_EVENT') == 1


def test_una_escritura_sin_poder_conectar_va_a_la_cli_porque_no_salio():
    servidor = Servidor()
    usadas = []
    composio = Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor))
    composio.ejecutar('TODOIST_GET_ALL_TASKS', {})
    servidor.sin_conexion = 1
    assert composio.ejecutar('TODOIST_CREATE_TASK', {'content': 'pan'}) == {'por': 'cli'}
    assert len(usadas) == 1


def test_un_timeout_no_se_repite_ni_va_a_la_cli():
    servidor = Servidor()
    usadas = []
    composio = Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor))
    composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    servidor.timeouts = 1
    with pytest.raises(ComposioError, match='no respondió'):
        composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    assert [s for s, _, _ in servidor.ejecuciones()].count('GMAIL_FETCH_EMAILS') == 2 and usadas == []


def test_el_timeout_de_la_llamada_llega_a_la_conexion():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google', timeout_s=7)  # también proyecto y cuentas
    assert servidor.vivas and all(c.timeout == 7 for c in servidor.vivas)


def test_un_timeout_al_conectar_o_al_resolver_el_proyecto_no_va_a_la_cli():
    usadas = []
    servidor = Servidor()
    servidor.conexion_lenta = 1
    composio = Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor))
    with pytest.raises(ComposioError, match='no respondió en 7 s'):
        composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google', timeout_s=7)
    servidor2 = Servidor()
    servidor2.timeouts = 1  # la primera respuesta (resolver el proyecto) no llega
    with pytest.raises(ComposioError, match='no respondió'):
        Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor2)).ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    assert usadas == []


def test_sin_plazo_para_la_cli_no_la_lanza(monkeypatch):
    import lasecre.composio as modulo
    servidor = Servidor()
    servidor.sin_conexion = 99
    usadas = []
    composio = Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor))
    instantes = iter([0.0, 58.0])  # el intento HTTP se comió 58 de los 60 s
    monkeypatch.setattr(modulo.time, 'monotonic', lambda: next(instantes, 58.0))
    with pytest.raises(ComposioError, match='no queda plazo'):
        composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google', timeout_s=60)
    assert usadas == []


def test_una_clave_rechazada_relee_la_configuracion_y_reintenta(tmp_path):
    ruta = tmp_path / 'user_data.json'
    ruta.write_text(json.dumps({'api_key': 'vieja', 'org_id': 'org_1'}))
    servidor = Servidor()
    servidor.ejecutar = lambda slug, c: (200, {'successful': True, 'data': {'ok': 1}})
    original = servidor.responder

    def responder(metodo, ruta_, cuerpo, cabeceras):
        if cabeceras.get('x-user-api-key') == 'vieja' and '/tools/execute/' in ruta_:
            return Respuesta(401, {'error': {'message': 'Invalid API key'}})
        return original(metodo, ruta_, cuerpo, cabeceras)

    servidor.responder = responder
    http_ = ClienteHTTP.desde_config(ruta, conectar=servidor.conectar)
    composio = Composio(ejecutar=sin_cli, http=http_)
    ruta.write_text(json.dumps({'api_key': 'nueva', 'org_id': 'org_1'}))  # `composio login` de nuevo
    assert composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google') == {'ok': 1}


def test_una_clave_rechazada_sin_otra_nueva_va_a_la_cli(tmp_path):
    ruta = tmp_path / 'user_data.json'
    ruta.write_text(json.dumps({'api_key': 'vieja', 'org_id': 'org_1'}))
    servidor = Servidor(ejecutar=lambda slug, c: (401, {'error': {'message': 'Invalid API key'}}))
    usadas = []
    composio = Composio(ejecutar=cli_que_registra(usadas), http=ClienteHTTP.desde_config(ruta, conectar=servidor.conectar))
    assert composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google') == {'por': 'cli'}


def test_sin_poder_resolver_el_proyecto_los_demas_van_directos_a_la_cli():
    servidor = Servidor()
    servidor.sin_conexion = 99
    usadas = []
    composio = Composio(ejecutar=cli_que_registra(usadas), http=cliente(servidor))
    for _ in range(3):
        composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    assert len(usadas) == 3
    assert servidor.sin_conexion == 99 - 1  # solo el primero intentó conectar


def test_la_cuenta_se_elige_como_en_la_cli_sin_mayusculas_o_por_id():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, ' UPC ')
    composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, 'ca_g_cal')
    assert [c['connected_account_id'] for _, c, _ in servidor.ejecuciones()] == ['ca_u_cal', 'ca_g_cal']


def test_es_lectura_distingue_por_el_verbo():
    from lasecre.composio import es_lectura
    assert all(es_lectura(s) for s in ('GMAIL_FETCH_EMAILS', 'GOOGLECALENDAR_EVENTS_LIST', 'TODOIST_GET_ALL_TASKS',
                                       'GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID', 'GOOGLECALENDAR_LIST_CALENDARS'))
    assert not any(es_lectura(s) for s in ('TODOIST_CREATE_TASK', 'GOOGLECALENDAR_DELETE_EVENT', 'GMAIL_SEND_EMAIL',
                                           'TODOIST_CLOSE_TASK', 'GOOGLECALENDAR_PATCH_EVENT', 'GMAIL_CREATE_EMAIL_DRAFT'))


def test_un_fallo_de_la_herramienta_es_un_error_con_su_motivo_sin_cli():
    servidor = Servidor(ejecutar=lambda slug, c: (200, {'successful': False, 'data': {}, 'error': 'Calendar not found'}))
    with pytest.raises(ComposioError, match='Calendar not found'):
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, 'google')


def test_un_error_http_lleva_el_mensaje_del_api():
    servidor = Servidor(ejecutar=lambda slug, c: (404, {'error': {'message': f'Tool {slug} not found', 'code': 2401}}))
    with pytest.raises(ComposioError, match='not found'):
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GMAIL_NO_EXISTE', {}, 'google')


def test_una_respuesta_sin_datos_no_equivale_a_nada():
    servidor = Servidor(ejecutar=lambda slug, c: (200, {'successful': True, 'data': None}))
    with pytest.raises(ComposioError, match='sin datos'):
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')


def test_la_clave_nunca_sale_en_los_errores():
    servidor = Servidor(ejecutar=lambda slug, c: (500, b'clave invalida'))
    with pytest.raises(ComposioError) as exc:
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('GMAIL_FETCH_EMAILS', {}, 'google')
    assert 'clave' not in str(exc.value).replace('clave invalida', '')


def test_desde_config_sin_fichero_no_hay_http(tmp_path):
    assert ClienteHTTP.desde_config(tmp_path / 'no-existe.json') is None


def test_desde_config_lee_clave_y_organizacion(tmp_path):
    ruta = tmp_path / 'user_data.json'
    ruta.write_text(json.dumps({'api_key': 'k', 'org_id': 'o', 'base_url': 'https://backend.composio.dev'}))
    assert isinstance(ClienteHTTP.desde_config(ruta), ClienteHTTP)


def test_composio_por_defecto_respeta_el_interruptor_de_la_cli(monkeypatch, tmp_path):
    ruta = tmp_path / 'user_data.json'
    ruta.write_text(json.dumps({'api_key': 'k', 'org_id': 'o'}))
    monkeypatch.setenv('SECRETARIA_COMPOSIO_CONFIG', str(ruta))
    assert Composio().http is not None
    monkeypatch.setenv('SECRETARIA_COMPOSIO', 'cli')
    assert Composio().http is None


def test_las_llamadas_en_paralelo_reutilizan_el_pool_entre_tandas():
    servidor = Servidor()
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    for _ in range(4):  # cada tanda crea hilos nuevos: el pool no debe perder las conexiones
        en_paralelo({'g': lambda: composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google'),
                     'u': lambda: composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, 'upc')})
    assert servidor.conexiones <= 3  # 1 para proyecto y cuentas, como mucho 2 a la vez después


def test_las_llamadas_en_paralelo_van_a_la_vez():
    barrera = threading.Barrier(3, timeout=5)

    def ejecutar(slug, cuerpo):
        barrera.wait()  # si fueran en serie, la barrera no se abriría nunca
        return 200, {'successful': True, 'data': {'cuenta': cuerpo.get('connected_account_id')}}

    servidor = Servidor(ejecutar=ejecutar)
    composio = Composio(ejecutar=sin_cli, http=cliente(servidor))
    resultado = en_paralelo({
        'g': lambda: composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, 'google'),
        'u': lambda: composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', {}, 'upc'),
        'm': lambda: composio.ejecutar('GMAIL_FETCH_EMAILS', {}, 'google'),
    })
    assert {k: v for k, (ok, v) in resultado.items() if ok} == {
        'g': {'cuenta': 'ca_g_cal'}, 'u': {'cuenta': 'ca_u_cal'}, 'm': {'cuenta': 'ca_g_mail'}}


def test_en_paralelo_devuelve_los_errores_sin_cortar_los_demas():
    def falla():
        raise ComposioError('upc caída')

    resultado = en_paralelo({'a': lambda: 1, 'b': falla})
    assert resultado['a'] == (True, 1)
    assert resultado['b'][0] is False and str(resultado['b'][1]) == 'upc caída'


# --- instancia nueva: solo la clave del proyecto (`COMPOSIO_API_KEY`) -----------

def cliente_proyecto(servidor, **kw):
    return ClienteHTTP({'api_key': 'clave-proyecto', 'modo': 'proyecto'}, conectar=servidor.conectar, **kw)


def test_con_clave_de_proyecto_usa_x_api_key_sin_resolver_proyecto():
    servidor = Servidor(cuentas=[{'id': 'ca_mail', 'alias': None, 'status': 'ACTIVE', 'user_id': 'default',
                                  'toolkit': {'slug': 'gmail'}}])
    composio = Composio(ejecutar=sin_cli, http=cliente_proyecto(servidor))
    composio.ejecutar('GMAIL_FETCH_EMAILS', {'max_results': 1})
    rutas = [r for _, r, _, _ in servidor.peticiones]
    assert '/api/v3/org/consumer/project/resolve' not in rutas
    _, cuerpo, cabeceras = servidor.ejecuciones()[0]
    assert cabeceras['x-api-key'] == 'clave-proyecto'
    assert 'x-user-api-key' not in cabeceras and 'x-project-id' not in cabeceras
    assert cuerpo['user_id'] == 'default' and cuerpo['connected_account_id'] == 'ca_mail'


def test_con_clave_de_proyecto_y_sin_cuentas_el_usuario_es_default():
    servidor = Servidor(cuentas=[])
    Composio(ejecutar=sin_cli, http=cliente_proyecto(servidor)).ejecutar('GMAIL_FETCH_EMAILS', {})
    assert servidor.ejecuciones()[0][1]['user_id'] == 'default'


def test_desde_entorno_lee_la_clave_y_la_url_de_pruebas(monkeypatch):
    monkeypatch.delenv('COMPOSIO_API_KEY', raising=False)
    assert ClienteHTTP.desde_entorno() is None
    monkeypatch.setenv('COMPOSIO_API_KEY', 'k')
    monkeypatch.setenv('SECRE_COMPOSIO_URL', 'http://127.0.0.1:9')
    c = ClienteHTTP.desde_entorno()
    assert isinstance(c, ClienteHTTP) and c._host == '127.0.0.1' and c._puerto == 9 and c._esquema == 'http'


def test_composio_sin_cli_pero_con_clave_de_proyecto_va_por_http(monkeypatch, tmp_path):
    monkeypatch.setenv('SECRETARIA_COMPOSIO_CONFIG', str(tmp_path / 'no-existe.json'))
    monkeypatch.setenv('COMPOSIO_API_KEY', 'k')
    assert Composio().http is not None
    monkeypatch.delenv('COMPOSIO_API_KEY')
    assert Composio().http is None


@pytest.mark.parametrize("estado", [429, 502, 503, 504])
def test_un_fallo_pasajero_dice_que_se_reintente_una_vez(estado):
    # Qwen4 no reintentaba tras un 429 (SecreBench, fallos_infra; miércoles 16 de diciembre de 2026).
    servidor = Servidor(ejecutar=lambda slug, c: (estado, {'error': {'message': 'Rate limit exceeded'}}))
    with pytest.raises(ComposioError, match='pasajero: vuelve a intentarlo una vez'):
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('TODOIST_GET_ALL_TASKS', {}, 'personal')


def test_un_error_que_no_es_pasajero_no_pide_reintentar():
    servidor = Servidor(ejecutar=lambda slug, c: (400, {'error': {'message': 'Connected account is EXPIRED'}}))
    with pytest.raises(ComposioError) as error:
        Composio(ejecutar=sin_cli, http=cliente(servidor)).ejecutar('TODOIST_GET_ALL_TASKS', {}, 'personal')
    assert 'pasajero' not in str(error.value)
