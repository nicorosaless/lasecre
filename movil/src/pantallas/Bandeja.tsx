/**
 * Bandeja v4 (martes 22 de diciembre de 2026: «hay que rehacerla entera»).
 *
 * - Arriba, «Te toca»: lo que espera algo de ti, en una tarjeta. Si no hay nada, lo dice.
 * - Debajo, lo demás por días, en filas sin caja: quién, cuándo y de qué va, entero.
 * - Lo que se repite de un mismo sitio es un montón: una fila que se abre aparte (`bandeja/Monton`).
 * - Buscar y filtrar, en dos botones junto al título; los orígenes, en una fila de pastillas.
 * - Deslizar cierra; mantener pulsado enseña lo demás; tocar abre la hoja (`AvisoHoja`).
 *
 * La lógica es pura (`estado/bandejaVista.ts`, `estado/busqueda.ts`); aquí solo se pinta. Demo y
 * real pintan lo mismo: cambia de dónde salen los avisos (`useFuenteDemo` / `useFuenteReal`).
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { fetch as fetchExpo } from "expo/fetch";
import * as Haptics from "expo-haptics";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { ActivityIndicator, Alert, Pressable, ScrollView, Text, View, type ListRenderItem } from "react-native";
import Animated, { Easing, LinearTransition } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { preguntarBandeja, type FetchPost } from "../api/preguntar";
import type { AccionAviso, AvisoApi, PlazoApi } from "../api/tipos";
import { avisosDemo, plazosDemo, respuestaDemo } from "../datos/bandejaDemo";
import { accionesAviso, etiquetaAccion, principalAviso, textoHecho, textoVarios } from "../estado/bandeja";
import {
  CLAVE_PASTILLAS,
  elementoDeAviso,
  esNuevo,
  filtrar,
  leerPastillas,
  mismaSeleccion,
  montonPorClave,
  nuevaPastilla,
  pastillasVisibles,
  SIN_FILTRO,
  vacia,
  vistaBandeja,
  type ChipPastilla,
  type Elemento,
  type FilaBandeja,
  type Pastilla,
  type Seleccion,
} from "../estado/bandejaVista";
import { alCambioApp, alDeshecho } from "../estado/cambiosApp";
import { useDemo } from "../estado/demo";
import { useModo } from "../estado/modo";
import { useAccionesPestana, usePestana } from "../estado/pestana";
import { useAvisos, useClienteReal, usePlazos } from "../estado/real";
import { useVisto } from "../estado/visto";
import { TemaLocal, useTema, useTemaPantalla } from "../tema/apariencia";
import { CROMO, R, SOMBRA, type Tema } from "../tema/tokens";
import { useAviso } from "../ui/aviso";
import { Pulsable, Sep, toque, Vacio, VeloAbajo } from "../ui/base";
import { Icono, type NombreIcono } from "../ui/Icono";
import { useMenu, type VistaRef } from "../ui/menu";
import { SecreFija } from "../ui/Secre";
import { HojaAviso, ICONO_ACCION, useAccionesAviso, useCerrarVarios } from "./AvisoHoja";
import { Busqueda, type Preguntar } from "./bandeja/Buscar";
import { Filtros } from "./bandeja/Filtros";
import { MontonAbierto } from "./bandeja/Monton";
import { CabeceraSeccion, FilaAviso, FilaMonton, LADO } from "./bandeja/piezas";
import { useTirarParaRecargar } from "./comun";

type Avisar = (texto: string, deshacer?: () => void) => void;
type Actuar = (a: AvisoApi, x: AccionAviso | "naru" | "web") => Promise<void>;

/** De dónde salen los avisos y qué se hace con ellos. Demo y real dan lo mismo. */
type Fuente = {
  avisos: AvisoApi[] | null;
  plazos: PlazoApi[];
  cargando: boolean;
  error: string | null;
  recargar?: () => Promise<void>;
  ahora: Date;
  actuar: Actuar;
  /** Cierra un montón entero, con un solo «Deshacer». */
  cerrarVarios: (as: AvisoApi[]) => Promise<void>;
  leer: (id: string) => void;
  preguntar: Preguntar;
};

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
/** Cuántas de «Te toca» salen sin pedir más. */
const TE_TOCA = 4;
/** Lo que se recoloca al cerrar algo: corto y sin muelle. */
const RECOLOCA = LinearTransition.duration(200).easing(Easing.out(Easing.quad));

/* ---------- cabecera ---------- */

function BotonTitulo({ n, label, activo, onPress }: { n: NombreIcono; label: string; activo?: boolean; onPress: () => void }) {
  const t = useTema();
  return (
    <Pulsable onPress={onPress} label={label} radio={22} selected={activo} style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: activo ? t.btn1 : t.chip, alignItems: "center", justifyContent: "center" }}>
      <Icono n={n} size={21} color={activo ? t.btn1T : t.t1} />
    </Pulsable>
  );
}

function Pastillas({ chips, activa, hayOtro, alElegir, alQuitar }: { chips: ChipPastilla[]; activa: string | null; hayOtro: boolean; alElegir: (c: ChipPastilla | null) => void; alQuitar: (id: string) => void }) {
  const t = useTema();
  const una = (clave: string, nombre: string, on: boolean, tocar: () => void, mantener?: () => void) => (
    <Pressable
      key={clave}
      accessibilityRole="button"
      accessibilityState={{ selected: on }}
      accessibilityHint={mantener ? "Mantén pulsado para quitarlo." : undefined}
      onPress={() => {
        if (on) return;
        toque();
        tocar();
      }}
      onLongPress={mantener}
      hitSlop={{ top: 4, bottom: 4 }}
      style={{ height: 38, paddingHorizontal: 15, borderRadius: 19, justifyContent: "center", backgroundColor: on ? t.btn1 : t.chip }}
    >
      <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: on ? t.btn1T : t.t1 }}>{nombre}</Text>
    </Pressable>
  );
  if (!chips.length) return null;
  return (
    <ScrollView horizontal accessibilityLabel="Filtros rápidos" showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingHorizontal: 20 }}>
      {una("todo", "Todo", !activa && !hayOtro, () => alElegir(null))}
      {chips.map((c) => una(c.id, c.nombre, activa === c.id, () => alElegir(c), c.propia ? () => alQuitar(c.id) : undefined))}
    </ScrollView>
  );
}

/* ---------- «Te toca» ---------- */

type AlMenu = (e: Elemento, ancla: React.RefObject<VistaRef | null>) => void;

function TeToca({ es, visto, ahora, alAbrir, alCerrar, alMenu }: { es: Elemento[]; visto: number; ahora: Date; alAbrir: (e: Elemento) => void; alCerrar: (e: Elemento) => void; alMenu: AlMenu }) {
  const t = useTema();
  const [todo, setTodo] = useState(false);
  const ver = todo ? es : es.slice(0, TE_TOCA);
  const quedan = es.length - ver.length;
  if (!es.length)
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, paddingTop: 20 }}>
        <View style={{ width: LADO, height: LADO, alignItems: "center", justifyContent: "center" }}>
          <SecreFija pose="reposo" size={36} />
        </View>
        <Text style={{ flex: 1, fontSize: 16, lineHeight: 21, color: t.t2 }}>Ahora mismo no te toca nada.</Text>
      </View>
    );
  return (
    <>
      <CabeceraSeccion titulo="Te toca" arriba={20} />
      <View style={[{ marginHorizontal: 16, borderRadius: R.tarjeta, borderCurve: "continuous", backgroundColor: t.card }, t.cardShadow ? SOMBRA.e1 : null]}>
        <View style={{ borderRadius: R.tarjeta, overflow: "hidden" }}>
          {ver.map((e, i) => (
            <Animated.View key={e.id} layout={RECOLOCA}>
              {i ? <Sep izq={16 + LADO + 12} /> : null}
              <FilaAviso e={e} destacada nuevo={esNuevo(e.aviso, visto)} fondo={t.card} margen={16} ahora={ahora} alAbrir={alAbrir} alCerrar={alCerrar} alMenu={alMenu} />
            </Animated.View>
          ))}
          {quedan > 0 || (todo && es.length > TE_TOCA) ? (
            <>
              <Sep izq={16 + LADO + 12} />
              <Pressable
                accessibilityRole="button"
                onPress={() => {
                  toque();
                  setTodo((x) => !x);
                }}
                style={({ pressed }) => ({ minHeight: 48, justifyContent: "center", paddingLeft: 16 + LADO + 12, backgroundColor: pressed ? t.sep : "transparent" })}
              >
                <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t2 }}>{todo ? "Ver menos" : `Ver ${quedan} más`}</Text>
              </Pressable>
            </>
          ) : null}
        </View>
      </View>
    </>
  );
}

/* ---------- la pantalla ---------- */

function usePastillasPropias(): [Pastilla[], (p: Pastilla[]) => void] {
  const [propias, setPropias] = useState<Pastilla[]>([]);
  useEffect(() => {
    AsyncStorage.getItem(CLAVE_PASTILLAS)
      .then((v) => setPropias(leerPastillas(v)))
      .catch(() => {});
  }, []);
  const guardar = useCallback((p: Pastilla[]) => {
    setPropias(p);
    AsyncStorage.setItem(CLAVE_PASTILLAS, JSON.stringify(p)).catch(() => {});
  }, []);
  return [propias, guardar];
}

type Item = { k: string; titulo: string } | { k: string; fila: FilaBandeja } | { k: string; mas: number };

function BandejaV4({ f, toast, avisar }: { f: Fuente; toast: ReactNode; avisar: Avisar }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const menu = useMenu();
  const visto = useVisto();
  const { avisoPush } = usePestana();
  const { setPestana, setAvisoPush } = useAccionesPestana();
  const [sel, setSel] = useState<Seleccion>(SIN_FILTRO);
  const [todoAntes, setTodoAntes] = useState(false);
  const [buscando, setBuscando] = useState(false);
  const [filtrosAbiertos, setFiltrosAbiertos] = useState(false);
  const [abierto, setAbierto] = useState<string | null>(null);
  const [clave, setClave] = useState<string | null>(null);
  const [propias, setPropias] = usePastillasPropias();

  useEffect(() => {
    if (!avisoPush) return;
    void f.recargar?.();
    setAbierto(avisoPush);
    setAvisoPush(null);
  }, [avisoPush, f, setAvisoPush]);

  const elementos = useMemo(() => (f.avisos ?? []).map((a) => elementoDeAviso(a, f.ahora)), [f.avisos, f.ahora]);
  const filtrando = !vacia(sel);
  const filtrados = useMemo(() => filtrar(elementos, sel, f.ahora), [elementos, sel, f.ahora]);
  const v = useMemo(() => vistaBandeja(filtrados, f.ahora, { sinAgrupar: filtrando, todoAntes }), [filtrados, f.ahora, filtrando, todoAntes]);
  const chips = useMemo(() => pastillasVisibles(elementos, propias, f.ahora), [elementos, propias, f.ahora]);
  const activa = chips.find((c) => mismaSeleccion(c.sel, sel))?.id ?? null;
  const monton = useMemo(() => montonPorClave(elementos, clave, f.ahora), [elementos, clave, f.ahora]);

  const items = useMemo<Item[]>(
    () => [
      ...v.secciones.flatMap((s): Item[] => [{ k: `s:${s.titulo}`, titulo: s.titulo }, ...s.filas.map((fila) => ({ k: fila.clave, fila }))]),
      ...(v.antes ? [{ k: "mas", mas: v.antes }] : []),
    ],
    [v],
  );

  const { leer, actuar } = f;
  const abrir = useCallback(
    (e: Elemento) => {
      toque();
      setAbierto(e.id);
      if (!e.leido) leer(e.id);
    },
    [leer],
  );
  const cerrar = useCallback((e: Elemento) => void actuar(e.aviso, principalAviso(e.aviso) ?? "archivar"), [actuar]);
  const abrirMenu = useCallback<AlMenu>(
    (e, ancla) => {
      const xs = accionesAviso(e.aviso);
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
      menu(ancla, [{ label: "Pásaselo a la secre", icono: "chat" }, ...xs.map((x) => ({ label: etiquetaAccion(x, e.aviso), icono: ICONO_ACCION[x] }))], (i) => void actuar(e.aviso, i ? xs[i - 1]! : "naru"));
    },
    [menu, actuar],
  );
  const quitarPropia = (id: string) => {
    const p = propias.find((x) => x.id === id);
    if (!p) return;
    Alert.alert(`Quitar «${p.nombre}»`, "El filtro desaparece; los avisos se quedan como están.", [
      { text: "Cancelar", style: "cancel" },
      {
        text: "Quitar",
        style: "destructive",
        onPress: () => {
          setPropias(propias.filter((x) => x.id !== id));
          if (mismaSeleccion(p.sel, sel)) setSel(SIN_FILTRO);
          avisar(`He quitado «${p.nombre}».`, () => setPropias(propias));
        },
      },
    ]);
  };

  const pintar = useCallback<ListRenderItem<Item>>(
    ({ item, index }) => {
      if ("titulo" in item) return <CabeceraSeccion titulo={item.titulo} arriba={index ? 24 : filtrando ? 20 : 28} />;
      if ("mas" in item)
        return (
          <Pressable
            accessibilityRole="button"
            onPress={() => {
              toque();
              setTodoAntes(true);
            }}
            style={({ pressed }) => ({ minHeight: 48, justifyContent: "center", paddingLeft: 20 + LADO + 12, backgroundColor: pressed ? t.sep : "transparent" })}
          >
            <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t2 }}>{`Ver ${item.mas} más`}</Text>
          </Pressable>
        );
      const fila = item.fila;
      if (fila.tipo === "monton") return <FilaMonton m={fila.m} nuevos={fila.m.elementos.filter((e) => esNuevo(e.aviso, visto)).length} ahora={f.ahora} alAbrir={setClave} />;
      return <FilaAviso e={fila.e} nuevo={esNuevo(fila.e.aviso, visto)} fondo={t.bg} ahora={f.ahora} alAbrir={abrir} alCerrar={cerrar} alMenu={abrirMenu} />;
    },
    [t, filtrando, visto, f.ahora, abrir, cerrar, abrirMenu],
  );

  const refresco = useTirarParaRecargar(f.recargar, ins.top + CROMO.cabecera);
  const hayAlgo = v.teToca.length > 0 || items.length > 0;
  const cabecera = (
    <>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 10, paddingLeft: 20, paddingRight: 16, marginBottom: 14 }}>
        <Text accessibilityRole="header" style={{ flex: 1, fontSize: 34, lineHeight: 41, fontWeight: "600", color: t.t1 }}>
          Bandeja
        </Text>
        <BotonTitulo n="search" label="Buscar o preguntar a la secre" onPress={() => setBuscando(true)} />
        <BotonTitulo n="filtros" label={filtrando && !activa ? "Filtrar, hay filtros puestos" : "Filtrar"} activo={filtrando && !activa} onPress={() => setFiltrosAbiertos(true)} />
      </View>
      <Pastillas chips={chips} activa={activa} hayOtro={filtrando} alElegir={(c) => setSel(c ? c.sel : SIN_FILTRO)} alQuitar={quitarPropia} />
      {f.error ? (
        <View accessibilityLiveRegion="polite" style={{ marginHorizontal: 16, marginTop: 16, paddingLeft: 16, paddingRight: 8, minHeight: 52, borderRadius: R.tarjeta, backgroundColor: t.card, flexDirection: "row", alignItems: "center", gap: 10 }}>
          <Icono n="cloudoff" size={18} color={t.hot} />
          <Text style={{ flex: 1, fontSize: 15, lineHeight: 20, color: t.t1, paddingVertical: 10 }}>{f.error}</Text>
          {f.recargar ? (
            <Pressable accessibilityRole="button" onPress={() => void f.recargar?.()} style={{ minHeight: 44, paddingHorizontal: 8, justifyContent: "center" }}>
              <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "600", color: t.t1 }}>Reintentar</Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
      {!f.avisos && f.cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 40 }} /> : null}
      {f.avisos && !filtrando && hayAlgo ? <TeToca es={v.teToca} visto={visto} ahora={f.ahora} alAbrir={abrir} alCerrar={cerrar} alMenu={abrirMenu} /> : null}
    </>
  );
  const hoja = <HojaAviso a={(f.avisos ?? []).find((a) => a.id === abierto) ?? null} alCerrar={() => setAbierto(null)} actuar={f.actuar} />;
  const encima = buscando || !!monton;

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Animated.FlatList
        // al filtrar, la lista cambia de golpe y empieza arriba
        key={JSON.stringify(sel)}
        data={items}
        keyExtractor={(i) => i.k}
        renderItem={pintar}
        itemLayoutAnimation={RECOLOCA}
        ListHeaderComponent={cabecera}
        ListEmptyComponent={
          f.avisos && !hayAlgo ? (
            filtrando ? <Vacio ilus="lupa" titulo="Nada con este filtro" texto="Prueba con otro o vuelve a «Todo»." /> : <Vacio ilus="al-dia" titulo="Estás al día" texto="Cuando llegue algo, lo verás aquí." />
          ) : undefined
        }
        refreshControl={refresco}
        showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingTop: ins.top + CROMO.cabecera + 4, paddingBottom: 140 }}
        initialNumToRender={12}
        windowSize={7}
      />
      <VeloAbajo alto={112} opaco={CROMO.tabsAbajo} />

      {buscando ? <Busqueda visible alCerrar={() => setBuscando(false)} elementos={elementos} plazos={f.plazos} ahora={f.ahora} abrir={abrir} abrirPlazo={() => setPestana("plazos")} preguntar={f.preguntar} hoja={hoja} /> : null}
      <MontonAbierto
        m={monton}
        ahora={f.ahora}
        visto={visto}
        alSalir={() => setClave(null)}
        alAbrir={abrir}
        alCerrar={cerrar}
        alCerrarTodo={(as) => {
          setClave(null);
          void f.cerrarVarios(as);
        }}
        hoja={monton ? hoja : null}
        toast={monton ? toast : null}
      />
      <Filtros
        visible={filtrosAbiertos}
        elementos={elementos}
        ahora={f.ahora}
        inicial={sel}
        alAplicar={setSel}
        alGuardar={(s) => {
          const p = nuevaPastilla(s, propias);
          setPropias([...propias, p]);
          setSel(s);
          Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
          avisar(`Filtro «${p.nombre}» guardado.`, () => {
            setPropias(propias);
            setSel(SIN_FILTRO);
          });
        }}
        alCerrar={() => setFiltrosAbiertos(false)}
      />
      {encima ? null : hoja}
      {monton ? null : toast}
    </View>
  );
}

/* ---------- de dónde salen los avisos ---------- */

function poner(set: (f: (s: ReadonlySet<string>) => ReadonlySet<string>) => void, id: string, on: boolean) {
  set((s) => {
    const n = new Set(s);
    if (on) n.add(id);
    else n.delete(id);
    return n;
  });
}

function useFuenteDemo(avisar: Avisar): Fuente {
  const { setPestana } = useAccionesPestana();
  const { vacios } = useDemo();
  const ahora = useMemo(() => new Date(), []);
  const base = useMemo(() => avisosDemo(ahora), [ahora]);
  const plazos = useMemo(() => plazosDemo(ahora), [ahora]);
  const [hechos, setHechos] = useState<ReadonlySet<string>>(new Set());
  const [leidos, setLeidos] = useState<ReadonlySet<string>>(new Set());
  const vacio = vacios.has("bandeja");
  // «La secre cambia algo» (pantalla Demo): sube «Bits semanales» a Para ti; «Deshacer» lo baja
  const [subidos, setSubidos] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const ids = new Map<string, string>();
    const a = alCambioApp((c) => {
      if (!c.id.startsWith("demo-subir")) return;
      ids.set(c.id, "d-bits");
      poner(setSubidos, "d-bits", true);
    });
    const b = alDeshecho((id) => {
      const av = ids.get(id);
      if (av) poner(setSubidos, av, false);
    });
    return () => {
      a();
      b();
    };
  }, []);
  const avisos = useMemo(
    () =>
      vacio
        ? []
        : base.map((a) => ({
            ...a,
            resuelto: a.resuelto || hechos.has(a.id),
            leido: a.leido !== false || leidos.has(a.id),
            ...(subidos.has(a.id) ? { importante: true, motivo: "Me lo pediste tú" } : null),
          })),
    [base, hechos, leidos, vacio, subidos],
  );
  const actuar = useCallback<Actuar>(
    async (a, x) => {
      if (x === "naru" || x === "responder") {
        setPestana("chat");
        return;
      }
      if (x === "abrir" || x === "web") {
        avisar("En la demo no se abre el original.");
        return;
      }
      if (x === "silenciar") {
        avisar(textoHecho("silenciar"), () => {});
        return;
      }
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      poner(setHechos, a.id, true);
      avisar(textoHecho(x), () => poner(setHechos, a.id, false));
    },
    [avisar, setPestana],
  );
  const cerrarVarios = useCallback(
    async (as: AvisoApi[]) => {
      const ids = as.map((a) => a.id);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      setHechos((s) => new Set([...s, ...ids]));
      avisar(textoVarios(ids.length), () => setHechos((s) => new Set([...s].filter((id) => !ids.includes(id)))));
    },
    [avisar],
  );
  const preguntar = useCallback<Preguntar>(
    (q, alEvento) => {
      const evs = respuestaDemo(q, ahora);
      let i = 0;
      let tm: ReturnType<typeof setTimeout> | null = null;
      const paso = () => {
        const ev = evs[i++];
        if (!ev) return;
        alEvento(ev);
        tm = setTimeout(paso, i === 1 ? 700 : 35);
      };
      tm = setTimeout(paso, 500);
      return () => {
        if (tm) clearTimeout(tm);
      };
    },
    [ahora],
  );
  return useMemo(
    () => ({ avisos, plazos, cargando: false, error: null, ahora, actuar, cerrarVarios, leer: (id: string) => poner(setLeidos, id, true), preguntar }),
    [avisos, plazos, ahora, actuar, cerrarVarios, preguntar],
  );
}

function useFuenteReal(avisar: Avisar): Fuente {
  const { datos, cargando, error, recargar } = useAvisos();
  const plazos = usePlazos();
  const cliente = useClienteReal();
  const actuar = useAccionesAviso(avisar);
  const cerrarVarios = useCerrarVarios(avisar);
  const [leidos, setLeidos] = useState<ReadonlySet<string>>(new Set());
  const [ahora, setAhora] = useState(() => new Date());
  useEffect(() => setAhora(new Date()), [datos]);
  const avisos = useMemo(() => (datos ? datos.map((a) => (leidos.has(a.id) ? { ...a, leido: true } : a)) : null), [datos, leidos]);
  const leer = useCallback(
    (id: string) => {
      setLeidos((s) => new Set(s).add(id));
      cliente?.marcarLeido(id, uid()).catch(() => {});
    },
    [cliente],
  );
  const preguntar = useCallback<Preguntar>(
    (q, alEvento) => {
      const corte = new AbortController();
      if (!cliente) {
        alEvento({ tipo: "error", mensaje: "No hay conexión con tu ordenador." });
        return () => {};
      }
      preguntarBandeja({ url: cliente.url, token: cliente.token, pregunta: q, uid: uid(), fetch: fetchExpo as unknown as FetchPost, alEvento, senal: corte.signal }).catch(() => {
        if (corte.signal.aborted) return;
        alEvento({ tipo: "error", mensaje: "No he podido preguntar. Revisa la conexión y vuelve a probar." });
      });
      return () => corte.abort();
    },
    [cliente],
  );
  return useMemo(
    () => ({ avisos, plazos: plazos.datos ?? [], cargando, error, recargar, ahora, actuar, cerrarVarios, leer, preguntar }),
    [avisos, plazos.datos, cargando, error, recargar, ahora, actuar, cerrarVarios, leer, preguntar],
  );
}

function BandejaDemo({ toast, avisar }: { toast: ReactNode; avisar: Avisar }) {
  return <BandejaV4 f={useFuenteDemo(avisar)} toast={toast} avisar={avisar} />;
}

function BandejaReal({ toast, avisar }: { toast: ReactNode; avisar: Avisar }) {
  return <BandejaV4 f={useFuenteReal(avisar)} toast={toast} avisar={avisar} />;
}

/** El tema de la Bandeja: en claro, fondo gris con tarjetas blancas (`FONDO_PANTALLA`). */
export function useTemaBandeja(): Tema {
  return useTemaPantalla("bandeja");
}

export function BandejaPantalla() {
  const { demo } = useModo();
  const tema = useTemaBandeja();
  const { version } = useDemo();
  return (
    <TemaLocal tema={tema}>
      <ConAviso>{(toast, avisar) => (demo ? <BandejaDemo key={`demo-${version}`} toast={toast} avisar={avisar} /> : <BandejaReal toast={toast} avisar={avisar} />)}</ConAviso>
    </TemaLocal>
  );
}

/** El aviso con «Deshacer» dentro del tema de la Bandeja. */
function ConAviso({ children }: { children: (toast: ReactNode, avisar: Avisar) => ReactNode }) {
  const [toast, avisar] = useAviso(CROMO.compositorAbajo);
  return <>{children(toast, avisar)}</>;
}
