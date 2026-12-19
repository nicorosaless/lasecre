import type { VistaRef } from "../ui/menu";
import * as Clipboard from "expo-clipboard";
import Constants, { ExecutionEnvironment } from "expo-constants";
import * as WebBrowser from "expo-web-browser";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ActivityIndicator, Linking, Modal, Pressable, ScrollView, Text, TextInput, View } from "react-native";

import { CONEXIONES, NOMBRE } from "../datos/demo";
import { type Credencial, type Cuenta, type EstadoNavegador, type IdNavegador } from "../datos/navegador";
import { SinRed, Servidor } from "../api/errores";
import type { DisponibleApi } from "../api/tipos";
import {
  esperaCatalogo,
  esperarConectada,
  filasConexiones,
  filasDisponibles,
  juntarPaginas,
  promesasFicha,
  resultadoProbar,
  seccionesCatalogo,
  textoErrorConectar,
  trasVolver,
  urlVolver,
  type FaseConectar,
  type FilaConexion,
  type FilaDisponible,
  type Indicador,
  type Marca,
  type Probado,
} from "../estado/conexiones";
import { useDemo } from "../estado/demo";
import { useModo } from "../estado/modo";
import { useAccionesPestana } from "../estado/pestana";
import { textoDeError, useAccionesChatReal, useClienteReal, useConexiones } from "../estado/real";
import { useAccionesNavegador, useEstadoNavegador } from "../estado/navegador";
import { useNav, type Rutas } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Baldosa, Boton, Enlace, F, Ilus, Interruptor, Lista, Pulsable, SeccionH, Sep, Tarjeta, Titulo, Vacio, VeloPulsado } from "../ui/base";
import { Icono, type NombreIcono } from "../ui/Icono";
import { MarcaVista } from "../ui/Logo";
import { useMenu } from "../ui/menu";
import { PaginaEmpujada } from "./comun";

/*
 * Conexiones (R8): una sola página, secciones con el mismo patrón de fila que Bandeja y Plazos
 * (marca de 40 pt, título, una línea de estado en palabras, indicador a la derecha). Lo que te
 * necesita va primero y en el color de aviso. Tocar una fila abre su hoja.
 */

function haceTexto(ms: number): string {
  const h = Math.round(ms / 3600_000);
  if (h < 24) return `hace ${h} h`;
  return `hace ${Math.round(h / 24)} días`;
}

/** «En línea» o «Sin conexión desde las 18:40», derivado en el móvil. */
export function useEstadoOrdenador(): { texto: string; ok: boolean } {
  const n = useEstadoNavegador();
  if (n.activo && n.conexion.estado === "sin_conexion") {
    const d = new Date(n.conexion.desde);
    return { texto: `Sin conexión desde las ${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`, ok: false };
  }
  return { texto: "En línea", ok: true };
}

/* ---------- la fila y la hoja, para todos los apartados ---------- */

const INDICADOR: Record<Indicador, NombreIcono> = { accion: "alert", espera: "clock", ok: "ok" };

export type PropsFila = {
  marca: Marca;
  titulo: string;
  estado: string;
  /** en el color de aviso: te toca hacer algo */
  aviso?: boolean;
  /** el icono de la derecha; sin él, una flecha si la fila se puede tocar */
  indicador?: Indicador | "lock";
  onPress?: () => void;
};

export function FilaConexionVista({ marca, titulo, estado, aviso, indicador, onPress }: PropsFila) {
  const t = useTema();
  const icono: NombreIcono | null = indicador === "lock" ? "lock" : indicador ? INDICADOR[indicador] : onPress ? "chev" : null;
  const cuerpo = (
    <>
      <MarcaVista marca={marca} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.fila, { color: t.t1 }]} numberOfLines={1}>
          {titulo}
        </Text>
        <Text style={[F.p14, { color: aviso ? t.warn : t.t2 }]} numberOfLines={2}>
          {estado}
        </Text>
      </View>
      {icono ? <Icono n={icono} size={16} color={aviso ? t.warn : t.t2} /> : null}
    </>
  );
  const st = { flexDirection: "row" as const, gap: 12, alignItems: "center" as const, paddingVertical: 10, paddingLeft: 14, paddingRight: 14, minHeight: 64 };
  return onPress ? (
    <Pulsable onPress={onPress} style={st} label={`${titulo}: ${estado}`}>
      {cuerpo}
    </Pulsable>
  ) : (
    <View accessible accessibilityLabel={`${titulo}: ${estado}`} style={st}>
      {cuerpo}
    </View>
  );
}

/** Una sección: cabecera y lista con separadores. */
export function Seccion({ titulo, filas, nota }: { titulo: string; filas: (PropsFila & { clave: string })[]; nota?: string }) {
  const t = useTema();
  if (!filas.length) return null;
  return (
    <>
      <SeccionH>{titulo}</SeccionH>
      <Lista>
        {filas.map(({ clave, ...f }, i) => (
          <View key={clave}>
            {i ? <Sep /> : null}
            <FilaConexionVista {...f} />
          </View>
        ))}
      </Lista>
      {nota ? <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 8 }]}>{nota}</Text> : null}
    </>
  );
}

/** La hoja de una fila: su estado en palabras y, si hay, lo que puedes hacer. */
export function HojaConexion({ fila, alCerrar, children }: { fila: { marca: Marca; titulo: string; estado: string; aviso?: boolean; lineas: string[] } | null; alCerrar: () => void; children?: ReactNode }) {
  const t = useTema();
  if (!fila) return null;
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <View style={{ flexDirection: "row", justifyContent: "flex-end", padding: 8 }}>
          <Pressable accessibilityRole="button" onPress={alCerrar} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
            <Text style={{ color: t.acc, fontWeight: "600", fontSize: 17 }}>Cerrar</Text>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40, gap: 14 }}>
          <MarcaVista marca={fila.marca} size={64} />
          <Text accessibilityRole="header" style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1 }}>
            {fila.titulo}
          </Text>
          <View style={{ flexDirection: "row", gap: 6, alignItems: "center" }}>
            {fila.aviso ? <Icono n="alert" size={16} color={t.warn} /> : null}
            <Text style={[F.p14, { fontSize: 16, lineHeight: 22, color: fila.aviso ? t.warn : t.t1, flex: 1 }]}>{fila.estado}</Text>
          </View>
          {fila.lineas.map((l) => (
            <Text key={l} style={[F.p14, { color: t.t2 }]}>
              {l}
            </Text>
          ))}
          {children ? <View style={{ gap: 10, marginTop: 8 }}>{children}</View> : null}
        </ScrollView>
      </View>
    </Modal>
  );
}

/* ---------- modo real: Aplicaciones y Tu ordenador ---------- */

const aPropsFila = (f: FilaConexion, abrir: (clave: string) => void) => ({
  clave: f.clave,
  marca: f.marca,
  titulo: f.titulo,
  estado: f.estado,
  aviso: f.necesitaAccion,
  indicador: f.indicador,
  onPress: () => abrir(f.clave),
});

/** En la app instalada vuelve a `secre://`; en Expo Go, al `exp://` del proyecto. */
function volverDelNavegador(): string {
  const expoGo = Constants.executionEnvironment === ExecutionEnvironment.StoreClient;
  return urlVolver(expoGo, Constants.experienceUrl);
}

/**
 * Conectar desde la app: pide el enlace a tu ordenador, abre el permiso en una hoja del navegador
 * y, al volver, pregunta a Composio en vivo (con una espera corta y acotada) si la cuenta quedó
 * activa. Antes se leía el inventario, que no cambia hasta la sonda: de ahí «Composio no confirmó».
 */
function useConectar(alConectar?: () => void) {
  const cliente = useClienteReal();
  const { recargar } = useConexiones();
  const [fase, setFase] = useState<FaseConectar>({ fase: "reposo" });
  const vivo = useRef(true);
  useEffect(
    () => () => {
      vivo.current = false;
    },
    [],
  );
  const conectar = async (id: string) => {
    if (!cliente) {
      setFase({ fase: "error", texto: textoErrorConectar(null) });
      return;
    }
    setFase({ fase: "abriendo" });
    let pedido: { url: string; cuenta?: string };
    const volver = volverDelNavegador();
    try {
      pedido = await cliente.conectarConexion(id, volver);
    } catch (e) {
      if (vivo.current) setFase({ fase: "error", texto: e instanceof Servidor ? textoErrorConectar(e.estado, e.message) : textoErrorConectar(null) });
      return;
    }
    if (!vivo.current) return;
    setFase({ fase: "esperando" });
    let resultado: string = "dismiss";
    try {
      resultado = (await WebBrowser.openAuthSessionAsync(pedido.url, volver)).type;
    } catch {
      resultado = "error";
    }
    if (!vivo.current) return;
    setFase({ fase: "comprobando" });
    // Sin `cuenta` (instancia nueva), el servidor solo dice si hay alguna activa.
    const estado = await esperarConectada(() => cliente.estadoConexion(id, { cuenta: pedido.cuenta, esperar: pedido.cuenta ? 8 : 0 }), {
      intentos: pedido.cuenta ? 3 : 2,
    });
    void recargar();
    if (!vivo.current) return;
    const f = trasVolver(resultado, estado);
    setFase(f);
    if (f.fase === "conectada") alConectar?.();
  };
  return { fase, conectar, ocupado: fase.fase === "abriendo" || fase.fase === "esperando" || fase.fase === "comprobando" };
}

/** La línea de debajo del botón: qué está pasando con el permiso, en palabras. */
function LineaFase({ fase }: { fase: FaseConectar }) {
  const t = useTema();
  if (fase.fase === "reposo") return null;
  const ocupado = fase.fase === "abriendo" || fase.fase === "esperando" || fase.fase === "comprobando";
  const texto =
    fase.fase === "abriendo"
      ? "Abriendo la página del permiso…"
      : fase.fase === "esperando"
        ? "Da el permiso en la página que se ha abierto. Te espero aquí."
        : fase.fase === "comprobando"
          ? "Comprobando que ha quedado conectada…"
          : fase.fase === "conectada"
          ? "Conectada. La secre ya puede usarla."
          : fase.texto;
  const color = fase.fase === "error" ? t.warn : fase.fase === "conectada" ? t.t1 : t.t2;
  return (
    <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
      {ocupado ? <ActivityIndicator size="small" color={t.t2} /> : <Icono n={fase.fase === "conectada" ? "ok" : "alert"} size={16} color={fase.fase === "conectada" ? t.acc : t.warn} />}
      <Text style={[F.p14, { color, flex: 1 }]}>{texto}</Text>
    </View>
  );
}

type FaseProbar = { fase: "reposo" } | { fase: "probando" } | { fase: "hecho"; ok: boolean; texto: string };

/** «Probar ahora»: la sonda de cada id de la fila, una tras otra, y el resultado en una frase. */
function ProbarAhora({ ids }: { ids: string[] }) {
  const t = useTema();
  const cliente = useClienteReal();
  const { recargar } = useConexiones();
  const [fase, setFase] = useState<FaseProbar>({ fase: "reposo" });
  const probar = async () => {
    setFase({ fase: "probando" });
    const r: Probado[] = [];
    for (const id of ids) {
      if (!cliente) {
        r.push({ ok: false, estado: null });
        break;
      }
      try {
        r.push({ ok: true, conexion: (await cliente.probarConexion(id)).conexion });
      } catch (e) {
        r.push({ ok: false, estado: e instanceof Servidor ? e.estado : null, mensaje: e instanceof Error ? e.message : null });
      }
    }
    setFase({ fase: "hecho", ...resultadoProbar(r) });
    void recargar();
  };
  return (
    <>
      <Boton icono="flash" disabled={fase.fase === "probando"} onPress={() => void probar()}>
        {fase.fase === "probando" ? "Probando…" : "Probar ahora"}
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

/** Lo que se puede hacer desde la hoja de una conexión. */
function AccionesConexion({ fila, alGuiar }: { fila: FilaConexion; alGuiar: (texto: string) => void }) {
  const { fase, conectar, ocupado } = useConectar();
  const reconectar = fila.reconectar;
  return (
    <>
      {reconectar ? (
        <Boton tipo="pri" icono="retry" disabled={ocupado} onPress={() => void conectar(reconectar)}>
          Volver a conectar
        </Boton>
      ) : fila.enlace ? (
        <Boton tipo="pri" icono="retry" onPress={() => void Linking.openURL(fila.enlace!)}>
          Volver a conectar
        </Boton>
      ) : null}
      {/* fuera del botón: al quedar conectada la fila ya no tiene `reconectar`, y esto lo sigue diciendo */}
      <LineaFase fase={fase} />
      {fila.sePrueba ? <ProbarAhora ids={fila.ids} /> : null}
      {fila.necesitaAccion && !reconectar ? (
        <Boton icono="chat" onPress={() => alGuiar(`En Conexiones, ${fila.titulo} dice: «${fila.estado}». ¿Qué tengo que hacer para arreglarlo?`)}>
          {`Pídele a ${NOMBRE} que te guíe`}
        </Boton>
      ) : null}
    </>
  );
}

/** Una fila del catálogo, como en Muse: logo, nombre, una línea y la acción a la derecha. Toda la fila abre la ficha. */
function FilaCatalogo({ fila, alAbrir }: { fila: FilaDisponible; alAbrir: () => void }) {
  const t = useTema();
  const accion = fila.boton === "conectar" ? "Conectar" : null;
  return (
    <Pulsable
      onPress={alAbrir}
      label={`${fila.titulo}: ${fila.conectada ? fila.linea : fila.sugerida ?? fila.estado}`}
      style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 10, paddingHorizontal: 14, minHeight: 64 }}
    >
      <MarcaVista marca={fila.marca} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.fila, { color: t.t1 }]} numberOfLines={1}>
          {fila.titulo}
        </Text>
        {fila.linea ? (
          <Text style={[F.p14, { color: t.t2 }]} numberOfLines={2}>
            {fila.linea}
          </Text>
        ) : null}
      </View>
      {accion ? <Text style={[F.p14, { color: t.acc, fontWeight: "600" }]}>{accion}</Text> : fila.conectada ? <Icono n="ok" size={16} color={t.acc} /> : <Icono n="chev" size={16} color={t.t2} />}
    </Pulsable>
  );
}

/** La ficha antes de conectar (Muse): logo, nombre, tres promesas y el botón a todo el ancho. */
function FichaApp({ fila, alCerrar, alGuiar, alConectar }: { fila: FilaDisponible | null; alCerrar: () => void; alGuiar: (texto: string) => void; alConectar: () => void }) {
  const t = useTema();
  const { fase, conectar, ocupado } = useConectar(alConectar);
  if (!fila) return null;
  const conectable = fila.boton === "conectar" || fila.boton === "otra";
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={alCerrar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <View style={{ flexDirection: "row", justifyContent: "flex-end", padding: 8 }}>
          <Pressable accessibilityRole="button" onPress={alCerrar} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
            <Text style={{ color: t.acc, fontWeight: "600", fontSize: 17 }}>Cerrar</Text>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 24, paddingBottom: 40, gap: 18 }}>
          <View style={{ alignItems: "center", gap: 10 }}>
            <MarcaVista marca={fila.marca} size={64} />
            <Text accessibilityRole="header" style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1, textAlign: "center" }}>
              {fila.titulo}
            </Text>
            <Text style={[F.p14, { color: fila.conectada ? t.acc : t.t2, textAlign: "center" }]}>{fila.conectada ? fila.linea : fila.categoria || "Sin conectar"}</Text>
          </View>
          {fila.sugerida ? (
            <View style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
              <Icono n="bulb" size={18} color={t.t2} />
              <Text style={[F.p14, { color: t.t1, flex: 1 }]}>{fila.sugerida}</Text>
            </View>
          ) : null}
          {promesasFicha(fila).map((p) => (
            <View key={p.titulo} style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
              <Icono n={p.icono} size={20} color={t.t1} />
              <View style={{ flex: 1, gap: 2 }}>
                <Text style={[F.fila, { color: t.t1 }]}>{p.titulo}</Text>
                <Text style={[F.p14, { color: t.t2 }]}>{p.texto}</Text>
              </View>
            </View>
          ))}
          {!conectable && !fila.conectada ? <Text style={[F.p14, { color: t.t2 }]}>{fila.estado}</Text> : null}
          <View style={{ gap: 10, marginTop: 4 }}>
            {conectable ? (
              <Boton tipo={fila.boton === "conectar" ? "pri" : "sec"} icono={fila.boton === "conectar" ? "plug" : "plus"} disabled={ocupado} onPress={() => void conectar(fila.id)}>
                {fila.boton === "conectar" ? "Conectar" : "Añadir otra cuenta"}
              </Boton>
            ) : null}
            {fila.boton === "guiar" ? (
              <Boton icono="chat" onPress={() => alGuiar(`Quiero conectar ${fila.titulo}. ¿Me guías paso a paso en el ordenador?`)}>
                {`Pídele a ${NOMBRE} que te guíe`}
              </Boton>
            ) : null}
            <LineaFase fase={fase} />
          </View>
          {conectable ? <Text style={[F.nota, { color: t.t2 }]}>{`Se abre la página de ${fila.titulo} para que des el permiso. La secre no ve tu contraseña.`}</Text> : null}
        </ScrollView>
      </View>
    </Modal>
  );
}

type EstadoCatalogo = { lista: DisponibleApi[]; siguiente: number | null; cargando: boolean; error: string | null; cargado: boolean; trayendo?: boolean };

/** «Añadir conexión»: buscador y, sin buscar, Conectadas, Sugeridas para ti y Todas las apps. */
function HojaAnadir({ visible, alCerrar, alGuiar }: { visible: boolean; alCerrar: () => void; alGuiar: (texto: string) => void }) {
  const t = useTema();
  const cliente = useClienteReal();
  const [q, setQ] = useState("");
  const [buscada, setBuscada] = useState("");
  const [abierta, setAbierta] = useState<FilaDisponible | null>(null);
  const [e, setE] = useState<EstadoCatalogo>({ lista: [], siguiente: null, cargando: false, error: null, cargado: false });
  const peticion = useRef(0);
  const reintento = useRef<{ n: number; t: ReturnType<typeof setTimeout> | null }>({ n: 0, t: null });
  const cargar = async (consulta: string, pagina = 1, intento = 0) => {
    if (reintento.current.t) clearTimeout(reintento.current.t);
    reintento.current = { n: intento, t: null };
    if (!cliente) {
      setE((p) => ({ ...p, cargando: false, error: textoDeError(new SinRed()) }));
      return;
    }
    const n = ++peticion.current;
    setE((p) => ({ ...p, cargando: true, error: null }));
    try {
      const r = await cliente.disponibles({ q: consulta || undefined, pagina });
      if (n !== peticion.current) return; // llegó tarde: ya se busca otra cosa
      const espera = pagina === 1 ? esperaCatalogo(!!r.cargando, intento) : null;
      setE((p) => ({ lista: pagina > 1 ? juntarPaginas(p.lista, r.disponibles) : r.disponibles, siguiente: r.siguiente ?? null, cargando: false, error: null, cargado: true, trayendo: espera !== null }));
      if (espera !== null) reintento.current.t = setTimeout(() => void cargar(consulta, 1, intento + 1), espera);
    } catch (err) {
      if (n === peticion.current) setE((p) => ({ ...p, cargando: false, error: textoDeError(err) }));
    }
  };
  // Busca al dejar de escribir (250 ms), no con cada letra.
  useEffect(() => {
    const tm = setTimeout(() => setBuscada(q.trim()), 250);
    return () => clearTimeout(tm);
  }, [q]);
  useEffect(() => {
    if (visible) void cargar(buscada);
    const r = reintento.current;
    return () => {
      if (r.t) clearTimeout(r.t);
      r.t = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, cliente, buscada]);
  const filas = useMemo(() => filasDisponibles(e.lista), [e.lista]);
  const secciones = useMemo(() => seccionesCatalogo(filas, !!buscada), [filas, buscada]);
  if (!visible) return null;
  const cerrar = () => {
    setQ("");
    setBuscada("");
    alCerrar();
  };
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={cerrar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <View style={{ flexDirection: "row", justifyContent: "flex-end", padding: 8 }}>
          <Pressable accessibilityRole="button" onPress={cerrar} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
            <Text style={{ color: t.acc, fontWeight: "600", fontSize: 17 }}>Cerrar</Text>
          </Pressable>
        </View>
        <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40 }}>
          <Text accessibilityRole="header" style={{ fontSize: 22, lineHeight: 28, fontWeight: "700", color: t.t1 }}>
            Añadir conexión
          </Text>
          <Text style={[F.p14, { color: t.t2, marginTop: 6 }]}>Conecta las apps que usas y la secre podrá leerlas y ayudarte con ellas. Puedes quitarlas cuando quieras.</Text>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 16, backgroundColor: t.btn2, borderRadius: R.campo, paddingHorizontal: 14 }}>
            <Icono n="search" size={18} color={t.t2} />
            <TextInput
              value={q}
              onChangeText={setQ}
              placeholder="Buscar una app"
              placeholderTextColor={t.t3}
              autoCapitalize="none"
              autoCorrect={false}
              returnKeyType="search"
              clearButtonMode="while-editing"
              accessibilityLabel="Buscar una app"
              style={{ flex: 1, fontSize: 17, lineHeight: 22, color: t.t1, paddingVertical: 11 }}
            />
          </View>
          {e.error ? (
            <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 8, alignItems: "center", marginTop: 16 }}>
              <Icono n="cloudoff" size={16} color={t.warn} />
              <Text style={[F.apoyo, { color: t.t2, flex: 1 }]}>{`${e.error}.`}</Text>
              <Enlace onPress={() => void cargar(buscada)}>Reintentar</Enlace>
            </View>
          ) : null}
          {!e.cargado && e.cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 24 }} /> : null}
          {e.trayendo ? (
            <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 8, alignItems: "center", marginTop: 16 }}>
              <ActivityIndicator color={t.t2} />
              <Text style={[F.apoyo, { color: t.t2, flex: 1 }]}>Estoy trayendo la lista completa de apps. Mientras, ves las tuyas y las que ya tienes conectadas.</Text>
            </View>
          ) : null}
          {e.cargado && !filas.length && !e.cargando ? (
            <Text style={[F.apoyo, { color: t.t2, marginTop: 16 }]}>
              {buscada ? `No encuentro «${buscada}». Prueba con otro nombre o pídele a ${NOMBRE} que lo mire.` : "Tu ordenador no ofrece ninguna conexión ahora mismo."}
            </Text>
          ) : null}
          {secciones.map((sec) => (
            <View key={sec.titulo}>
              <SeccionH>{sec.titulo}</SeccionH>
              <Lista>
                {sec.filas.map((f, i) => (
                  <View key={f.id}>
                    {i ? <Sep /> : null}
                    <FilaCatalogo fila={f} alAbrir={() => setAbierta(f)} />
                  </View>
                ))}
              </Lista>
            </View>
          ))}
          {e.siguiente ? (
            <View style={{ marginTop: 12, flexDirection: "row", justifyContent: "center" }}>
              <Boton pequeno disabled={e.cargando} onPress={() => void cargar(buscada, e.siguiente!)}>
                {e.cargando ? "Cargando…" : "Ver más apps"}
              </Boton>
            </View>
          ) : null}
        </ScrollView>
      </View>
      <FichaApp
        key={abierta?.id ?? ""}
        fila={abierta}
        alCerrar={() => setAbierta(null)}
        alGuiar={(texto) => {
          setAbierta(null);
          alGuiar(texto);
        }}
        alConectar={() => void cargar(buscada)}
      />
    </Modal>
  );
}

function SeccionesReales() {
  const t = useTema();
  const { datos, cargando, error, recargar } = useConexiones();
  const { enviar } = useAccionesChatReal();
  const { setPestana } = useAccionesPestana();
  const nav = useNav();
  const [abierta, setAbierta] = useState<string | null>(null);
  const [anadir, setAnadir] = useState(false);
  const { apps, servicios } = useMemo(() => filasConexiones(datos ?? [], new Date()), [datos]);
  const fila = [...apps, ...servicios].find((f) => f.clave === abierta) ?? null;
  const cerrar = () => setAbierta(null);
  const guiar = (texto: string) => {
    void enviar(texto);
    setAbierta(null);
    setAnadir(false);
    setPestana("chat");
    nav.navigate("Principal");
  };
  const filaAnadir = {
    clave: "+anadir",
    marca: { tipo: "icono", n: "plus" } as Marca,
    titulo: "Añadir conexión",
    estado: "Busca entre miles de apps",
    onPress: () => setAnadir(true),
  };
  return (
    <>
      {error ? (
        <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 8, alignItems: "center", marginBottom: 8, marginHorizontal: 4 }}>
          <Icono n="cloudoff" size={16} color={t.hot} />
          <Text style={[F.apoyo, { color: t.t2, flex: 1 }]}>{error}</Text>
          <Enlace onPress={() => void recargar()}>Reintentar</Enlace>
        </View>
      ) : null}
      {!datos && cargando ? <ActivityIndicator color={t.t2} style={{ marginTop: 24 }} /> : null}
      <Seccion
        titulo="Aplicaciones"
        filas={[filaAnadir, ...apps.map((f) => aPropsFila(f, setAbierta))]}
        nota={datos && !apps.length ? "Aún no hay ninguna. Empieza por el correo o el calendario." : undefined}
      />
      <Seccion titulo="Tu ordenador" filas={servicios.map((f) => aPropsFila(f, setAbierta))} nota={servicios.length ? `Lo que hace funcionar a ${NOMBRE} en tu ordenador.` : undefined} />
      <HojaConexion key={abierta ?? ""} fila={fila ? { ...fila, aviso: fila.necesitaAccion } : null} alCerrar={cerrar}>
        {fila ? <AccionesConexion fila={fila} alGuiar={guiar} /> : null}
      </HojaConexion>
      <HojaAnadir visible={anadir} alCerrar={() => setAnadir(false)} alGuiar={guiar} />
    </>
  );
}

/* ---------- lo del navegador del ordenador: Ordenadores, Credenciales y Permisos ---------- */

const VIA: Record<Cuenta["via"], string> = { api: "Entra por API.", sesion: "Entra con tu sesión del navegador.", ambas: "Entra por API y con tu sesión." };
const MARCA_CUENTA_DEMO: Record<string, Marca> = {
  "Correo de la universidad": { tipo: "logo", slug: "gmail" },
  "Google Calendar": { tipo: "logo", slug: "googlecalendar" },
};

type HojaDemo = { clave: string; marca: Marca; titulo: string; estado: string; aviso?: boolean; lineas: string[]; acciones: ReactNode };

function SeccionesNavegador({ conCuentas }: { conCuentas: boolean }) {
  const nav = useNav();
  const n = useEstadoNavegador();
  const acc = useAccionesNavegador();
  const est = useEstadoOrdenador();
  const { setVariante } = useDemo();
  const { setPestana } = useAccionesPestana();
  const t = useTema();
  const [hoja, setHoja] = useState<HojaDemo | null>(null);
  const [borrando, setBorrando] = useState<Credencial | null>(null);
  const [borrada, setBorrada] = useState<Credencial | null>(null);
  useEffect(() => {
    if (!borrada) return;
    const tm = setTimeout(() => setBorrada(null), 6000);
    return () => clearTimeout(tm);
  }, [borrada]);

  const ESTADO_CUENTA: Record<Cuenta["sesion"], [string, Indicador]> = {
    iniciada: ["Conectada", "ok"],
    caducada: ["Hay que volver a iniciar sesión", "accion"],
    sin_sesion: ["Sin conectar", "accion"],
  };
  const cuentas = [...n.cuentas]
    .map((c) => ({ c, e: ESTADO_CUENTA[c.sesion] }))
    .sort((a, b) => Number(a.e[1] === "ok") - Number(b.e[1] === "ok"))
    .map(({ c, e: [estado, indicador] }) => {
      const marca = MARCA_CUENTA_DEMO[c.servicio] ?? { tipo: "ilus" as const, n: c.ilus };
      const aviso = indicador === "accion";
      return {
        clave: c.servicio,
        marca,
        titulo: c.servicio,
        estado,
        aviso,
        indicador,
        onPress: () =>
          setHoja({
            clave: c.servicio,
            marca,
            titulo: c.servicio,
            estado,
            aviso,
            lineas: [VIA[c.via]],
            acciones: aviso ? (
              <Boton
                tipo="pri"
                label={`Iniciar sesión en ${c.servicio}`}
                onPress={() => {
                  setHoja(null);
                  setVariante("sesion");
                  setPestana("chat");
                  nav.navigate("Principal");
                }}
              >
                Iniciar sesión
              </Boton>
            ) : (
              <Boton
                icono="edit"
                onPress={() => {
                  setHoja(null);
                  nav.navigate("Ficha", { nombre: c.servicio });
                }}
              >
                Qué puede hacer la secre
              </Boton>
            ),
          }),
      };
    });

  const credenciales = n.credenciales.map((c) => {
    const uso = c.ultimo_uso ? `Usada ${haceTexto(Date.now() - c.ultimo_uso.en)} en ${c.ultimo_uso.tarea_id === "r-notas" ? "el campus" : "Renfe"}` : "La secre no la ha usado todavía";
    const marca: Marca = { tipo: "icono", n: "key" };
    return {
      clave: c.id,
      marca,
      titulo: c.sitio,
      estado: `${c.usuario} · ${uso}`,
      onPress: () =>
        setHoja({
          clave: c.id,
          marca,
          titulo: c.sitio,
          estado: c.usuario,
          lineas: [`${uso}.`, "Se guarda en tu ordenador. La secre ve el sitio y el usuario, nunca la contraseña."],
          acciones: (
            <>
              <Boton
                icono="pencil"
                onPress={() => {
                  setHoja(null);
                  nav.navigate("Secreto", { sitio: c.sitio, usuario: c.usuario });
                }}
              >
                Cambiar la contraseña
              </Boton>
              <Boton
                tipo="peligro"
                icono="trash"
                onPress={() => {
                  setHoja(null);
                  setBorrando(c);
                }}
              >
                Borrar
              </Boton>
            </>
          ),
        }),
    };
  });

  const permisos: (PropsFila & { clave: string })[] = [
    { clave: "leer", marca: { tipo: "icono", n: "eye" }, titulo: "Navegar y leer el campus y la intranet", estado: "Sin preguntar", indicador: "ok" },
    { clave: "descargar", marca: { tipo: "icono", n: "download" }, titulo: "Descargar adjuntos", estado: "Sin preguntar", indicador: "ok" },
    { clave: "enviar", marca: { tipo: "icono", n: "env" }, titulo: "Enviar correos y mensajes", estado: "Siempre con tu aprobación", indicador: "lock" },
    { clave: "entregar", marca: { tipo: "icono", n: "file" }, titulo: "Entregar prácticas", estado: "Siempre con tu aprobación", indicador: "lock" },
    { clave: "borrar", marca: { tipo: "icono", n: "trash" }, titulo: "Borrar", estado: "Siempre con tu aprobación", indicador: "lock" },
    { clave: "pagar", marca: { tipo: "icono", n: "coin" }, titulo: "Pagar", estado: "Siempre con tu aprobación", indicador: "lock" },
  ];

  return (
    <>
      <Seccion
        titulo="Ordenadores"
        filas={[{ clave: "ordenador", marca: { tipo: "ilus", n: "portatil" }, titulo: n.nombreOrdenador, estado: est.texto, aviso: !est.ok, indicador: est.ok ? "ok" : "accion", onPress: () => nav.navigate("Ordenador") }]}
        nota="La secre trabaja en tu ordenador con tus sesiones de siempre. Si no hay conexión, te lo dice y no navega."
      />
      {conCuentas ? <Seccion titulo="Cuentas" filas={cuentas} /> : null}

      {borrando ? (
        <Tarjeta style={{ marginTop: 20 }}>
          <Text style={[F.nota, { color: t.t2, marginBottom: 6 }]}>Aprobación</Text>
          <View style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
            <Baldosa n="trash" />
            <View style={{ flex: 1 }}>
              <Text style={[F.cuerpoM, { color: t.t1 }]}>Borrar la contraseña de {borrando.sitio}</Text>
              <Text style={[F.apoyo, { color: t.t2, marginTop: 2 }]}>De tu ordenador. La secre tendrá que pedírtela otra vez.</Text>
            </View>
          </View>
          <View style={{ flexDirection: "row", gap: 10, marginTop: 14 }}>
            <Boton onPress={() => setBorrando(null)}>No borrar</Boton>
            <Boton
              tipo="pri"
              onPress={() => {
                acc.borrarCredencial(borrando.id);
                setBorrada(borrando);
                setBorrando(null);
              }}
            >
              Borrar
            </Boton>
          </View>
        </Tarjeta>
      ) : null}
      {borrada ? (
        <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 16, marginHorizontal: 4 }}>
          <Icono n="ok" size={16} color={t.acc} />
          <Text style={[F.apoyo, { color: t.t1, flex: 1 }]}>Borrada la de {borrada.sitio}</Text>
          <Enlace
            onPress={() => {
              acc.restaurarCredencial(borrada.id);
              setBorrada(null);
            }}
          >
            Deshacer
          </Enlace>
        </View>
      ) : null}
      <Seccion
        titulo="Credenciales"
        filas={[
          ...credenciales,
          { clave: "nueva", marca: { tipo: "icono", n: "plus" }, titulo: "Añadir contraseña", estado: "Se guarda cifrada en tu ordenador", onPress: () => nav.navigate("Secreto", {}) },
        ]}
      />
      <Seccion titulo="Permisos" filas={permisos} nota="Devolver el control no aprueba nada. Estas reglas valen para todos los sitios." />
      <HojaConexion key={hoja?.clave ?? ""} fila={hoja} alCerrar={() => setHoja(null)}>
        {hoja?.acciones}
      </HojaConexion>
    </>
  );
}

export function ConexionesPantalla() {
  const n = useEstadoNavegador();
  const real = !useModo().demo;
  const { recargar } = useConexiones();
  const navegador = !real || n.capacidades.navegador_en_vivo;
  return (
    <PaginaEmpujada alRecargar={real ? recargar : undefined}>
      <Titulo>Conexiones</Titulo>
      {real ? <SeccionesReales /> : null}
      {navegador ? <SeccionesNavegador conCuentas={!real} /> : null}
    </PaginaEmpujada>
  );
}

/* ---------- ficha del ordenador: nombre editable, enlace de Tailscale, navegadores y sesión abierta ---------- */

const ESTADO_NAV: Record<EstadoNavegador, { t: string; i: NombreIcono }> = {
  listo: { t: "Listo", i: "ok" },
  ocupado: { t: "Ocupado", i: "clock" },
  caido: { t: "Caído", i: "alert" },
};

export function OrdenadorPantalla() {
  const t = useTema();
  const nav = useNav();
  const n = useEstadoNavegador();
  const acc = useAccionesNavegador();
  const est = useEstadoOrdenador();
  const [copiado, setCopiado] = useState(false);
  const ORDENADOR_DEMO = n.ordenador;
  const NOMBRE_NAVEGADOR = n.nombresNavegador;
  const viva = n.activo ? n.tareaViva : null;
  const navegadores: Record<IdNavegador, EstadoNavegador> = {
    ...ORDENADOR_DEMO.navegadores,
    secre: !est.ok ? "caido" : viva && viva.navegador === "secre" ? "ocupado" : "listo",
    helium: !est.ok ? "caido" : viva && viva.navegador === "helium" ? "ocupado" : "listo",
    escritorio: !est.ok ? "caido" : "listo",
  };
  return (
    <PaginaEmpujada>
      <View style={{ flexDirection: "row", gap: 14, alignItems: "center", marginHorizontal: 4, marginBottom: 16 }}>
        <Ilus n="portatil" size={64} />
        <View style={{ flex: 1 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
            <TextInput
              value={n.nombreOrdenador}
              onChangeText={acc.setNombreOrdenador}
              onEndEditing={() => !n.nombreOrdenador.trim() && acc.setNombreOrdenador("Tu ordenador")}
              accessibilityLabel="Nombre del ordenador"
              returnKeyType="done"
              maxLength={32}
              style={{ flex: 1, fontSize: 28, lineHeight: 34, fontWeight: "600", color: t.t1, paddingVertical: 4 }}
            />
            <Icono n="pencil" size={18} color={t.t2} />
          </View>
          <View style={{ flexDirection: "row", gap: 5, alignItems: "center" }}>
            <Icono n={est.ok ? "wifi" : "cloudoff"} size={16} color={est.ok ? t.t2 : t.warn} />
            <Text style={[F.apoyo, { color: est.ok ? t.t2 : t.warn }]}>{est.texto}</Text>
          </View>
        </View>
      </View>
      <SeccionH>Enlace de Tailscale</SeccionH>
      <Lista>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 16, paddingRight: 6, minHeight: 52 }}>
          <Text selectable numberOfLines={1} style={[F.apoyo, { color: t.t1, flex: 1 }]}>
            {ORDENADOR_DEMO.enlace}
          </Text>
          <Enlace
            icono={copiado ? "ok" : undefined}
            onPress={() => {
              Clipboard.setStringAsync(ORDENADOR_DEMO.enlace)
                .then(() => setCopiado(true))
                .catch(() => {});
            }}
          >
            {copiado ? "Copiado" : "Copiar"}
          </Enlace>
        </View>
      </Lista>
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 6 }]}>Solo funciona dentro de tu red de Tailscale.</Text>
      <SeccionH>Navegadores</SeccionH>
      <Lista>
        {(Object.keys(NOMBRE_NAVEGADOR) as IdNavegador[]).map((k, i) => (
          <View key={k}>
            {i ? <Sep izq={16} /> : null}
            <View accessible style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, minHeight: 52 }}>
              <Text style={[F.fila, { color: t.t1, flex: 1 }]}>{NOMBRE_NAVEGADOR[k]}</Text>
              <Icono n={ESTADO_NAV[navegadores[k]].i} size={16} color={navegadores[k] === "caido" ? t.warn : t.t2} />
              <Text style={[F.apoyo, { color: navegadores[k] === "caido" ? t.warn : t.t2 }]}>{ESTADO_NAV[navegadores[k]].t}</Text>
            </View>
          </View>
        ))}
      </Lista>
      <SeccionH>Sesión abierta</SeccionH>
      <Tarjeta>
        {viva ? (
          <>
            <Text style={[F.cuerpoM, { color: t.t1 }]}>{viva.sitio}</Text>
            <Text style={[F.apoyo, { color: t.t2, marginTop: 2 }]}>{viva.titulo}</Text>
          </>
        ) : (
          <Text style={[F.apoyo, { color: t.t2 }]}>No hay ninguna sesión abierta.</Text>
        )}
        <View style={{ flexDirection: "row", marginTop: 12 }}>
          <Boton tipo="pri" icono="eye" disabled={!viva || !est.ok} onPress={() => viva && nav.navigate("Navegador", { tarea: viva.id })}>
            {n.capacidades.navegador_en_vivo ? "Ver en directo" : "Ver vista previa"}
          </Boton>
        </View>
      </Tarjeta>
    </PaginaEmpujada>
  );
}

/* ---------- hoja de secreto para añadir o cambiar una contraseña (nunca se muestra la guardada) ---------- */

export function SecretoHoja({ params }: { params: Rutas["Secreto"] }) {
  const t = useTema();
  const nav = useNav();
  const cambiar = !!params.sitio;
  const [sitio, setSitio] = useState(params.sitio ?? "");
  const [usuario, setUsuario] = useState(params.usuario ?? "");
  const clave = useRef("");
  const campo = useRef<React.ComponentRef<typeof TextInput>>(null);
  const [falta, setFalta] = useState(false);
  useEffect(
    () => () => {
      clave.current = "";
    },
    [],
  );
  const estiloCampo = { minHeight: 50, borderRadius: R.campo, backgroundColor: t.quote, paddingHorizontal: 14, fontSize: 17, color: t.t1 } as const;
  return (
    <View style={{ flex: 1, backgroundColor: t.sheet, padding: 16 }}>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
        <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1, fontWeight: "600" }]}>
          {cambiar ? `Cambiar la contraseña de ${params.sitio}` : "Añadir una contraseña"}
        </Text>
        <Pressable accessibilityRole="button" accessibilityLabel="Cerrar" onPress={() => nav.goBack()} style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center" }}>
          <Icono n="close" size={20} color={t.t2} />
        </Pressable>
      </View>
      <Text style={[F.nota, { color: t.t2, marginBottom: 6 }]}>Sitio</Text>
      <TextInput value={sitio} onChangeText={setSitio} editable={!cambiar} autoCapitalize="none" autoCorrect={false} placeholder="ejemplo.com" placeholderTextColor={t.t3} accessibilityLabel="Sitio" style={[estiloCampo, cambiar ? { color: t.t2 } : null]} />
      <Text style={[F.nota, { color: t.t2, marginTop: 12, marginBottom: 6 }]}>Usuario</Text>
      <TextInput value={usuario} onChangeText={setUsuario} autoCapitalize="none" autoCorrect={false} placeholder="Tu usuario" placeholderTextColor={t.t3} accessibilityLabel="Usuario" style={estiloCampo} />
      <Text style={[F.nota, { color: t.t2, marginTop: 12, marginBottom: 6 }]}>Contraseña</Text>
      <TextInput
        ref={campo}
        secureTextEntry
        autoCapitalize="none"
        autoCorrect={false}
        autoComplete="off"
        textContentType="none"
        importantForAutofill="no"
        placeholder={cambiar ? "La nueva contraseña" : "Contraseña"}
        placeholderTextColor={t.t3}
        accessibilityLabel="Contraseña"
        onChangeText={(v) => {
          clave.current = v;
          if (falta) setFalta(false);
        }}
        style={[estiloCampo, { borderWidth: 1.5, borderColor: falta ? t.hot : "transparent" }]}
      />
      <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 6, alignItems: "flex-start", marginTop: 8 }}>
        <Icono n={falta ? "alert" : "lock"} size={16} color={falta ? t.hot : t.t2} />
        <Text style={[F.nota, { color: falta ? t.hot : t.t2, flex: 1 }]}>
          {falta ? "Rellena el sitio, el usuario y la contraseña." : "Se guarda cifrada en tu ordenador. La secre no la ve y no se vuelve a mostrar."}
        </Text>
      </View>
      <View style={{ flexDirection: "row", gap: 10, marginTop: 18 }}>
        <Boton onPress={() => nav.goBack()}>Cancelar</Boton>
        <Boton
          tipo="pri"
          onPress={() => {
            if (!sitio.trim() || !usuario.trim() || !clave.current) {
              setFalta(true);
              return;
            }
            clave.current = "";
            campo.current?.clear();
            nav.goBack();
          }}
        >
          Guardar
        </Boton>
      </View>
    </View>
  );
}

/* ---------- Ficha de conexión (M-13) ---------- */

type Valor = "Permitir" | "Preguntar";

function FilaPermiso({ titulo, sub, valor, onValor }: { titulo: string; sub?: string; valor: Valor; onValor: (v: Valor) => void }) {
  const t = useTema();
  const menu = useMenu();
  const ref = useRef<VistaRef>(null);
  return (
    <Pressable
      ref={ref}
      accessibilityRole="button"
      accessibilityLabel={`${titulo}: ${valor}`}
      onPress={() =>
        menu(
          ref,
          [
            { label: "Permitir", marca: valor === "Permitir" },
            { label: "Preguntar", marca: valor === "Preguntar" },
          ],
          (i) => onValor(i === 0 ? "Permitir" : "Preguntar"),
        )
      }
      style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 10, paddingHorizontal: 16, minHeight: 56 }}
    >
      {({ pressed }) => (
        <>
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>{titulo}</Text>
            {sub ? <Text style={[F.p14, { color: t.t2 }]}>{sub}</Text> : null}
          </View>
          <View style={{ flexDirection: "row", gap: 2, alignItems: "center" }}>
            <Text style={[F.apoyo, { color: t.t2 }]}>{valor}</Text>
            <Icono n="updown" size={16} color={t.t2} />
          </View>
          {pressed ? <VeloPulsado /> : null}
        </>
      )}
    </Pressable>
  );
}

const DEF: Record<string, Valor> = { avisos: "Permitir", entregas: "Permitir", horario: "Permitir", foros: "Preguntar", pasada: "Permitir" };

export function FichaPantalla({ params }: { params: Rutas["Ficha"] }) {
  const t = useTema();
  const c = CONEXIONES.find((x) => x.nombre === params.nombre) ?? CONEXIONES[0]!;
  const [pausa, setPausa] = useState(c.estado === "Pausada");
  const [v, setV] = useState<Record<string, Valor>>(DEF);
  const set = (k: string) => (x: Valor) => setV((o) => ({ ...o, [k]: x }));
  return (
    <PaginaEmpujada>
      <View style={{ flexDirection: "row", gap: 14, alignItems: "center", marginHorizontal: 4, marginBottom: 16 }}>
        <Ilus n={c.ilus} size={64} />
        <View style={{ flex: 1 }}>
          <Text style={[F.titulo, { color: t.t1 }]} numberOfLines={1} adjustsFontSizeToFit>
            {c.nombre}
          </Text>
          <Text style={[F.apoyo, { color: t.t2 }]}>{pausa ? "Pausada" : `${c.estado} · ${c.detalle.toLowerCase()}`}</Text>
        </View>
      </View>
      <Lista>
        <View style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 10, paddingHorizontal: 16, minHeight: 56 }}>
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>Pausar</Text>
            <Text style={[F.p14, { color: t.t2 }]}>Dejo de leerlo hasta que lo reactives. No borra la sesión.</Text>
          </View>
          <Interruptor on={pausa} onChange={setPausa} label="Pausar" />
        </View>
      </Lista>
      <SeccionH>Leer</SeccionH>
      <Lista>
        <FilaPermiso titulo="Avisos y foros" valor={v.avisos!} onValor={set("avisos")} />
        <Sep izq={16} />
        <FilaPermiso titulo="Entregas y notas" valor={v.entregas!} onValor={set("entregas")} />
        <Sep izq={16} />
        <FilaPermiso titulo="Horario" valor={v.horario!} onValor={set("horario")} />
      </Lista>
      <SeccionH>Escribir y borrar</SeccionH>
      <Lista>
        <FilaPermiso titulo="Responder en los foros" valor={v.foros!} onValor={set("foros")} />
        <Sep izq={16} />
        <View style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 10, paddingHorizontal: 16, minHeight: 56 }}>
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>Entregar prácticas</Text>
            <Text style={[F.p14, { color: t.t2 }]}>Siempre te pregunto: es irreversible.</Text>
          </View>
          <View style={{ flexDirection: "row", gap: 4, alignItems: "center" }}>
            <Icono n="lock" size={16} color={t.t2} />
            <Text style={[F.apoyo, { color: t.t2 }]}>Preguntar</Text>
          </View>
        </View>
      </Lista>
      <SeccionH>En segundo plano</SeccionH>
      <Lista>
        <FilaPermiso titulo="Pasada cada 15 minutos" sub="La próxima, a las 19:00" valor={v.pasada!} onValor={set("pasada")} />
      </Lista>
      <View style={{ flexDirection: "row", marginTop: 12 }}>
        <Boton onPress={() => setV(DEF)}>Volver a los valores por defecto</Boton>
      </View>
      <View style={{ flexDirection: "row", marginTop: 12 }}>
        <Boton tipo="peligro">Desconectar</Boton>
      </View>
    </PaginaEmpujada>
  );
}
