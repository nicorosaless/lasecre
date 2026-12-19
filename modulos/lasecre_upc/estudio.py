"""Coach de estudio: el plan de la persona, sus horas, sus huecos y los empujones.

La fuente del plan es `Plan.md` de la app de estudio de la persona (su vault
en el Mac, `coach.mac()`). De ahí salen los tramos con su gate y la lista de la semana.
Las reglas que se aplican aquí son las suyas:

- 14 h por semana de media, medidas de lunes a domingo.
- Nunca dos días seguidos a cero: el segundo se salva con 20 min de repaso.
- Días largos de 3-4 h y cortos de 30-60 min.

Lo estudiado se apunta en un diario local (`sesiones.jsonl`) cuando la persona lo
cuenta; un bloque en el calendario no cuenta como hecho. Los bloques de estudio
son eventos de su Google Calendar cuyo título empieza por 📚.

Sin red ni Hermes: los adaptadores viven en `scripts/secre-estudio.py`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
META_SEMANA_MIN = 14 * 60
DIA_LARGO_MIN = 240
MINIMO_DIA_MIN = 20          # el repaso que salva un día
BLOQUE_MAX_MIN = 120
BLOQUE_MIN_MIN = 45
DESCANSO_MIN = 15
MARGEN_MIN = 15              # alrededor de clases y citas
COMIDA = (time(14), time(15))
PREFIJO = "📚"

MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7,
         "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}


def _mes(texto: str) -> int:
    return MESES[texto.strip().lower()[:3]]


def lunes(dia: date) -> date:
    return dia - timedelta(days=dia.weekday())


# --- plan --------------------------------------------------------------------

@dataclass(frozen=True)
class Tramo:
    nombre: str
    inicio: date
    fin: date
    gate: str


_FECHAS = re.compile(r"(\d{1,2})\s*([a-záéíóú]+)?\s*→\s*(\d{1,2})\s*([a-záéíóú]+)", re.I)


def tramos(plan: str, anio: int) -> list[Tramo]:
    """Filas de la tabla «## Calendario» de Plan.md."""
    seccion = plan.split("## Calendario", 1)[-1].split("\n## ", 1)[0]
    salida = []
    for linea in seccion.splitlines():
        celdas = [c.strip() for c in linea.strip().strip("|").split("|")]
        if len(celdas) < 3:
            continue
        m = _FECHAS.search(celdas[1])
        if not m:
            continue
        d1, m1, d2, m2 = m.groups()
        fin_mes = _mes(m2)
        ini_mes = _mes(m1) if m1 else fin_mes
        inicio = date(anio, ini_mes, int(d1))
        fin = date(anio + (1 if fin_mes < ini_mes else 0), fin_mes, int(d2))
        salida.append(Tramo(celdas[0], inicio, fin, celdas[2]))
    return salida


def tramo_actual(lista: list[Tramo], hoy: date) -> Tramo | None:
    return next((t for t in lista if t.inicio <= hoy <= t.fin), None)


def siguiente_tramo(lista: list[Tramo], hoy: date) -> Tramo | None:
    return next((t for t in lista if t.inicio > hoy), None)


_SEMANA = re.compile(r"\*\*Semana del (\d{1,2})(?: de ([a-záéíóú]+))? al (\d{1,2}) de ([a-záéíóú]+)\*\*",
                     re.I)


def _vinetas(lineas: list[str]) -> str:
    salida = []
    for linea in lineas:
        if linea.startswith(("**", "### ", "## ")):
            break
        if linea.strip():
            salida.append(linea.rstrip())
    return "\n".join(salida)


def tareas_semana(plan: str, hoy: date) -> str:
    """La lista de la semana que contiene hoy; si no hay, la del bloque actual."""
    lineas = plan.splitlines()
    for i, linea in enumerate(lineas):
        m = _SEMANA.search(linea)
        if not m:
            continue
        d1, m1, d2, m2 = m.groups()
        fin_mes = _mes(m2)
        inicio = date(hoy.year, _mes(m1) if m1 else fin_mes, int(d1))
        fin = date(hoy.year, fin_mes, int(d2))
        if inicio <= hoy <= fin:
            return _vinetas(lineas[i + 1:])
    actual = tramo_actual(tramos(plan, hoy.year), hoy)
    if actual:
        for i, linea in enumerate(lineas):
            if linea.startswith("### ") and linea[4:].startswith(actual.nombre):
                return _vinetas(lineas[i + 1:])
    return ""


# --- diario de sesiones --------------------------------------------------------

class Diario:
    """Lo estudiado de verdad, según la persona. Una línea JSON por sesión."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def registrar(self, inicio: datetime, minutos: int, tema: str, nota: str = "") -> dict:
        if minutos <= 0 or minutos > 16 * 60:
            raise ValueError("minutos fuera de rango")
        fila = {"inicio": inicio.astimezone(MADRID).isoformat(timespec="minutes"),
                "minutos": int(minutos), "tema": tema.strip(), "nota": nota.strip()}
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        with self.ruta.open("a", encoding="utf-8") as f:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
        return fila

    def sesiones(self) -> list[dict]:
        try:
            texto = self.ruta.read_text(encoding="utf-8")
        except OSError:
            return []
        salida = []
        for linea in texto.splitlines():
            try:
                salida.append(json.loads(linea))
            except ValueError:
                continue
        return salida

    def _por_dia(self) -> dict[date, int]:
        dias: dict[date, int] = {}
        for s in self.sesiones():
            try:
                dia = datetime.fromisoformat(s["inicio"]).astimezone(MADRID).date()
            except (KeyError, ValueError):
                continue
            dias[dia] = dias.get(dia, 0) + int(s.get("minutos") or 0)
        return dias

    def minutos_dia(self, dia: date) -> int:
        return self._por_dia().get(dia, 0)

    def minutos_semana(self, hoy: date) -> int:
        inicio = lunes(hoy)
        return sum(m for d, m in self._por_dia().items() if inicio <= d < inicio + timedelta(days=7))

    def dias_a_cero_antes(self, hoy: date, tope: int = 7) -> int:
        """Días seguidos sin estudiar justo antes de hoy (hasta `tope`)."""
        dias = self._por_dia()
        cuenta = 0
        while cuenta < tope and not dias.get(hoy - timedelta(days=cuenta + 1)):
            cuenta += 1
        return cuenta


# --- huecos y bloques ------------------------------------------------------------

def _dt(texto: str) -> datetime:
    valor = datetime.fromisoformat(texto)
    return valor if valor.tzinfo else valor.replace(tzinfo=MADRID)


def _al_cuarto(momento: datetime) -> datetime:
    momento = momento.astimezone(MADRID).replace(second=0, microsecond=0)
    resto = momento.minute % 15
    return momento if resto == 0 else momento + timedelta(minutes=15 - resto)


def hora_de_empezar(dia: date) -> int:
    """Entre semana hay clase a las 8; el fin de semana, después del buenos días (9:30)."""
    return 10 if dia.weekday() >= 5 else 8


def huecos(eventos: list[dict], dia: date, *, desde_hora: int | None = None, hasta_hora: int = 22,
           ahora: datetime | None = None) -> list[tuple[datetime, datetime]]:
    """Ratos libres del día de al menos BLOQUE_MIN_MIN, con margen alrededor de lo ocupado."""
    desde_hora = hora_de_empezar(dia) if desde_hora is None else desde_hora
    inicio = datetime.combine(dia, time(desde_hora), MADRID)
    fin = datetime.combine(dia, time(hasta_hora), MADRID)
    if ahora is not None:
        inicio = max(inicio, _al_cuarto(ahora))
    margen = timedelta(minutes=MARGEN_MIN)
    ocupado = [(datetime.combine(dia, COMIDA[0], MADRID), datetime.combine(dia, COMIDA[1], MADRID))]
    for e in eventos:
        if e.get("dia_completo") or not e.get("ocupa_tiempo", True) or "T" not in e["inicio"]:
            continue
        a, b = _dt(e["inicio"]) - margen, _dt(e["fin"]) + margen
        if b > inicio and a < fin:
            ocupado.append((a, b))
    ocupado.sort()
    libres, cursor = [], inicio
    for a, b in ocupado:
        if a > cursor:
            libres.append((cursor, min(a, fin)))
        cursor = max(cursor, b)
    if cursor < fin:
        libres.append((cursor, fin))
    minimo = timedelta(minutes=BLOQUE_MIN_MIN)
    return [(a, b) for a, b in libres if b - a >= minimo]


def objetivo_hoy(minutos_semana: int, hoy: date, meta: int = META_SEMANA_MIN) -> int:
    """Minutos para hoy: lo que falta de la semana repartido entre los días que quedan."""
    falta = meta - minutos_semana
    if falta <= 0:
        return MINIMO_DIA_MIN
    dias = 7 - hoy.weekday()
    objetivo = round(falta / dias / 15) * 15
    return max(30, min(DIA_LARGO_MIN, objetivo))


@dataclass(frozen=True)
class Bloque:
    inicio: datetime
    fin: datetime

    @property
    def minutos(self) -> int:
        return int((self.fin - self.inicio).total_seconds() // 60)


def proponer_bloques(libres: list[tuple[datetime, datetime]], objetivo_min: int) -> list[Bloque]:
    bloques, restante = [], objetivo_min
    for a, b in libres:
        cursor = a
        while restante > 0:
            hueco = int((b - cursor).total_seconds() // 60)
            dur = min(hueco, BLOQUE_MAX_MIN, restante)
            if dur <= 0 or (dur < BLOQUE_MIN_MIN and dur != restante):
                break
            if dur < 30 and bloques:  # un resto de 15 min no es un bloque
                return bloques
            bloques.append(Bloque(cursor, cursor + timedelta(minutes=dur)))
            restante -= dur
            cursor += timedelta(minutes=dur + DESCANSO_MIN)
        if restante <= 0:
            break
    return bloques


def bloques_de_estudio(eventos: list[dict]) -> list[dict]:
    return [e for e in eventos if (e.get("titulo") or "").startswith(PREFIJO)]


# --- empujones ---------------------------------------------------------------------

def marcar_empezado(estado: dict, evento_id: str) -> None:
    estado[f"empezado|{evento_id}"] = True


def _hm(momento: datetime) -> str:
    return momento.astimezone(MADRID).strftime("%H:%M")


def empujon(ahora: datetime, bloques: list[dict], *, tema: str, diario: Diario,
            estado: dict) -> str | None:
    """El aviso que toca ahora, o None. Cada aviso sale una sola vez (en `estado`)."""
    hoy = ahora.astimezone(MADRID).date()

    def una_vez(clave: str) -> bool:
        clave = f"{hoy.isoformat()}|{clave}"
        if estado.get(clave):
            return False
        estado[clave] = True
        return True

    # Con un bloque hoy, sus propios avisos ya piden cuentas: el de día a
    # cero es para los días sin plan.
    hay_bloque = False
    for b in bloques:
        ini, fin = _dt(b["inicio"]), _dt(b["fin"])
        if ini.astimezone(MADRID).date() != hoy:
            continue
        hay_bloque = True
        rango = f"{_hm(ini)} a {_hm(fin)}"
        if ini - timedelta(minutes=5) <= ahora < ini + timedelta(minutes=15) \
                and una_vez(f"{b['id']}|inicio"):
            return (f"De {rango} toca estudiar {tema}.\n"
                    "Dime «empiezo» cuando arranques, o «muévelo» si no puedes.")
        if ini + timedelta(minutes=20) <= ahora < fin and not estado.get(f"empezado|{b['id']}") \
                and estado.get(f"{hoy.isoformat()}|{b['id']}|inicio") \
                and una_vez(f"{b['id']}|insiste"):
            return (f"¿Has empezado? El bloque de {rango} ya lleva 20 min. "
                    "Aunque sean 30 min de ejercicios, ya cuenta. Si no puedes, dime «muévelo».")
        if fin <= ahora < fin + timedelta(minutes=60) and una_vez(f"{b['id']}|fin"):
            return ("Fin del bloque. ¿Qué has hecho y cuánto rato? Lo apunto. "
                    "Si algo te ha quedado flojo, dímelo y lo meto en el repaso.")
    if 19 <= ahora.astimezone(MADRID).hour < 22 and not hay_bloque \
            and diario.minutos_dia(hoy) == 0 and diario.dias_a_cero_antes(hoy) >= 1 \
            and una_vez("cero"):
        dias = diario.dias_a_cero_antes(hoy)
        previo = ("Ayer fue día a cero" if dias == 1
                  else f"Llevas {dias if dias < 7 else 'más de 6'} días sin estudio apuntado")
        return (f"{previo} y hoy todavía no has estudiado. ¿Te animas a 20 min de repaso "
                f"({tema})? Dime «hecho» al acabar.")
    return None
