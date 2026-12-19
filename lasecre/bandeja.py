"""Gmail de la persona en solo lectura por Composio: buscar y leer, sin cuerpos enormes.

Puede haber varias cuentas conectadas, cada una con su alias (`lasecre.cuentas`). Con
payload un correo pesa decenas de miles de tokens, así que la búsqueda nunca lo
pide y la lectura devuelve solo texto plano recortado.

Para contestar en una sola ronda del modelo, la búsqueda consulta las cuentas a
la vez, da el `thread_id` de cada correo y trae ya el texto de los primeros
(`incluir_cuerpo`, hasta 5; 3 por defecto si hay consulta): el primero hasta
4000 caracteres y los demás 1500, sin esperar a `correo_leer`. El texto llega
en la misma llamada (`verbose`, medido el 9 de diciembre de 2026: mediana
0,68 s, igual que sin él); solo los que vienen sin texto se leen aparte.
Si una cuenta falla y la otra no, lo dice (`completo: false`, `errores`).
Cada resultado trae ya remitente, asunto, fecha y un extracto de ~2 líneas
(el `preview`/`snippet` de Gmail), que a menudo basta para no leer.

`correo_leer` acepta hasta 5 ids a la vez (`leer_varios`, en paralelo): leer
dos correos seguidos costaba dos rondas del modelo.
"""
from __future__ import annotations

import base64
import html
import re

from lasecre import cuentas
from lasecre.composio import AppError, Composio, en_paralelo

CUENTAS = cuentas.alias()
MAX_CORREOS = 25
MAX_EXTRACTO = 200
MAX_TEXTO = 4000
MAX_CUERPOS = 5
MAX_LEER = 5
MAX_CUERPO = 1500
CUERPOS_POR_DEFECTO = 3
_ETIQUETA = re.compile(r'<[^>]+>')
_BLOQUE = re.compile(r'<(script|style)\b.*?</\1>', re.S | re.I)


class Bandeja:
    def __init__(self, composio: Composio) -> None:
        self.composio = composio

    def buscar(self, consulta: str | None = None, maximo: int = 10, cuenta: str | None = 'google',
               incluir_cuerpo: int | None = None) -> dict:
        cuentas = CUENTAS if cuenta == 'ambas' else (_cuenta(cuenta, ambas=True),)
        maximo = max(1, min(int(maximo or 10), MAX_CORREOS))
        if incluir_cuerpo is None:
            incluir_cuerpo = CUERPOS_POR_DEFECTO if consulta and consulta.strip() else 0
        cuerpos = max(0, min(int(incluir_cuerpo or 0), MAX_CUERPOS))
        datos: dict = {'max_results': maximo, 'user_id': 'me', 'include_payload': False,
                       'verbose': bool(cuerpos)}
        if consulta and consulta.strip():
            datos = {'query': consulta.strip(), **datos}
        resultados = en_paralelo({q: (lambda q=q: self.composio.ejecutar('GMAIL_FETCH_EMAILS', datos, q))
                                  for q in cuentas})
        correos, errores = [], {}
        for quien in cuentas:
            bien, respuesta = resultados[quien]
            mensajes = respuesta.get('messages') if bien else None
            if not bien:
                errores[quien] = str(respuesta)
            elif not isinstance(mensajes, list):
                errores[quien] = f'Gmail ({quien}) devolvió una lista ilegible; no equivale a no tener correo'
            else:
                correos += [{**_resumen(m, quien), '_texto': _texto(m)}
                            for m in mensajes if isinstance(m, dict)]
        if len(errores) == len(cuentas):
            raise AppError('; '.join(errores.values()))
        # Con ambas, hasta maximo por cuenta: cortar la mezcla por fecha
        # escondería la cuenta con menos correo.
        correos.sort(key=lambda m: m['fecha'] or '', reverse=True)
        self._con_cuerpo(correos[:cuerpos])
        for m in correos:
            m.pop('_texto', None)
        salida = {'ok': True, 'cuentas': list(cuentas), 'correos': correos, 'completo': not errores}
        if errores:
            salida['errores'] = errores
        return salida

    def _con_cuerpo(self, correos: list[dict]) -> None:
        """Añade a cada correo su texto recortado. El que no lo trajo la
        búsqueda se lee aparte, todos a la vez."""
        leidos = en_paralelo({str(i): (lambda m=m: self._mensaje(m['id'], m['cuenta']))
                              for i, m in enumerate(correos) if not m['_texto'] and m.get('id')})
        for i, m in enumerate(correos):
            texto = m['_texto']
            if not texto:
                bien, valor = leidos.get(str(i), (False, AppError('correo sin id')))
                if not bien:
                    m['texto_error'] = str(valor)[:300]
                    continue
                texto = _texto(valor)
            tope = MAX_TEXTO if i == 0 else MAX_CUERPO
            m['texto'], m['recortado'] = texto[:tope], len(texto) > tope

    def _mensaje(self, mensaje_id: str, cuenta: str) -> dict:
        return self.composio.ejecutar('GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID',
                                      {'message_id': mensaje_id, 'format': 'full', 'user_id': 'me'}, cuenta)

    def leer(self, mensaje_id: str, cuenta: str | None = 'google') -> dict:
        if not isinstance(mensaje_id, str) or not mensaje_id.strip():
            raise AppError('Falta el id del mensaje')
        quien = _cuenta(cuenta)
        return {'ok': True, **_leido(self._mensaje(mensaje_id.strip(), quien), mensaje_id.strip(), quien)}

    def leer_varios(self, mensaje_ids: list, cuenta: str | None = 'google') -> dict:
        """Hasta `MAX_LEER` correos de una cuenta a la vez, cada uno recortado
        como en `leer`. Si alguno falla, los demás llegan (`completo: false`)."""
        ids = list(dict.fromkeys(i.strip() for i in mensaje_ids or () if isinstance(i, str) and i.strip()))
        if not ids:
            raise AppError('Falta el id del mensaje')
        if len(ids) > MAX_LEER:
            raise AppError(f'correo_leer lee hasta {MAX_LEER} correos por llamada; pide el resto en otra')
        quien = _cuenta(cuenta)
        resultados = en_paralelo({i: (lambda i=i: self._mensaje(i, quien)) for i in ids})
        correos, errores = [], {}
        for i in ids:
            bien, valor = resultados[i]
            if bien:
                correos.append(_leido(valor, i, quien))
            else:
                errores[i] = str(valor)[:300]
        if not correos:
            raise AppError('; '.join(errores.values()))
        salida = {'ok': True, 'cuenta': quien, 'correos': correos, 'completo': not errores}
        if errores:
            salida['errores'] = errores
        return salida


def _leido(m: dict, mensaje_id: str, quien: str | None) -> dict:
    texto = _texto(m)
    adjuntos = [a.get('filename') for a in m.get('attachmentList') or []
                if isinstance(a, dict) and a.get('filename')]
    return {'id': m.get('messageId', mensaje_id), 'thread_id': m.get('threadId'),
            'cuenta': quien, 'de': m.get('sender'), 'para': m.get('to'), 'asunto': m.get('subject'),
            'fecha': m.get('messageTimestamp'), 'texto': texto[:MAX_TEXTO],
            'recortado': len(texto) > MAX_TEXTO, 'adjuntos': adjuntos}


def _cuenta(cuenta: str | None, ambas: bool = False) -> str | None:
    """None (instancia nueva): la única cuenta de Gmail del toolkit."""
    if cuenta is None or cuenta in CUENTAS:
        return cuenta
    raise AppError(f'cuenta es {cuentas.validas("ambas" if ambas else "")}')


def _resumen(m: dict, cuenta: str) -> dict:
    vista = m.get('preview') if isinstance(m.get('preview'), dict) else {}
    extracto = ' '.join(html.unescape(vista.get('body') or m.get('snippet')
                                      or m.get('messageText') or '').split())
    return {'id': m.get('messageId'), 'thread_id': m.get('threadId'), 'cuenta': cuenta,
            'de': m.get('sender'), 'asunto': m.get('subject') or vista.get('subject'),
            'fecha': m.get('messageTimestamp'), 'extracto': extracto[:MAX_EXTRACTO],
            'tiene_adjuntos': bool(m.get('attachmentList'))}


def _texto(m: dict) -> str:
    return (m.get('messageText') or '').strip() or _texto_de(m.get('payload'))


def _texto_de(parte) -> str:
    """Primera parte text/plain; si no hay, el HTML sin etiquetas."""
    planos, htmls = [], []

    def recorrer(p, nivel=0):
        if not isinstance(p, dict) or nivel > 8:
            return
        datos = (p.get('body') or {}).get('data')
        if datos and p.get('mimeType') == 'text/plain':
            planos.append(_decodificar(datos))
        elif datos and p.get('mimeType') == 'text/html':
            htmls.append(_decodificar(datos))
        for hija in p.get('parts') or []:
            recorrer(hija, nivel + 1)

    recorrer(parte)
    if planos:
        return planos[0].strip()
    if htmls:
        return ' '.join(html.unescape(_ETIQUETA.sub(' ', _BLOQUE.sub(' ', htmls[0]))).split())
    return ''


def _decodificar(datos: str) -> str:
    try:
        return base64.urlsafe_b64decode(datos + '=' * (-len(datos) % 4)).decode('utf-8', 'replace')
    except (ValueError, TypeError):
        return ''
