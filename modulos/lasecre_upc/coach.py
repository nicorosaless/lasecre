"""El coach de estudio y el buenos días, con sus fuentes de verdad.

- Plan y app: `Plan.md` y el foco de la app de estudio en el Mac, por SSH (`SECRE_MAC_SSH`).
  El token de la API se lee allí y no sale del Mac. Sin Mac, la copia de solo
  lectura de `~/snapshots/estudio/Plan.md` (sin foco ni repasos).
- Calendario: Google Calendar personal por Composio (clases incluidas).
- Todoist: lo vencido y lo de hoy por Composio.
- Tiempo: wttr.in, opcional.
- Avisos abiertos: `eventos.sqlite3` de la raíz de estado (solo si existe),
  con su plazo calculado (`lasecre.repaso.lineas_avisos_abiertos`): lo que
  llegó de noche y vence hoy no se puede quedar fuera del buenos días.

`Coach` junta eso con `lasecre_upc.estudio` (las reglas) y un estado local
(qué avisos salieron, qué bloque empezó). Las fuentes se inyectan para probar
sin red.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Protocol

from lasecre_upc import estudio
from lasecre.calendario import Calendarios
from lasecre_upc.estudio import MADRID, Diario
from lasecre.util.http import abrir

SNAPSHOT = Path.home() / "snapshots/estudio/Plan.md"


def mac() -> str:
    """El host SSH del Mac (`SECRE_MAC_SSH`, o el de la caja del autor); vacío: no hay Mac."""
    from lasecre import legado

    return os.environ.get("SECRE_MAC_SSH") or str(legado.valor("mac_ssh") or "")

# Se ejecuta en el Mac con `python3 -`: plan, foco de la app y repasos vencidos.
_EN_EL_MAC = r'''
import json, os, urllib.request, datetime
v = os.path.expanduser("~/Documents/Obsidian/Estudio")
out = {"plan": open(os.path.join(v, "Plan.md"), encoding="utf-8").read()}
try:
    tok = open(os.path.expanduser("~/.config/remarkable-study/api-token")).read().strip()
    r = urllib.request.Request("http://127.0.0.1:4173/api/study/home",
                               headers={"Authorization": "Bearer " + tok})
    home = json.load(urllib.request.urlopen(r, timeout=8))
    f = home.get("focus") or {}
    out["foco"] = {"tema": f.get("topicLabel"), "recurso": f.get("resourceTitle"),
                   "asignatura": f.get("subjectTitle"), "estado": f.get("state"),
                   "siguiente": (f.get("next") or {}).get("label"), "ultimo": f.get("lastAt")}
except Exception as e:
    out["foco_error"] = type(e).__name__
try:
    prog = json.load(open(os.path.join(v, ".study/progress.json")))
    nodos = json.load(open(os.path.join(v, ".study/notes.json"))).get("nodes", {})
    ahora = datetime.datetime.now(datetime.timezone.utc).isoformat()
    out["repasos"] = sorted(os.path.basename(nodos.get(k, {}).get("path", k))
                            for k, p in prog.items()
                            if ((p.get("review") or {}).get("dueAt") or "9") <= ahora)
except Exception:
    out["repasos"] = []
print(json.dumps(out))
'''


class Fuentes(Protocol):
    def plan_y_app(self) -> dict: ...
    def eventos(self, desde: date, hasta: date) -> list[dict]: ...
    def crear_bloque(self, inicio: datetime, fin: datetime, titulo: str, descripcion: str) -> str: ...
    def todoist(self) -> list[dict]: ...
    def tiempo(self) -> str: ...


def _composio(slug: str, datos: dict, timeout: int = 45, cuenta: str | None = None) -> dict:
    """Calendar pasa cuenta="google": con dos cuentas, Composio sin --account
    a veces usaba la de la UPC, que no ve el calendario de la persona."""
    cuenta_arg = ["--account", cuenta] if cuenta else []
    p = subprocess.run(["composio", "execute", slug, *cuenta_arg, "-d", json.dumps(datos)],
                       capture_output=True, text=True, timeout=timeout)
    r = json.loads(p.stdout or "{}")
    if p.returncode or r.get("successful") is not True:
        raise RuntimeError(f"{slug}: {(r.get('error') or p.stderr or '')[:200]}")
    return r.get("data") or {}


class FuentesReales:
    def __init__(self, calendarios: dict) -> None:
        self.calendarios = calendarios

    def plan_y_app(self) -> dict:
        try:
            if not mac():
                raise RuntimeError("sin Mac")
            p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", mac(),
                                "python3", "-"], input=_EN_EL_MAC, capture_output=True,
                               text=True, timeout=25)
            datos = json.loads(p.stdout)
            datos["fuente"] = "la app de estudio del Mac"
            return datos
        except Exception:  # noqa: BLE001 — sin Mac queda la copia
            try:
                return {"plan": SNAPSHOT.read_text(encoding="utf-8"), "repasos": [],
                        "fuente": "copia de ~/snapshots/estudio (Mac sin respuesta)"}
            except OSError:
                return {"plan": "", "repasos": [], "fuente": "sin plan"}

    def eventos(self, desde: date, hasta: date) -> list[dict]:
        return Calendarios(self.calendarios).consultar(
            "dueno", desde.isoformat(), hasta.isoformat())["eventos"]

    def crear_bloque(self, inicio, fin, titulo, descripcion) -> str:
        datos = _composio("GOOGLECALENDAR_CREATE_EVENT", cuenta="google", datos={
            "calendar_id": self.calendarios["dueno"], "summary": titulo,
            "description": descripcion, "timezone": "Europe/Madrid",
            "start_datetime": inicio.astimezone(MADRID).strftime("%Y-%m-%dT%H:%M:%S"),
            "end_datetime": fin.astimezone(MADRID).strftime("%Y-%m-%dT%H:%M:%S"),
            "create_meeting_room": False, "send_updates": "none"})
        evento = datos.get("response_data") or datos.get("event") or datos
        return str(evento.get("id") or "")

    def todoist(self) -> list[dict]:
        datos = _composio("TODOIST_FILTER_TASKS", {"query": "overdue | today"})
        tareas = datos.get("results") or datos.get("tasks") or []
        return [{"tarea": t.get("content"), "vence": (t.get("due") or {}).get("date"),
                 "prioridad": t.get("priority")} for t in tareas]

    def tiempo(self) -> str:
        try:
            return abrir("https://wttr.in/Barcelona?format=%c+%t+%p&lang=es",
                         timeout=6).cuerpo.decode().strip()
        except Exception:  # noqa: BLE001
            return ""


# Una tarea vencida hace tantos días se pregunta una vez y no se repite
# en el buenos días hasta pasados REPREGUNTAR días.
VENCIDA_VIEJA = 3
REPREGUNTAR = 7


def lineas_todoist(tareas: list[dict], hoy: date,
                   preguntadas: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """Las tareas para el buenos días y el estado nuevo de las preguntadas.

    Una vencida de `VENCIDA_VIEJA` días o más se pregunta una vez
    («pregúntale…») y los `REPREGUNTAR` días siguientes va marcada para no
    nombrarla. Antes salía cada mañana con una propuesta nueva (Bending
    Spoons, del 18-nov al 6-dic). `preguntadas` es {tarea: fecha ISO}; lo que
    ya no está vencido se cae del estado."""
    lineas, vivas = [], {}
    for t in tareas:
        nombre = t.get("tarea") or t.get("error") or ""
        linea = f"- {nombre}"
        vence = t.get("vence") or ""
        if t.get("tarea") and vence and vence < hoy.isoformat():
            linea += f" (vencía {vence})"
            try:
                dias = (hoy - date.fromisoformat(vence[:10])).days
            except ValueError:
                dias = 0
            if dias >= VENCIDA_VIEJA:
                cuando = preguntadas.get(nombre)
                if cuando and (hoy - date.fromisoformat(cuando)).days < REPREGUNTAR:
                    d = date.fromisoformat(cuando)
                    linea += (f" · lleva {dias} días · ya le preguntaste el {d.day} "
                              f"de {_MESES[d.month - 1]} qué hacer: no la nombres")
                    vivas[nombre] = cuando
                else:
                    linea += (f" · lleva {dias} días · pregúntale una vez qué hace "
                              "con ella: borrarla, partirla o ponerle fecha")
                    vivas[nombre] = hoy.isoformat()
        lineas.append(linea)
    return lineas, vivas


class Coach:
    def __init__(self, fuentes: Fuentes, raiz: Path,
                 reloj: Callable[[], datetime] = lambda: datetime.now(MADRID)) -> None:
        self.fuentes = fuentes
        self.raiz = raiz
        self.diario = Diario(raiz / "estudio/sesiones.jsonl")
        self.ruta_estado = raiz / "estudio/estado.json"
        self.reloj = reloj

    # --- estado local ---

    def _estado(self) -> dict:
        try:
            return json.loads(self.ruta_estado.read_text())
        except (OSError, ValueError):
            return {}

    def _guardar(self, estado: dict) -> None:
        corte = (self.reloj().date() - timedelta(days=14)).isoformat()
        estado = {k: v for k, v in estado.items() if not k[:10].isdigit() or k[:10] >= corte}
        self.ruta_estado.parent.mkdir(parents=True, exist_ok=True)
        self.ruta_estado.write_text(json.dumps(estado, ensure_ascii=False))

    # --- piezas ---

    def _plan(self) -> tuple[dict, estudio.Tramo | None, str]:
        hoy = self.reloj().date()
        datos = self.fuentes.plan_y_app()
        tramos = estudio.tramos(datos.get("plan", ""), hoy.year)
        actual = estudio.tramo_actual(tramos, hoy)
        tema = actual.nombre if actual else "repaso"
        foco = datos.get("foco") or {}
        if foco.get("tema"):
            tema = f"{tema} (en la app: {foco['tema']})"
        return datos, actual, tema

    def _bloques(self, dia: date) -> tuple[list[dict], list[dict]]:
        eventos = self.fuentes.eventos(dia, dia + timedelta(days=1))
        return eventos, estudio.bloques_de_estudio(eventos)

    # --- acciones ---

    def planificar(self, dia: date | None = None) -> dict:
        """Pone en el calendario los bloques del día si aún no hay ninguno 📚."""
        ahora = self.reloj()
        dia = dia or ahora.date()
        datos, actual, _ = self._plan()
        eventos, ya = self._bloques(dia)
        if ya:
            return {"ok": True, "creados": [], "existentes": [_franja(e) for e in ya]}
        hechos = self.diario.minutos_semana(dia)
        # Lo ya puesto en el calendario para otros días de esa semana que aún
        # no han pasado cuenta como comprometido: planificar la semana día a
        # día no debe sumar más de 14 h.
        semana = estudio.lunes(dia)
        comprometidos = sum(
            int((estudio._dt(e["fin"]) - estudio._dt(e["inicio"])).total_seconds() // 60)
            for e in estudio.bloques_de_estudio(
                self.fuentes.eventos(semana, semana + timedelta(days=7)))
            if "T" in e["inicio"] and e["inicio"][:10] != dia.isoformat()
            and e["inicio"][:10] >= ahora.date().isoformat())
        objetivo = estudio.objetivo_hoy(hechos + comprometidos, dia)
        if not self.diario.sesiones():
            # Diario recién estrenado: no se sabe lo estudiado esta semana, así
            # que la media del día, no la semana entera de golpe.
            objetivo = estudio.META_SEMANA_MIN // 7
        libres = estudio.huecos(eventos, dia, ahora=ahora if dia == ahora.date() else None)
        bloques = estudio.proponer_bloques(libres, objetivo)
        nombre = actual.nombre if actual else "repaso"
        descripcion = (f"Tramo: {nombre}\nGate: {actual.gate if actual else '-'}\n\n"
                       f"Esta semana:\n{estudio.tareas_semana(datos.get('plan', ''), dia)}\n\n"
                       "Puesto por la secre. Muévelo si no te va; dile «muévelo» y busca otro hueco.")
        creados = []
        for b in bloques:
            self.fuentes.crear_bloque(b.inicio, b.fin, f"{estudio.PREFIJO} Estudio · {nombre}",
                                      descripcion)
            creados.append(f"{b.inicio:%H:%M}–{b.fin:%H:%M}")
        return {"ok": True, "objetivo_min": objetivo, "hechos_semana_min": hechos,
                "comprometidos_semana_min": comprometidos,
                "creados": creados, "sin_hueco": not bloques}

    def estado(self, dias: int = 1) -> dict:
        ahora = self.reloj()
        hoy = ahora.date()
        datos, actual, tema = self._plan()
        eventos = self.fuentes.eventos(hoy, hoy + timedelta(days=max(1, min(dias, 14))))
        huecos = {}
        for i in range(max(1, min(dias, 14))):
            dia = hoy + timedelta(days=i)
            del_dia = [e for e in eventos if e["inicio"][:10] == dia.isoformat()]
            huecos[dia.isoformat()] = [f"{a:%H:%M}–{b:%H:%M}" for a, b in
                                       estudio.huecos(del_dia, dia, ahora=ahora if i == 0 else None)]
        tramos = estudio.tramos(datos.get("plan", ""), hoy.year)
        siguiente = estudio.siguiente_tramo(tramos, hoy)
        return {
            "ok": True, "fuente_plan": datos.get("fuente"),
            "tramo": _tramo(actual), "siguiente_tramo": _tramo(siguiente),
            "tareas_semana": estudio.tareas_semana(datos.get("plan", ""), hoy),
            "foco_app": datos.get("foco"), "repasos_vencidos": datos.get("repasos", []),
            "semana_min": self.diario.minutos_semana(hoy),
            "meta_semana_min": estudio.META_SEMANA_MIN,
            "hoy_min": self.diario.minutos_dia(hoy),
            "dias_a_cero_antes_de_hoy": self.diario.dias_a_cero_antes(hoy),
            "bloques": [_franja(e) for e in estudio.bloques_de_estudio(eventos)],
            "huecos": huecos, "tema": tema,
        }

    def empujon(self) -> str:
        ahora = self.reloj()
        _, actual, tema = self._plan()
        _, bloques = self._bloques(ahora.date())
        estado = self._estado()
        mensaje = estudio.empujon(ahora, bloques, tema=tema, diario=self.diario, estado=estado)
        self._guardar(estado)
        return mensaje or ""

    def buenos_dias(self) -> str:
        """Contexto para el cron del buenos días. Antes deja puestos los bloques de hoy."""
        ahora = self.reloj()
        hoy = ahora.date()
        try:
            plan = self.planificar(hoy)
        except Exception as exc:  # noqa: BLE001 — el resumen sale igual
            plan = {"ok": False, "error": type(exc).__name__}
        est = self.estado(1)
        eventos = [e for e in self.fuentes.eventos(hoy, hoy + timedelta(days=1))]
        try:
            tareas = self.fuentes.todoist()
        except Exception as exc:  # noqa: BLE001
            tareas = [{"error": f"Todoist no responde ({type(exc).__name__})"}]
        partes = [
            f"Hoy es {_DIAS[hoy.weekday()]} {hoy.day} de {_MESES[hoy.month - 1]}. "
            f"Tiempo en Barcelona: {self.fuentes.tiempo() or 'sin dato'}.",
            "## Agenda de hoy (Google Calendar)",
            "\n".join(f"- {_franja(e)}" for e in eventos) or "- nada",
            "## Todoist: vencido y de hoy",
            "\n".join(self._lineas_todoist(tareas, hoy)) or "- nada",
            f"## Estudio (fuente: {est['fuente_plan']})",
            json.dumps({**{k: est[k] for k in ("tramo", "siguiente_tramo", "foco_app",
                                               "repasos_vencidos", "semana_min", "meta_semana_min",
                                               "dias_a_cero_antes_de_hoy")},
                        **self._diario_desde(hoy)},
                       ensure_ascii=False, default=str),
            f"Lista de esta semana:\n{est['tareas_semana'] or '(sin lista)'}",
            "## Bloques de estudio de hoy",
            json.dumps(plan, ensure_ascii=False),
        ]
        avisos_abiertos = self._avisos_abiertos(ahora)
        if avisos_abiertos:
            partes += ["## Avisos abiertos (plazos y avisos sin cerrar, también los de la noche)",
                       avisos_abiertos]
        partes += self._conexiones_rotas(ahora)
        frentes_md = self.raiz / "frentes.md"
        if frentes_md.is_file():
            try:
                texto_frentes = frentes_md.read_text(encoding="utf-8").strip()
            except OSError:
                texto_frentes = ""
            if texto_frentes:
                partes += ["## Frentes abiertos (precalculado)", texto_frentes]
        if hoy.weekday() == 6:
            # El domingo el repaso de la semana va dentro (plan-secre-bark, punto 1).
            try:
                partes += ["## Repaso de la semana", self.semana()]
            except Exception as exc:  # noqa: BLE001 — el buenos días sale igual
                partes += ["## Repaso de la semana", f"(no disponible: {type(exc).__name__})"]
        return "\n\n".join(partes)

    def _lineas_todoist(self, tareas: list[dict], hoy: date) -> list[str]:
        estado = self._estado()
        preguntadas = dict(estado.get("vencidas_preguntadas") or {})
        lineas, vivas = lineas_todoist(tareas, hoy, preguntadas)
        if vivas != preguntadas:
            self._guardar({**estado, "vencidas_preguntadas": vivas})
        return lineas

    def _conexiones_rotas(self, ahora: datetime) -> list[str]:
        """C3 del inventario: las conexiones rotas que la persona aún no sabe, una
        vez. Se marcan como avisadas al meterlas en el contexto."""
        from lasecre import conexiones

        ruta = self.raiz / "conexiones.json"
        try:
            rotas = conexiones.pendientes_de_aviso(conexiones.leer(ruta), ahora)
        except Exception:  # noqa: BLE001 — sin inventario, sin sección
            return []
        if not rotas:
            return []
        lineas = []
        for e in rotas:
            lineas.append(f"- {e.get('nombre')}: {e.get('clase_error')} desde "
                          f"{(e.get('desde') or '?')[:10]} · qué hacer: {conexiones.accion(e)}")
            try:
                conexiones.marcar_avisado(e["nombre"], ahora=ahora, ruta=ruta)
            except Exception:  # noqa: BLE001 — sale otra vez mañana
                pass
        return ["## Conexiones rotas", "\n".join(lineas)]

    def _diario_desde(self, hoy: date) -> dict:
        """Desde cuándo cuenta el diario y cuántas sesiones tiene. Sin sesiones,
        el día del estreno se guarda la primera vez: antes salía null cada
        mañana y el buenos días decía «se estrena hoy» durante semanas."""
        sesiones = self.diario.sesiones()
        estado = self._estado()
        estreno = estado.get("diario_estreno")
        if not estreno:
            estreno = hoy.isoformat()
            self._guardar({**estado, "diario_estreno": estreno})
        primera = min((s["inicio"][:10] for s in sesiones), default=estreno)
        return {"diario_desde": min(primera, estreno), "diario_sesiones": len(sesiones)}

    def _avisos_abiertos(self, ahora: datetime) -> str:
        """Los avisos abiertos de `eventos.sqlite3`, lo que vence antes arriba.
        Sin libro no hay sección (y no se crea el fichero)."""
        from lasecre import eventos, repaso

        if not (self.raiz / eventos.FICHERO).is_file():
            return ""
        try:
            filas = eventos.Libro(self.raiz).recientes(limite=200, activos=True,
                                                       desde=ahora - timedelta(days=21))
            return "\n".join(repaso.lineas_avisos_abiertos(filas, ahora))
        except Exception as exc:  # noqa: BLE001 — el buenos días sale igual
            return f"(no disponible: {type(exc).__name__})"

    def semana(self) -> str:
        """Contexto del repaso del domingo: horas por día y lo que viene."""
        hoy = self.reloj().date()
        inicio = estudio.lunes(hoy)
        dias = [f"- {_DIAS[i]}: {self.diario.minutos_dia(inicio + timedelta(days=i))} min"
                for i in range(7)]
        sesiones = [s for s in self.diario.sesiones() if s["inicio"][:10] >= inicio.isoformat()]
        est = self.estado(7 - hoy.weekday() + 7)
        return "\n\n".join([
            f"Semana del {inicio:%d/%m}: {self.diario.minutos_semana(hoy)} min de "
            f"{estudio.META_SEMANA_MIN}.", "\n".join(dias),
            "Sesiones:\n" + "\n".join(f"- {s['inicio'][:16]} {s['minutos']} min · {s['tema']}"
                                      + (f" · {s['nota']}" if s.get("nota") else "")
                                      for s in sesiones),
            json.dumps({k: est[k] for k in ("tramo", "siguiente_tramo", "tareas_semana",
                                            "repasos_vencidos", "huecos")},
                       ensure_ascii=False, default=str),
        ])


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def _tramo(t: estudio.Tramo | None) -> dict | None:
    if t is None:
        return None
    return {"nombre": t.nombre, "inicio": t.inicio.isoformat(), "fin": t.fin.isoformat(),
            "gate": t.gate}


def _franja(e: dict) -> str:
    if e.get("dia_completo") or "T" not in e.get("inicio", ""):
        return f"todo el día · {e.get('titulo', '')}"
    return f"{e['inicio'][11:16]}–{e['fin'][11:16]} · {e.get('titulo', '')}"
