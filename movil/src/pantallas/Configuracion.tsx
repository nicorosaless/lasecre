import { cambiarProteccion, protegida } from "../estado/proteccion";
import Constants from "expo-constants";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useCallback, useEffect, useState } from "react";
import { ActionSheetIOS, ActivityIndicator, Alert, Text, View } from "react-native";

import type { DispositivoEmparejado, MaquinaApi } from "../api/tipos";
import { NOMBRE } from "../datos/demo";
import { ORDENADOR_DEMO } from "../datos/navegador";
import { VERSION_ORDENADOR_DEMO } from "../datos/versionDemo";
import { conexionesPorArreglar } from "../estado/capacidades";
import {
  faseTarjeta,
  filasDispositivos,
  seccionesConfig,
  tarjetaOrdenador,
  textoLatencia,
  urlCorta,
  versionApp,
  type TarjetaOrdenador,
  type AccionConfig,
  type FilaConfig,
  type FilaDispositivo,
} from "../estado/configuracion";
import { useModo } from "../estado/modo";
import { subFilaActualizar } from "../estado/actualizar";
import { leerInformes, subFilaInformes } from "../estado/informes";
import { Servidor } from "../api/errores";
import { useActualizacion, useEstadoOrdenador } from "../estado/ordenadorVivo";
import { alCambiarCaja } from "../estado/cambiosCaja";
import { CLAVE_SILENCIO, leerSilencioLocal, opcionesSilencio, silencioVigente, textoSilencio } from "../estado/silencio";
import { faseConexion, type FaseConexion, type LineaConexion } from "../estado/faseConexion";
import { textoDeError, useClienteReal, useConexiones, useDesemparejar, useDispositivos, useInstancia, useSesion } from "../estado/real";
import { useNav } from "../navegacion";
import { TemaLocal, useTema, useTemaPantalla } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Baldosa, Boton, Interruptor, F, Ilus, Lista, Pulsable, SeccionH, Sep, Tarjeta, Titulo, Vacio } from "../ui/base";
import { Icono } from "../ui/Icono";
import { PaginaEmpujada } from "./comun";
import { HojaConexion } from "./Conexiones";
import { EstadoOrdenadorVista } from "./EstadoOrdenador";

/**
 * Configuración (revisión Naru real §2.4): el sitio único de lo de la app. Se abre con el
 * engranaje de abajo del cajón. Qué filas salen lo decide `estado/configuracion.ts`.
 */

/* datos de demostración coherentes con el resto de la demo (Marta, el ordenador de `ORDENADOR_DEMO`) */
const DUENO_DEMO = "Marta";
const haceDias = (n: number, h = 9, m = 30) => {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() - n, h, m).toISOString();
};
const DISPOSITIVOS_DEMO: DispositivoEmparejado[] = [
  { id: "demo-iphone", nombre: "iPhone de Marta", plataforma: "ios", creado: haceDias(8, 10, 0), ultimo_uso: haceDias(0), este: true },
  { id: "demo-ipad", nombre: "iPad de Marta", plataforma: "ios", creado: haceDias(2, 18, 0), ultimo_uso: null, este: false },
];

const MAQUINA_DEMO: MaquinaApi = {
  nombre: urlCorta(ORDENADOR_DEMO.enlace)?.split(".")[0] ?? "portatil-de-marta",
  tailscale: { conectado: true, ip: null },
  encendido_desde: haceDias(2, 8, 15),
  version: VERSION_ORDENADOR_DEMO.actual,
  commit: null,
  dueno: DUENO_DEMO,
};

function versionDeLaApp(): string {
  const c = Constants.expoConfig;
  return versionApp(c?.version ?? null, c?.ios?.buildNumber ?? null);
}

function FilaVista({ fila, onPress, onLongPress }: { fila: FilaConfig; onPress?: () => void; onLongPress?: () => void }) {
  const t = useTema();
  const color = fila.peligro && onPress ? t.hot : t.t1;
  const cuerpo = (
    <>
      <Baldosa n={fila.icono} color={fila.peligro && onPress ? t.hot : undefined} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.fila, { color }]} numberOfLines={1}>
          {fila.titulo}
        </Text>
        {fila.sub ? (
          <Text style={[F.p14, { color: fila.aviso ? t.warn : t.t2 }]} numberOfLines={2}>
            {fila.sub}
          </Text>
        ) : null}
      </View>
      {fila.valor ? (
        <Text style={[F.apoyo, { color: t.t2, maxWidth: "50%", textAlign: "right" }]} numberOfLines={1}>
          {fila.valor}
        </Text>
      ) : null}
      {onPress && !fila.peligro ? <Icono n="chev" size={16} color={fila.aviso ? t.warn : t.t2} /> : null}
    </>
  );
  const st = { flexDirection: "row" as const, gap: 12, alignItems: "center" as const, paddingVertical: 10, paddingHorizontal: 14, minHeight: 60 };
  const label = [fila.titulo, fila.valor, fila.sub].filter(Boolean).join(": ");
  return onPress || onLongPress ? (
    <Pulsable onPress={onPress} onLongPress={onLongPress} style={st} label={label}>
      {cuerpo}
    </Pulsable>
  ) : (
    <View accessible accessibilityLabel={label} style={st}>
      {cuerpo}
    </View>
  );
}

/* ---------- «Tu ordenador»: la tarjeta de arriba y su ficha ---------- */

/** La fase de la cabecera (`estado/faseConexion.ts`), con un solo temporizador al próximo cambio. */
function useFaseTarjeta(linea: LineaConexion, activo: boolean): FaseConexion {
  const [, repintar] = useState(0);
  const ahora = Date.now();
  const f = faseConexion(linea, ahora);
  useEffect(() => {
    if (!activo || f.proximoMs === null) return;
    const tm = setTimeout(() => repintar((x) => x + 1), f.proximoMs + 16);
    return () => clearTimeout(tm);
  }, [activo, f.proximoMs, f.fase, f.visible, linea]);
  return activo ? faseTarjeta(linea, ahora) : "conectado";
}

function PuntoFase({ fase }: { fase: FaseConexion }) {
  const t = useTema();
  return <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: fase === "conectado" ? t.acc : t.warn }} />;
}

function TarjetaOrdenadorVista({ c, demo, onPress }: { c: TarjetaOrdenador; demo: boolean; onPress: () => void }) {
  const t = useTema();
  const mal = c.fase !== "conectado";
  const label = [c.titulo, c.nombre, c.estado, c.encendido, c.version].filter(Boolean).join(". ");
  return (
    <Tarjeta style={{ padding: 0 }}>
      <Pulsable onPress={onPress} label={label} radio={R.tarjeta} style={{ flexDirection: "row", gap: 14, alignItems: "center", padding: 16 }}>
        <Ilus n="portatil" size={56} />
        <View style={{ flex: 1, minWidth: 0, gap: 1 }}>
          <Text style={[F.cuerpoM, { color: t.t1 }]} numberOfLines={1}>
            {c.titulo}
          </Text>
          {c.nombre ? (
            <Text style={[F.p14, { color: t.t2 }]} numberOfLines={1}>
              {c.nombre}
            </Text>
          ) : null}
          <View style={{ flexDirection: "row", gap: 6, alignItems: "center", marginTop: 2 }}>
            <PuntoFase fase={c.fase} />
            <Text style={[F.p14, { color: mal ? t.warn : t.t1 }]} numberOfLines={1}>
              {c.estado}
            </Text>
          </View>
          {c.encendido ? (
            /* la fecha va entera («el sábado 19 de diciembre»): si no cabe, salta de línea */
            <Text style={[F.nota, { color: t.t2 }]} numberOfLines={2}>
              {c.encendido}
            </Text>
          ) : null}
          {c.version || demo ? (
            <Text style={[F.nota, { color: t.t2 }]} numberOfLines={1}>
              {[c.version, demo ? "Datos de demostración" : null].filter(Boolean).join(" · ")}
            </Text>
          ) : null}
        </View>
        <Icono n="chev" size={16} color={mal ? t.warn : t.t2} />
      </Pulsable>
    </Tarjeta>
  );
}

type FasePrueba = { fase: "reposo" } | { fase: "probando"; intento: number } | { fase: "hecho"; ok: boolean; texto: string };

const INTENTOS = 3;

/** «Probar conexión»: 3 veces `GET /salud`, una tras otra, y la mediana en palabras. */
function ProbarConexion({ demo }: { demo: boolean }) {
  const t = useTema();
  const cliente = useClienteReal();
  const [fase, setFase] = useState<FasePrueba>({ fase: "reposo" });
  const reloj = () => globalThis.performance?.now() ?? Date.now();
  const probar = async () => {
    const muestras: (number | null)[] = [];
    for (let i = 0; i < INTENTOS; i++) {
      setFase({ fase: "probando", intento: i + 1 });
      if (!cliente) {
        muestras.push(null);
        continue;
      }
      const t0 = reloj();
      try {
        await cliente.salud();
        muestras.push(reloj() - t0);
      } catch {
        muestras.push(null);
      }
    }
    setFase({ fase: "hecho", ...textoLatencia(muestras) });
  };
  if (demo) return <Text style={[F.p14, { color: t.t2 }]}>«Probar conexión» no va con los datos de demostración.</Text>;
  return (
    <>
      <Boton tipo="pri" icono="wifi" disabled={fase.fase === "probando"} onPress={() => void probar()}>
        {fase.fase === "probando" ? `Probando… ${fase.intento} de ${INTENTOS}` : "Probar conexión"}
      </Boton>
      {fase.fase === "hecho" ? (
        <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
          <Icono n={fase.ok ? "ok" : "alert"} size={16} color={fase.ok ? t.acc : t.warn} />
          <Text style={[F.p14, { color: fase.ok ? t.t1 : t.warn, flex: 1 }]}>{fase.texto}</Text>
        </View>
      ) : null}
    </>
  );
}

function DatoFicha({ titulo, valor, primero }: { titulo: string; valor: string; primero?: boolean }) {
  const t = useTema();
  return (
    <View>
      {primero ? null : <Sep izq={16} />}
      <View accessible accessibilityLabel={`${titulo}: ${valor}`} style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingHorizontal: 16, minHeight: 50 }}>
        <Text style={[F.apoyo, { color: t.t2 }]}>{titulo}</Text>
        <Text selectable style={[F.apoyo, { color: t.t1, flex: 1, textAlign: "right" }]} numberOfLines={2}>
          {valor}
        </Text>
      </View>
    </View>
  );
}

function FichaOrdenador({ c, demo, alCerrar }: { c: TarjetaOrdenador | null; demo: boolean; alCerrar: () => void }) {
  const t = useTema();
  const datos = c
    ? ([
        ["Máquina", c.nombre],
        ["Dirección", c.direccion],
        ["Encendido", c.encendido?.replace(/^Encendido desde /, "Desde ")],
        ["Versión", c.version?.replace(/^Versión /, "")],
      ].filter(([, v]) => !!v) as [string, string][])
    : [];
  return (
    <HojaConexion fila={c ? { marca: { tipo: "ilus", n: "portatil" }, titulo: c.titulo, estado: c.estado, aviso: c.fase !== "conectado", lineas: [] } : null} alCerrar={alCerrar}>
      {datos.length ? (
        <Lista>
          {datos.map(([k, v], i) => (
            <DatoFicha key={k} titulo={k} valor={v} primero={!i} />
          ))}
        </Lista>
      ) : null}
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4 }]}>Este iPhone habla con tu ordenador por Tailscale. Fuera de tu red de Tailscale no llega.</Text>
      <ProbarConexion demo={demo} />
    </HojaConexion>
  );
}

function SeguridadAprobaciones() {
  const t = useTema();
  const [activo, poner] = useState(true);
  const [ocupado, bloquear] = useState(true);
  useEffect(() => {
    void protegida().then(poner).catch(() => {}).finally(() => bloquear(false));
  }, []);
  const cambiar = async (v: boolean) => {
    if (ocupado) return;
    bloquear(true);
    try { if (await cambiarProteccion(v)) poner(v); }
    catch { Alert.alert("No se pudo cambiar la protección del iPhone"); }
    finally { bloquear(false); }
  };
  return <>
    <SeccionH>Aprobaciones</SeccionH>
    <Lista><View style={{ padding: 16, gap: 8 }} pointerEvents={ocupado ? "none" : "auto"}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
        <Text style={[F.fila, { flex: 1, color: t.t1 }]}>Pedir Face ID al aprobar</Text>
        <Interruptor label="Pedir Face ID al aprobar" on={activo} onChange={cambiar} />
      </View>
      <Text style={[F.nota, { color: t.t2 }]}>Para envíos, borrados y otras acciones irreversibles. Puedes usar el código del iPhone. Siempre tendrás que confirmar cada acción.</Text>
    </View></Lista>
  </>;
}

/**
 * «Silenciar todo hasta…» (sustituye a la pantalla de Avisos). En tu ordenador si tiene
 * `/api/silencio`; si no, en el teléfono. Lo que cambie la secre llega por el SSE (`cambio`).
 */
function useSilencio(demo: boolean) {
  const cliente = useClienteReal();
  const [hasta, setHasta] = useState<string | null>(null);
  const [enCaja, setEnCaja] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => alCambiarCaja((que) => que === "silencio" && setVersion((v) => v + 1)), []);
  useEffect(() => {
    let vivo = true;
    void (async () => {
      const local = leerSilencioLocal(await AsyncStorage.getItem(CLAVE_SILENCIO).catch(() => null));
      if (vivo) setHasta(local);
      if (demo || !cliente) return;
      try {
        const r = await cliente.silencio();
        if (!vivo) return;
        setEnCaja(true);
        setHasta(r.hasta);
      } catch {
        // un ordenador sin `/api/silencio`: lo del teléfono
      }
    })();
    return () => {
      vivo = false;
    };
  }, [demo, cliente, version]);
  const poner = useCallback(
    (d: Date | null) => {
      const iso = d ? d.toISOString() : null;
      const antes = hasta;
      setHasta(iso);
      if (iso) AsyncStorage.setItem(CLAVE_SILENCIO, iso).catch(() => {});
      else AsyncStorage.removeItem(CLAVE_SILENCIO).catch(() => {});
      if (enCaja && cliente)
        cliente.guardarSilencio(iso).catch(() => {
          setHasta(antes);
          Alert.alert("No he podido cambiarlo", "Revisa la conexión con tu ordenador y vuelve a probar.");
        });
    },
    [hasta, enCaja, cliente],
  );
  return { hasta, poner };
}

/** Configuración va en gris en claro: todo son tarjetas (`FONDO_PANTALLA`). */
export function ConfiguracionPantalla() {
  return (
    <TemaLocal tema={useTemaPantalla("configuracion")}>
      <ConfiguracionContenido />
    </TemaLocal>
  );
}

function ConfiguracionContenido() {
  const t = useTema();
  const nav = useNav();
  const { demo } = useModo();
  const { sesion } = useSesion();
  const { instancia } = useInstancia();
  const conexiones = useConexiones().datos;
  const desemparejar = useDesemparejar();
  const [saliendo, setSaliendo] = useState(false);
  const silencio = useSilencio(demo);
  const ahora = new Date();
  const vigente = silencioVigente(silencio.hasta, ahora);
  const elegirSilencio = () => {
    const ops = opcionesSilencio(new Date());
    const quitar = vigente ? ["Quitar el silencio"] : [];
    ActionSheetIOS.showActionSheetWithOptions(
      {
        title: "Silenciar todo hasta…",
        message: "Ningún aviso suena ni vibra; todo sigue llegando a la Bandeja. Lo crítico, como una entrega que cierra en menos de una hora, sí suena.",
        options: [...quitar, ...ops.map((o) => o.texto), "Cancelar"],
        cancelButtonIndex: quitar.length + ops.length,
        destructiveButtonIndex: quitar.length ? 0 : undefined,
      },
      (i) => {
        if (quitar.length && i === 0) return silencio.poner(null);
        const o = ops[i - quitar.length];
        if (o) silencio.poner(o.hasta);
      },
    );
  };

  const { linea } = useInstancia();
  const fase = useFaseTarjeta(linea, !demo);
  const estadoOrdenador = useEstadoOrdenador(demo);
  const act = useActualizacion(demo);
  // «Informar de un fallo»: cuántos borradores hay; sin `/api/issues` (ordenador viejo), sin fila
  const clienteInformes = useClienteReal();
  const [informes, setInformes] = useState<number | null | "no">(demo ? 1 : null);
  useEffect(() => {
    if (demo || !clienteInformes) return;
    let vivo = true;
    clienteInformes
      .informes()
      .then((r) => vivo && setInformes(leerInformes(r).borradores.filter((b) => b.estado === "borrador").length))
      .catch((e) => vivo && setInformes(e instanceof Servidor && e.estado === 404 ? "no" : null));
    return () => {
      vivo = false;
    };
  }, [demo, clienteInformes]);
  const [ficha, setFicha] = useState(false);
  const tarjeta = demo
    ? tarjetaOrdenador({ maquina: MAQUINA_DEMO, dueno: DUENO_DEMO, fase: "conectado", url: ORDENADOR_DEMO.enlace, ahora: new Date() })
    : tarjetaOrdenador({ maquina: instancia?.maquina, dueno: instancia?.dueno ?? sesion?.instancia?.dueno, fase, url: sesion?.url, ahora: new Date() });
  const secciones = seccionesConfig({
    demo,
    porArreglar: demo ? 1 : conexionesPorArreglar(conexiones),
    versionApp: versionDeLaApp(),
    silencio: textoSilencio(vigente, ahora),
    actualizar: act.existe ? subFilaActualizar(act.estado) : null,
    informes: informes === "no" ? null : subFilaInformes(informes),
  });

  const confirmarDesemparejar = () =>
    Alert.alert(
      "¿Desemparejar este iPhone?",
      `Dejará de hablar con ${NOMBRE} y se borrará lo guardado aquí. En tu ordenador no se borra nada. Para volver, tendrás que emparejarlo otra vez.`,
      [
        { text: "Cancelar", style: "cancel" },
        {
          text: "Desemparejar",
          style: "destructive",
          onPress: () => {
            setSaliendo(true);
            // al olvidar la sesión, la puerta de `App` pinta la bienvenida o Emparejar
            desemparejar().catch(() => setSaliendo(false));
          },
        },
      ],
    );

  const abrir: Record<AccionConfig, () => void> = {
    conexiones: () => nav.navigate("Conexiones"),
    silencio: elegirSilencio,
    actualizar: () => nav.navigate("Actualizar"),
    informes: () => nav.navigate("Informes"),
    dispositivos: () => nav.navigate("Dispositivos"),
    desemparejar: confirmarDesemparejar,
    apariencia: () => nav.navigate("Apariencia"),
    bienvenida: () => nav.navigate("Bienvenida"),
  };

  return (
    <PaginaEmpujada>
      <Titulo>Configuración</Titulo>
      <TarjetaOrdenadorVista c={tarjeta} demo={demo} onPress={() => setFicha(true)} />
      {/* §5: lo de dentro, solo si el ordenador contesta (si no, ya lo dice la tarjeta) */}
      {demo || fase === "conectado" ? <EstadoOrdenadorVista e={estadoOrdenador} ahora={ahora} porArreglar={demo ? 1 : conexionesPorArreglar(conexiones)} /> : null}
      <FichaOrdenador c={ficha ? tarjeta : null} demo={demo} alCerrar={() => setFicha(false)} />
      {!demo && sesion ? <SeguridadAprobaciones /> : null}
      {secciones.map((s) => (
        <View key={s.id}>
          <SeccionH>{s.titulo}</SeccionH>
          <Lista>
            {s.filas.map((f, i) => (
                <View key={f.id}>
                  {i ? <Sep /> : null}
                  <FilaVista
                    fila={f}
                    onPress={f.accion && !(f.accion === "desemparejar" && saliendo) ? abrir[f.accion] : undefined}
                    // pulsación larga en la versión: «Datos de demostración» (antes, en el título de Apariencia)
                    onLongPress={f.id === "version" ? () => nav.navigate("Demo") : undefined}
                  />
                </View>
              ))}
          </Lista>
        </View>
      ))}
      {saliendo ? (
        <View style={{ flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center", marginTop: 16 }}>
          <ActivityIndicator color={t.t2} />
          <Text style={[F.apoyo, { color: t.t2 }]}>Desemparejando…</Text>
        </View>
      ) : null}
    </PaginaEmpujada>
  );
}

/* ---------- dispositivos emparejados: la lista real, con «Quitar» ---------- */

function FilaDispositivoVista({ fila, alQuitar }: { fila: FilaDispositivo; alQuitar: () => void }) {
  const t = useTema();
  return (
    <View
      accessible={!fila.quitable}
      accessibilityLabel={`${fila.titulo}: ${fila.sub}`}
      style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 10, paddingHorizontal: 14, minHeight: 60 }}
    >
      <Baldosa n="movil" />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.fila, { color: t.t1 }]} numberOfLines={1}>
          {fila.titulo}
        </Text>
        <Text style={[F.p14, { color: t.t2 }]} numberOfLines={1}>
          {fila.sub}
        </Text>
      </View>
      {fila.este ? <Icono n="ok" size={18} color={t.acc} /> : null}
      {fila.quitable ? (
        <Boton tipo="peligro" pequeno onPress={alQuitar} label={`Quitar ${fila.titulo}`}>
          Quitar
        </Boton>
      ) : null}
    </View>
  );
}

function confirmarQuitar(nombre: string, quitar: () => void) {
  Alert.alert(`¿Quitar «${nombre}»?`, `Dejará de hablar con ${NOMBRE}. Para volver, tendrá que emparejarse otra vez.`, [
    { text: "Cancelar", style: "cancel" },
    { text: "Quitar", style: "destructive", onPress: quitar },
  ]);
}

function ListaDispositivos({ filas, alQuitar }: { filas: FilaDispositivo[]; alQuitar: (f: FilaDispositivo) => void }) {
  const t = useTema();
  return (
    <>
      <Lista>
        {filas.map((f, i) => (
          <View key={f.id}>
            {i ? <Sep /> : null}
            <FilaDispositivoVista fila={f} alQuitar={() => confirmarQuitar(f.titulo, () => alQuitar(f))} />
          </View>
        ))}
      </Lista>
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 8 }]}>
        Para quitar este iPhone, usa «Desemparejar este iPhone» en Configuración.
      </Text>
    </>
  );
}

function DispositivosReales() {
  const t = useTema();
  const d = useDispositivos();
  const filas = d.datos ? filasDispositivos(d.datos, new Date()) : null;
  if (!filas && d.cargando)
    return (
      <View style={{ paddingTop: 40, alignItems: "center" }}>
        <ActivityIndicator color={t.t2} />
      </View>
    );
  if (!filas)
    return (
      <Vacio ilus="desconectado" titulo="No veo tus dispositivos" texto={d.error ?? "Tu máquina no contesta"}>
        <Boton tipo="sec" pequeno icono="retry" onPress={() => void d.recargar()}>
          Reintentar
        </Boton>
      </Vacio>
    );
  return (
    <ListaDispositivos
      filas={filas}
      alQuitar={(f) =>
        d.quitar(f.id).catch((e) => Alert.alert("No se ha podido quitar", `${textoDeError(e)}. Prueba otra vez.`))
      }
    />
  );
}

function DispositivosDemo() {
  const [lista, setLista] = useState(DISPOSITIVOS_DEMO);
  return <ListaDispositivos filas={filasDispositivos(lista, new Date())} alQuitar={(f) => setLista((l) => l.filter((x) => x.id !== f.id))} />;
}

export function DispositivosPantalla() {
  const { demo } = useModo();
  const d = demo ? null : <DispositivosReales />;
  return (
    <PaginaEmpujada>
      <Titulo>Dispositivos emparejados</Titulo>
      {d ?? <DispositivosDemo />}
    </PaginaEmpujada>
  );
}
