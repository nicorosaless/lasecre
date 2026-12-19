"""Tareas de Todoist de la persona por Composio, sin pasar por el modelo para el esquema."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from lasecre.composio import ZONA, AppError, Composio, a_madrid, sin_acentos

MAX_PAGINAS = 5
POR_PAGINA = 200
MAX_DESCRIPCION = 200
_FECHA = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_FECHA_HORA = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$')


class Todoist:
    def __init__(self, composio: Composio) -> None:
        self.composio = composio
        self._proyectos: dict[str, str] | None = None  # id -> nombre, por proceso

    def tareas(self, filtro: str | None = None) -> dict:
        datos: dict = {'limit': POR_PAGINA}
        if filtro and filtro.strip():
            datos['filter'] = filtro.strip()
        tareas, vistos = [], set()
        for _ in range(MAX_PAGINAS):
            pagina = self.composio.ejecutar('TODOIST_GET_ALL_TASKS', datos)
            lote = pagina.get('tasks', pagina.get('results'))
            if not isinstance(lote, list):
                raise AppError('Todoist devolvió una lista de tareas ilegible; no equivale a no tener tareas')
            tareas += [self._tarea(t) for t in lote]
            cursor = pagina.get('next_cursor')
            if not cursor:
                return {'ok': True, 'tareas': tareas, 'completo': True}
            if cursor in vistos:
                raise AppError('La paginación de Todoist no avanza')
            vistos.add(cursor)
            datos['cursor'] = cursor
        return {'ok': True, 'tareas': tareas, 'completo': False,
                'aviso': f'Hay más de {len(tareas)} tareas; afina el filtro'}

    def crear(self, contenido: str, proyecto: str | None = None, vence: str | None = None,
              descripcion: str | None = None, prioridad: int | None = None) -> dict:
        if not (contenido or '').strip():
            raise AppError('La tarea necesita contenido')
        datos: dict = {'content': contenido.strip()}
        if proyecto:
            datos['project_id'] = self.proyecto_id(proyecto)
        datos |= _campos(vence, descripcion, prioridad)
        return {'ok': True, **self._tarea(self.composio.ejecutar('TODOIST_CREATE_TASK', datos))}

    def actualizar(self, tarea_id: str, contenido: str | None = None, vence: str | None = None,
                   descripcion: str | None = None, prioridad: int | None = None) -> dict:
        cambios = _campos(vence, descripcion, prioridad)
        if contenido:
            cambios = {'content': contenido.strip(), **cambios}
        if not cambios:
            raise AppError('No hay nada que cambiar: pasa contenido, vence, descripcion o prioridad')
        datos = {'task_id': _id(tarea_id), **cambios}
        return {'ok': True, **self._tarea(self.composio.ejecutar('TODOIST_UPDATE_TASK', datos))}

    def cerrar(self, tarea_id: str) -> dict:
        self.composio.ejecutar('TODOIST_CLOSE_TASK', {'task_id': _id(tarea_id)})
        return {'ok': True, 'id': tarea_id, 'cerrada': True}

    def describir(self, tarea_id: str) -> str:
        """Para pedir permiso de borrado: qué tarea es, si se puede leer."""
        try:
            t = self._tarea(self.composio.ejecutar('TODOIST_GET_TASK', {'task_id': _id(tarea_id)}))
        except AppError:
            return f'tarea de Todoist {tarea_id}'
        return f"tarea de Todoist «{t['contenido']}» ({t['proyecto']}, vence {t['vence'] or 'sin fecha'})"

    def borrar(self, tarea_id: str) -> dict:
        self.composio.ejecutar('TODOIST_DELETE_TASK', {'task_id': _id(tarea_id)})
        return {'ok': True, 'id': tarea_id, 'borrada': True}

    def proyecto_id(self, nombre: str) -> str:
        clave = sin_acentos(nombre)
        for refrescar in (False, True):
            proyectos = self._leer_proyectos(refrescar)
            for pid, visible in proyectos.items():
                if sin_acentos(visible) == clave or pid == nombre:
                    return pid
        raise AppError(f'No hay ningún proyecto «{nombre}» en Todoist. Proyectos: '
                       + ', '.join(proyectos.values()))

    def _leer_proyectos(self, refrescar: bool = False) -> dict[str, str]:
        if self._proyectos is None or refrescar:
            datos = self.composio.ejecutar('TODOIST_GET_ALL_PROJECTS', {})
            lista = datos.get('projects', datos.get('results'))
            if not isinstance(lista, list):
                raise AppError('Todoist devolvió una lista de proyectos ilegible')
            self._proyectos = {p['id']: p.get('name', '') for p in lista if isinstance(p, dict) and p.get('id')}
        return self._proyectos

    def _tarea(self, t: dict) -> dict:
        if not isinstance(t, dict) or not t.get('id'):
            raise AppError('Todoist devolvió una tarea sin id')
        pid = t.get('project_id')
        proyectos = self._leer_proyectos()
        if pid and pid not in proyectos:
            proyectos = self._leer_proyectos(refrescar=True)
        due = t.get('due') or {}
        prioridad = t.get('priority')
        return {'id': t['id'], 'contenido': t.get('content', ''),
                'proyecto': proyectos.get(pid, pid), 'vence': a_madrid(due.get('date')),
                'recurrente': bool(due.get('is_recurring')),
                'prioridad': 5 - prioridad if isinstance(prioridad, int) and 1 <= prioridad <= 4 else None,
                'descripcion': (t.get('description') or '')[:MAX_DESCRIPCION]}


def _campos(vence: str | None, descripcion: str | None, prioridad: int | None) -> dict:
    datos: dict = {}
    if vence and vence.strip():
        datos |= campos_vence(vence.strip())
    if prioridad is not None:
        if prioridad not in (1, 2, 3, 4):
            raise AppError('prioridad va de 1 (urgente, p1) a 4 (normal, p4)')
        datos['priority'] = 5 - prioridad
    if descripcion is not None:
        datos['description'] = descripcion
    return datos


def campos_vence(vence: str) -> dict:
    """YYYY-MM-DD fija el día; YYYY-MM-DDTHH:MM es hora de Madrid; lo demás lo interpreta Todoist en castellano."""
    if _FECHA.match(vence):
        return {'due_date': vence}
    if _FECHA_HORA.match(vence):
        try:
            local = datetime.fromisoformat(vence).replace(tzinfo=ZONA)
        except ValueError:
            raise AppError(f'Fecha imposible: {vence}') from None
        return {'due_datetime': local.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    return {'due_string': vence, 'due_lang': 'es'}


def _id(valor: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise AppError('Falta el id de la tarea')
    return valor.strip()
