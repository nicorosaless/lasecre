"""Lectura de calendarios personales por Composio (HTTP; la CLI si no hay otro camino).

Con «ambos», las dos personas se leen a la vez. Si una falla, falla todo: una
agenda a medias parecería tiempo libre (los huecos comunes salen de aquí).
"""
from datetime import date, datetime, time
import time as reloj
import json
import subprocess
from zoneinfo import ZoneInfo

from lasecre.composio import en_paralelo
from lasecre.instancia import zona_local


class CalendarioError(Exception):
    pass


class Calendarios:
    def __init__(self, identidades, ejecutar=subprocess.run, composio=None):
        self.identidades = identidades
        self.ejecutar = ejecutar
        self.composio = composio

    def consultar(self, persona, desde, hasta):
        if persona not in ('dueno', 'otra', 'ambos'):
            raise CalendarioError('Persona de calendario no válida')
        try:
            inicio, fin = date.fromisoformat(desde), date.fromisoformat(hasta)
            if not 0 < (fin - inicio).days <= 90:
                raise ValueError
        except (ValueError, TypeError):
            raise CalendarioError('Usa fechas YYYY-MM-DD y un intervalo de 1 a 90 días; hasta es exclusivo') from None
        personas = ('dueno', 'otra') if persona == 'ambos' else (persona,)
        if not isinstance(self.identidades, dict) or any(not isinstance(self.identidades.get(p), str) or not self.identidades[p].strip() for p in personas):
            raise CalendarioError('Falta configurar el identificador del calendario solicitado')
        zona = zona_local()
        limites = {k: datetime.combine(v, time.min, zona).isoformat()
                   for k, v in [('timeMin', inicio), ('timeMax', fin)]}
        limite = reloj.monotonic() + 60
        resultados = en_paralelo({quien: (lambda quien=quien: self._leer_persona(quien, limites, limite))
                                  for quien in personas})
        eventos, conteos = [], {}
        for quien in personas:
            bien, leidos = resultados[quien]
            if not bien:
                if isinstance(leidos, CalendarioError):
                    raise leidos
                raise CalendarioError('No se pudo leer el calendario; no equivale a una agenda libre') from None
            conteos[quien] = len(leidos)
            eventos.extend(leidos)
        eventos.sort(key=lambda e: (e['inicio'][:10], e['inicio'], e['persona']))
        return {'ok': True, 'zona': zona_local().key, 'desde': desde,
                'hasta_exclusivo': hasta, 'conteos': conteos, 'eventos': eventos,
                'fuente': 'Google Calendar, GOOGLECALENDAR_EVENTS_LIST',
                'completo': True}

    def _leer_persona(self, quien, limites, limite):
        leidos, vistos = [], set()
        params = {'calendarId': self.identidades[quien], **limites,
                  'timeZone': zona_local().key, 'singleEvents': True,
                  'orderBy': 'startTime', 'maxResults': 2500,
                  'fields': 'items(id,summary,start,end,transparency),nextPageToken'}
        for _ in range(20):
            restante = limite - reloj.monotonic()
            if restante <= 0:
                raise CalendarioError("La consulta superó un minuto; usa un intervalo menor")
            datos = self._leer(params, min(30, restante))
            if not any(k in datos for k in ("items", "events")) and datos.get("kind") != "calendar#events":
                raise CalendarioError("Respuesta de calendario incompleta")
            items = datos.get('items', datos.get('events', []))
            if not isinstance(items, list):
                raise CalendarioError('Respuesta de calendario no válida')
            for e in items:
                if not isinstance(e, dict) or not isinstance(e.get('start'), dict) or not isinstance(e.get('end'), dict):
                    raise CalendarioError('Evento de calendario no válido')
                dia = 'date' in e['start']
                comienzo = e['start'].get('date' if dia else 'dateTime')
                final = e['end'].get('date' if dia else 'dateTime')
                if not comienzo or not final:
                    raise CalendarioError('Un evento no tiene inicio y fin completos')
                leidos.append({'persona': quien, 'id': e.get('id'),
                               'titulo': e.get('summary', ''), 'inicio': comienzo,
                               'fin': final, 'dia_completo': dia,
                               'ocupa_tiempo': e.get('transparency') != 'transparent'})
            siguiente = datos.get('nextPageToken') or datos.get('next_page_token')
            if not siguiente:
                break
            if siguiente in vistos:
                raise CalendarioError('La paginación del calendario no avanza')
            vistos.add(siguiente)
            params['pageToken'] = siguiente
        else:
            raise CalendarioError('Demasiadas páginas; consulta un intervalo menor')
        return leidos

    def _leer(self, params, timeout):
        if self.composio is not None:
            try:
                # Siempre la cuenta personal (ver abajo).
                return self.composio.ejecutar('GOOGLECALENDAR_EVENTS_LIST', params, 'google', timeout_s=timeout)
            except Exception as exc:  # noqa: BLE001 - cualquier fallo es «no se pudo leer»
                motivo = ' '.join(str(exc).split())[:200]
                raise CalendarioError('No se pudo leer el calendario con Composio; no equivale a una agenda libre'
                                      + (f' ({motivo})' if motivo else '')) from None
        try:
            # Siempre la cuenta personal: con dos cuentas de Calendar, Composio
            # sin --account a veces usaba otra cuenta («Calendar not found»).
            p = self.ejecutar(['composio', 'execute', 'GOOGLECALENDAR_EVENTS_LIST',
                              '--account', 'google', '-d', json.dumps(params)], capture_output=True, text=True, timeout=timeout)
            if p.returncode:
                raise ValueError
            r = json.loads(p.stdout)
            if r.get('successful') is not True or not isinstance(r.get('data'), dict):
                raise ValueError
            return r['data']
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            raise CalendarioError('No se pudo leer el calendario con Composio; no equivale a una agenda libre') from None
