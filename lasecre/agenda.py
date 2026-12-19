"""Google Calendar del dueño por Composio: buscar, crear, mover y borrar eventos.

`calendario.py` lee la agenda del dueño y de la otra persona de `calendarios.json`
(`dueno` y `otra`) para responder qué hay; esto es lo que escribe. El calendario
de la otra persona es solo lectura aquí también.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from lasecre import cuentas
from lasecre.composio import ZONA, AppError, Composio, a_madrid, sin_acentos
from lasecre.instancia import zona_local

CUENTAS = cuentas.alias()
MAX_DIAS = 90
MAX_PAGINAS = 10
_FECHA = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_FECHA_HORA = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$')
_FORMATO = 'Usa YYYY-MM-DDTHH:MM (hora de Madrid) o YYYY-MM-DD (día completo)'


class Agenda:
    def __init__(self, composio: Composio, identidades) -> None:
        self.composio = composio
        self.identidades = identidades if isinstance(identidades, dict) else {}
        self._calendarios: dict[str, dict[str, str]] = {}  # cuenta -> id -> nombre

    def buscar(self, desde: str, hasta: str, consulta: str | None = None,
               calendario: str | None = None, cuenta: str = 'google') -> dict:
        try:
            inicio, fin = date.fromisoformat(desde), date.fromisoformat(hasta)
            if not 0 < (fin - inicio).days <= MAX_DIAS:
                raise ValueError
        except (ValueError, TypeError):
            raise AppError(f'Usa desde y hasta YYYY-MM-DD, hasta exclusivo y como mucho {MAX_DIAS} días') from None
        cal_id, etiqueta = self._calendario(calendario, cuenta, escribir=False)
        datos: dict = {'calendarId': cal_id,
                       'timeMin': datetime.combine(inicio, time.min, ZONA).isoformat(),
                       'timeMax': datetime.combine(fin, time.min, ZONA).isoformat(),
                       'singleEvents': True, 'orderBy': 'startTime', 'timeZone': zona_local().key,
                       'maxResults': 250}
        if consulta and consulta.strip():
            datos['query'] = consulta.strip()
        eventos, vistos = [], set()
        for _ in range(MAX_PAGINAS):
            pagina = self.composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', datos, cuenta)
            items = pagina.get('items')
            if not isinstance(items, list):
                raise AppError('Google Calendar devolvió una lista ilegible; no equivale a una agenda libre')
            eventos += [_evento(e, etiqueta) for e in items]
            siguiente = pagina.get('nextPageToken')
            if not siguiente:
                break
            if siguiente in vistos:
                raise AppError('La paginación del calendario no avanza')
            vistos.add(siguiente)
            datos['pageToken'] = siguiente
        else:
            raise AppError('Demasiados eventos; acota la búsqueda o el intervalo')
        return {'ok': True, 'zona': zona_local().key, 'desde': desde, 'hasta_exclusivo': hasta,
                'calendario': etiqueta, 'eventos': eventos}

    def crear(self, titulo: str, inicio: str, fin: str, calendario: str | None = None,
              descripcion: str | None = None, ubicacion: str | None = None,
              cuenta: str = 'google') -> dict:
        if not (titulo or '').strip():
            raise AppError('El evento necesita título')
        comienzo, final = _momento(inicio), _momento(fin)
        _orden(comienzo, final)
        cal_id, etiqueta = self._calendario(calendario, cuenta, escribir=True)
        datos: dict = {'calendar_id': cal_id, 'summary': titulo.strip()}
        if isinstance(comienzo, datetime):
            datos |= {'start_datetime': _hora(comienzo), 'end_datetime': _hora(final),
                      'timezone': zona_local().key}
        else:
            datos |= {'start_date': comienzo.isoformat(), 'end_date': final.isoformat()}
        datos['create_meeting_room'] = False
        if descripcion:
            datos['description'] = descripcion
        if ubicacion:
            datos['location'] = ubicacion
        creado = self.composio.ejecutar('GOOGLECALENDAR_CREATE_EVENT', datos, cuenta)
        return {'ok': True, **_evento(_cuerpo(creado), etiqueta)}

    def modificar(self, evento_id: str, calendario: str | None = None, titulo: str | None = None,
                  inicio: str | None = None, fin: str | None = None, descripcion: str | None = None,
                  ubicacion: str | None = None, cuenta: str = 'google') -> dict:
        cal_id, etiqueta = self._calendario(calendario, cuenta, escribir=True)
        datos: dict = {'calendar_id': cal_id, 'event_id': _id(evento_id)}
        comienzo = _momento(inicio) if inicio else None
        final = _momento(fin) if fin else None
        if comienzo is not None and final is None:
            final = comienzo + self._duracion(cal_id, evento_id, cuenta, comienzo)
        if comienzo is not None:
            _orden(comienzo, final)
            datos['start_time'] = _valor(comienzo)
        if final is not None:
            datos['end_time'] = _valor(final)
        if isinstance(comienzo or final, datetime):
            datos['timezone'] = zona_local().key
        for clave, valor in (('summary', titulo), ('description', descripcion), ('location', ubicacion)):
            if valor is not None:
                datos[clave] = valor
        if len(datos) == 2:
            raise AppError('No hay nada que cambiar: pasa titulo, inicio, fin, descripcion o ubicacion')
        cambiado = self.composio.ejecutar('GOOGLECALENDAR_PATCH_EVENT', datos, cuenta)
        return {'ok': True, **_evento(_cuerpo(cambiado), etiqueta)}

    def describir(self, evento_id: str, calendario: str | None = None, cuenta: str = 'google') -> str:
        """Para pedir permiso de borrado: qué evento es, si se puede leer."""
        cal_id, etiqueta = self._calendario(calendario, cuenta, escribir=True)
        try:
            e = _evento(_cuerpo(self.composio.ejecutar(
                'GOOGLECALENDAR_EVENTS_GET', {'calendar_id': cal_id, 'event_id': _id(evento_id)}, cuenta)), etiqueta)
        except AppError:
            return f'evento {evento_id} del calendario {etiqueta}'
        return f"evento «{e['titulo']}» ({e['inicio']} – {e['fin']}, calendario {etiqueta})"

    def borrar(self, evento_id: str, calendario: str | None = None, cuenta: str = 'google') -> dict:
        cal_id, _etiqueta = self._calendario(calendario, cuenta, escribir=True)
        self.composio.ejecutar('GOOGLECALENDAR_DELETE_EVENT',
                               {'calendar_id': cal_id, 'event_id': _id(evento_id)}, cuenta)
        return {'ok': True, 'id': evento_id, 'borrado': True}

    # --- resolución ----------------------------------------------------------

    def _calendario(self, calendario: str | None, cuenta: str, escribir: bool) -> tuple[str, str]:
        """(id, etiqueta). dueno por defecto; otra solo lectura; nombre visible o id literal."""
        if cuenta is not None and cuenta not in CUENTAS:
            raise AppError(f'cuenta es {cuentas.validas()}')
        if cuenta is None and not calendario:
            # Instancia nueva: la única cuenta del toolkit y su calendario principal.
            return ('primary', 'primary')
        nombre = (calendario or 'dueno').strip()
        otra = self.identidades.get('otra')
        if sin_acentos(nombre) == 'dueno':
            cal_id = self.identidades.get('dueno') if cuenta == 'google' else 'primary'
            if not cal_id:
                raise AppError('Falta el calendario del dueño (dueno) en calendarios.json')
            resultado = (cal_id, 'dueno')
        elif sin_acentos(nombre) == 'otra':
            if not otra:
                raise AppError('Falta el calendario de la otra persona (otra) en calendarios.json')
            resultado = (otra, 'otra')
        elif '@' in nombre or nombre == 'primary':
            resultado = (nombre, 'otra' if nombre == otra else nombre)
        else:
            resultado = self._por_nombre(nombre, cuenta)
        if escribir and otra and resultado[0] == otra:
            raise AppError('El calendario de la otra persona es solo lectura: no se crean, mueven ni borran sus eventos')
        return resultado

    def _por_nombre(self, nombre: str, cuenta: str) -> tuple[str, str]:
        clave = sin_acentos(nombre)
        for refrescar in (False, True):
            if refrescar or cuenta not in self._calendarios:
                datos = self.composio.ejecutar('GOOGLECALENDAR_LIST_CALENDARS', {}, cuenta)
                lista = datos.get('calendars', datos.get('items'))
                if not isinstance(lista, list):
                    raise AppError('Google Calendar devolvió una lista de calendarios ilegible')
                self._calendarios[cuenta] = {
                    c['id']: c.get('summaryOverride') or c.get('summary') or c['id']
                    for c in lista if isinstance(c, dict) and c.get('id')}
            for cal_id, visible in self._calendarios[cuenta].items():
                if sin_acentos(visible) == clave:
                    return cal_id, visible
        raise AppError(f'No hay ningún calendario «{nombre}» en la cuenta {cuenta}. Calendarios: '
                       + ', '.join(self._calendarios[cuenta].values()))

    def _duracion(self, cal_id: str, evento_id: str, cuenta: str, comienzo) -> timedelta:
        """Mover sin fin conserva la duración que tenía el evento."""
        e = _cuerpo(self.composio.ejecutar('GOOGLECALENDAR_EVENTS_GET',
                                           {'calendar_id': cal_id, 'event_id': _id(evento_id)}, cuenta))
        try:
            dia = 'date' in e['start']
            antes = e['start']['date' if dia else 'dateTime']
            despues = e['end']['date' if dia else 'dateTime']
        except (KeyError, TypeError):
            raise AppError('No se pudo leer el evento para conservar su duración; pasa también fin') from None
        if dia != (not isinstance(comienzo, datetime)):
            raise AppError('El evento cambia entre día completo y con hora: pasa también fin')
        if dia:
            return date.fromisoformat(despues) - date.fromisoformat(antes)
        return (datetime.fromisoformat(despues.replace('Z', '+00:00'))
                - datetime.fromisoformat(antes.replace('Z', '+00:00')))


def _momento(texto: str) -> date | datetime:
    texto = (texto or '').strip()
    try:
        if _FECHA_HORA.match(texto):
            return datetime.fromisoformat(texto)
        if _FECHA.match(texto):
            return date.fromisoformat(texto)
    except ValueError:
        raise AppError(f'Fecha imposible: {texto}. {_FORMATO}') from None
    raise AppError(f'Fecha no válida: {texto!r}. {_FORMATO}')


def _orden(comienzo, final) -> None:
    if isinstance(comienzo, datetime) != isinstance(final, datetime):
        raise AppError('inicio y fin tienen que ser los dos con hora o los dos de día completo')
    if not final > comienzo:
        raise AppError('fin tiene que ser posterior a inicio (en día completo, fin es exclusivo)')


def _hora(momento: datetime) -> str:
    return momento.strftime('%Y-%m-%dT%H:%M:%S')


def _valor(momento) -> str:
    return _hora(momento) if isinstance(momento, datetime) else momento.isoformat()


def _cuerpo(datos: dict) -> dict:
    """CREATE_EVENT envuelve el evento en response_data; GET y PATCH no."""
    interno = datos.get('response_data')
    return interno if isinstance(interno, dict) and 'id' in interno else datos


def _evento(e: dict, etiqueta: str) -> dict:
    if not isinstance(e, dict) or not isinstance(e.get('start'), dict) or not isinstance(e.get('end'), dict):
        raise AppError('Google Calendar devolvió un evento incompleto')
    dia = 'date' in e['start']
    return {'id': e.get('id'), 'titulo': e.get('summary', ''),
            'inicio': a_madrid(e['start'].get('date' if dia else 'dateTime')),
            'fin': a_madrid(e['end'].get('date' if dia else 'dateTime')),
            'calendario': etiqueta, 'dia_completo': dia}


def _id(valor: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise AppError('Falta el id del evento')
    return valor.strip()
