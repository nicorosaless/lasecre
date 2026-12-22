import type { VistaRef } from "../ui/menu";
import { createContext, memo, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useIsFocused } from "@react-navigation/native";
import {
  ActivityIndicator,
  AppState,
  FlatList,
  Keyboard,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
  type FlatListProps,
  type ListRenderItem,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
} from "react-native";
import Animated, { useAnimatedKeyboard, useAnimatedStyle } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import type { ItemSecreto } from "../api/chat";
import type { AdjuntoMensaje } from "../api/tipos";
import { hiloReal, etiquetaEstado, estadoTurno } from "../estado/adaptar";
import { aterrizar, congelar, debajoDelBorde, filasHilo, itemsReal, lectura, SIN_LEER, visiblesEn, vivasDe, type Celda, type EventoLectura, type Fila, type Item, type Lectura, type PiezaReal } from "../estado/hilo";
import { usePestana } from "../estado/pestana";
import { saludoDe, sugerenciasDe } from "../estado/chatVacio";
import { idAprobacion, segundosRestantes, useAhoraDeshacer, useAprobaciones, useChat } from "../estado/chat";
import { useDemo, type VarianteChat } from "../estado/demo";
import { faseConexion, type AvisoConexion, type LineaConexion } from "../estado/faseConexion";
import { useModo } from "../estado/modo";
import { useAccionesChatReal, useChatReal, useClienteReal } from "../estado/real";
import { nombreSitio, type Necesidad, type Tarea } from "../datos/navegador";
import { dia } from "../datos/demo";
import { useAccionesNavegador, useEstadoNavegador, useTareaConducida, type AccionesNavegador, type EstadoNavegador } from "../estado/navegador";
import { useTema } from "../tema/apariencia";
import { CROMO, R, SOMBRA } from "../tema/tokens";
import { Boton, Cristal, Enlace, F, Ilus, Pulsable, VeloAbajo } from "../ui/base";
import { Icono } from "../ui/Icono";
import { CAMPO } from "../ui/compositor";
import { subidaCompositor } from "../ui/geometria";
import { SecreFija } from "../ui/Secre";
import { useMenu } from "../ui/menu";
import { BarrasDeshacer, Mazo, type PiezaMazo } from "./chat/Mazo";
import { PiezaNecesidad, PiezaPregunta, SesionCampus } from "./chat/Necesidades";
import { AdjuntosMensaje, FilaAdjuntos, HojaAdjuntar, useAdjuntos } from "./chat/Adjuntos";
import { BarraGrabacion, LineaDictado, useDictado } from "./chat/Dictado";
import { ChipPegar, usePegar } from "./chat/Pegar";
import { TarjetaNavegador } from "./chat/TarjetaNavegador";
import { useAccionesBurbuja } from "./chat/Fallo";
import { capacidadesUI } from "../estado/capacidades";
import { colocarTareas } from "../estado/navegadorReal";
import { Burbuja, BurbujaNaru, Compositor, DiaSep, Escribiendo, LineaHilo, Pasos, TarjetaSecreto } from "./chat/piezas";

/** La fila en cuenta atrás: la única que lee el reloj de Deshacer (I7). */
function FilaEnCuenta({ id }: { id: string }) {
  const { fichas, aprobaciones } = useAprobaciones();
  const ahora = useAhoraDeshacer();
  const a = aprobaciones[id];
  if (!a) return null;
  return <LineaHilo icono={a.icono} titulo={a.fila} sub={`${a.u1} en ${segundosRestantes(fichas[id]?.hasta, ahora)} s`} />;
}

/** Una aprobación en su sitio del hilo: de la demo o del backend (`useAprobaciones`). */
function FilaAprobacion({ id }: { id: string }) {
  const { fichas, irA, recuperar, aprobaciones } = useAprobaciones();
  const a = aprobaciones[id];
  const f = fichas[id];
  if (!a || !f) return null;
  if (f.st === "anulada") return <LineaHilo icono="hand" titulo={a.fila} sub={f.nota ?? "Anulada al parar la tarea"} />;
  if (f.st === "cuenta") return <FilaEnCuenta id={id} />;
  if (f.st === "pend") return <LineaHilo icono={a.icono} titulo={a.fila} sub={f.nota ?? "Esperando tu aprobación"} onPress={() => irA(id)} />;
  if (f.st === "rechazada") {
    return (
      <LineaHilo
        icono="slash"
        titulo={a.ko}
        derecha={f.recuperable ? <Enlace onPress={() => recuperar(id)}>Recuperar</Enlace> : undefined}
      />
    );
  }
  // La descarga de la demo; una real que no era irreversible acaba como las demás.
  if (!a.irreversible && idAprobacion(id)) {
    return (
      <LineaHilo
        icono="download"
        tono="ok"
        titulo={a.ok}
        sub="En tu carpeta de APRNS"
        derecha={<Enlace>Abrir</Enlace>}
      />
    );
  }
  return <LineaHilo icono="ok" tono="ok" titulo={a.ok} sub={f.editada ? "Editado por ti" : undefined} />;
}

function Secreto() {
  const { secreto, setSecreto } = useChat();
  if (secreto === "cancelado")
    return (
      <LineaHilo
        icono="key"
        titulo="Cancelado. Pídemelo cuando quieras"
        sub="No he guardado nada"
        derecha={<Enlace onPress={() => setSecreto("pide")}>Volver a pedir</Enlace>}
      />
    );
  if (secreto === "guardado") return <LineaHilo icono="lock" tono="ok" titulo="He guardado el token del campus" sub="Guardado · no se muestra" />;
  return <TarjetaSecreto />;
}

function LineaGithub() {
  const { github, deshacerGithub } = useChat();
  if (github === "deshecho") return <LineaHilo icono="bell" tono="ok" titulo="He vuelto a dejar GitHub «Con sonido»" sub="Deshecho a las 18:47" />;
  return (
    <LineaHilo
      icono="bell"
      tono="ok"
      titulo="He pasado GitHub a «Solo resumen»"
      sub="Si no te cuadra, dímelo y lo cambio"
      derecha={<Enlace onPress={deshacerGithub}>Deshacer</Enlace>}
    />
  );
}

function Desconectado({ texto }: { texto?: string }) {
  const t = useTema();
  return (
    <View style={{ alignItems: "center", paddingVertical: 12, paddingHorizontal: 24, alignSelf: "stretch" }}>
      <Ilus n="desconectado" size={72} />
      <Text style={[F.cuerpoM, { color: t.t1, marginTop: 10, textAlign: "center" }]}>Sin conexión con tu ordenador</Text>
      <Text style={[F.apoyo, { color: t.t2, marginTop: 4, textAlign: "center" }]}>
        {texto ?? "Tu iPhone tiene internet, pero tu ordenador no responde desde las 18:40. Lo que escribas sale cuando vuelva."}
      </Text>
    </View>
  );
}

function NoEnviado() {
  const t = useTema();
  const [reintentado, setReintentado] = useState(false);
  return (
    <View style={{ alignSelf: "flex-end", flexDirection: "row", gap: 6, alignItems: "center", marginTop: -8 }}>
      <Icono n={reintentado ? "clock" : "alert"} size={16} color={reintentado ? t.t2 : t.hot} />
      {reintentado ? (
        <Text style={[F.nota, { color: t.t2 }]}>Saldrá cuando vuelva tu ordenador</Text>
      ) : (
        <>
          <Text style={[F.nota, { color: t.hot }]}>No enviado</Text>
          <Enlace onPress={() => setReintentado(true)}>Reintentar</Enlace>
        </>
      )}
    </View>
  );
}

/* ---------- modo real: el hilo sale de `useChatReal` ---------- */

/** Bajo un mensaje mío que no ha salido: en cola hasta que vuelva la caja, o descartado. */
function EnvioReal({ envio }: { envio: "en_cola" | "error" }) {
  const t = useTema();
  return (
    <View style={{ alignSelf: "flex-end", flexDirection: "row", gap: 6, alignItems: "center", marginTop: -8 }}>
      <Icono n={envio === "en_cola" ? "clock" : "alert"} size={16} color={envio === "en_cola" ? t.t2 : t.hot} />
      <Text style={[F.nota, { color: envio === "en_cola" ? t.t2 : t.hot }]}>{envio === "en_cola" ? "Saldrá cuando vuelva tu ordenador" : "No enviado"}</Text>
    </View>
  );
}

/**
 * La cajita de un secreto. El valor va de su campo a `enviarSecreto` y no pasa por ningún estado.
 * Va en el campo `valor`, el único de las cajitas de un dato (`lasecre/cajita.campo_para`).
 */
function SecretoReal({ item }: { item: ItemSecreto }) {
  const { enviarSecreto, cancelarSecreto } = useAccionesChatReal();
  if (item.st === "cancelado") return <LineaHilo icono="key" titulo="Cancelado. Pídemelo cuando quieras" sub="No he guardado nada" />;
  if (item.st === "guardado") return <LineaHilo icono="lock" tono="ok" titulo={item.codigo ? "Código entregado" : "Dato entregado"} sub="El valor no queda en el chat" />;
  if (!item.token)
    return <LineaHilo icono="key" titulo={item.texto || "Te pedí un dato"} sub="Esta petición ya no se puede contestar desde aquí. Pídemela otra vez." />;
  const token = item.token;
  return (
    <TarjetaSecreto
      real={{
        codigo: item.codigo, caduca: item.caduca, host: item.host,
        titulo: item.etiqueta || "Necesito un dato",
        sub: item.texto,
        error: item.error,
        enviar: (valor) => enviarSecreto(token, { [item.campo]: valor }),
        cancelar: () => void cancelarSecreto(token),
      }}
    />
  );
}

function OpcionesReal({ opciones }: { opciones: string[] }) {
  const { enviar } = useAccionesChatReal();
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, alignSelf: "flex-start", maxWidth: "88%" }}>
      {opciones.map((o) => (
        <Boton key={o} compacto haptica="enviar" onPress={() => void enviar(o)}>
          {o}
        </Boton>
      ))}
    </View>
  );
}

/** Chat real sin mensajes: nunca una pantalla negra. Cargando, un indicador; vacío, saludo e ideas. */
function ChatVacio({ arriba, abajo }: { arriba: number; abajo: number }) {
  const t = useTema();
  const { historialListo, instancia, enviar } = useChatReal();
  return (
    <View pointerEvents="box-none" style={{ position: "absolute", top: arriba, bottom: abajo, left: 24, right: 24, alignItems: "center", justifyContent: "center" }}>
      {!historialListo ? (
        <ActivityIndicator accessibilityLabel="Cargando la conversación" color={t.t2} />
      ) : (
        <>
          <SecreFija pose="reposo" size={96} />
          <Text accessibilityRole="header" style={[F.redonda, { fontSize: 28, lineHeight: 34, fontWeight: "600", color: t.t1, marginTop: 12, textAlign: "center" }]}>
            {saludoDe(instancia)}
          </Text>
          <Text style={[F.apoyo, { color: t.t2, marginTop: 4, textAlign: "center" }]}>Pídeme algo o toca una idea</Text>
          <View style={{ marginTop: 20, gap: 8, alignItems: "center" }}>
            {sugerenciasDe(instancia).map((s) => (
              <Pulsable
                key={s}
                label={s}
                radio={20}
                haptica="enviar"
                onPress={() => void enviar(s)}
                style={{ minHeight: 40, paddingHorizontal: 16, borderRadius: 20, backgroundColor: t.btn2, justifyContent: "center" }}
              >
                <Text style={[F.apoyo, { color: t.t1 }]}>{s}</Text>
              </Pulsable>
            ))}
          </View>
        </>
      )}
    </View>
  );
}

/** Mi último mensaje sin respuesta: el turno murió sin `final` (la caja no contestó). */
function SinRespuesta({ texto, adj }: { texto: string; adj?: AdjuntoMensaje[] }) {
  const t = useTema();
  const { enviar } = useAccionesChatReal();
  return (
    <View accessibilityLiveRegion="polite" style={{ alignSelf: "flex-end", flexDirection: "row", gap: 6, alignItems: "center", marginTop: -8 }}>
      <Icono n="alert" size={16} color={t.hot} />
      <Text style={[F.nota, { color: t.hot }]}>No he recibido respuesta</Text>
      <Enlace onPress={() => void enviar(texto, adj ?? [])}>Reintentar</Enlace>
    </View>
  );
}

/** Lo que no es burbuja en el modo real, a partir de sus datos (la fila no lleva JSX). */
function PiezaRealVista({ p }: { p: PiezaReal }) {
  switch (p.k) {
    case "envio":
      return <EnvioReal envio={p.envio} />;
    case "sin_respuesta":
      return <SinRespuesta texto={p.texto} adj={p.adj} />;
    case "aprobacion":
      return <FilaAprobacion id={p.id} />;
    case "secreto":
      return <SecretoReal item={p.item} />;
    case "opciones":
      return <OpcionesReal opciones={p.opciones} />;
    case "nota":
      return <LineaHilo icono={p.tipo === "aviso" ? "bell" : "info"} titulo={p.texto} />;
  }
}

/**
 * La fase de conexión que se enseña (`estado/faseConexion.ts`), o null: nada los primeros
 * 800 ms, luego «Reconectando…» y, si no vuelve, «Sin conexión». Un solo temporizador, al
 * siguiente cambio posible.
 */
function useConexionVisible(linea: LineaConexion, activo: boolean): AvisoConexion {
  const [, repintar] = useState(0);
  const f = faseConexion(linea, Date.now());
  useEffect(() => {
    if (!activo || f.proximoMs === null) return;
    const tm = setTimeout(() => repintar((x) => x + 1), f.proximoMs + 16);
    return () => clearTimeout(tm);
  }, [activo, f.proximoMs, f.fase, f.visible, linea]);
  return activo && f.visible && f.fase !== "conectado" ? f.fase : null;
}

/* «Pensando» caduca a los 2 min: el reloj del hilo solo corre mientras espera */
function useRelojPensando(real: boolean, esperando: boolean, n: number): number {
  const [reloj, setReloj] = useState(() => Date.now());
  useEffect(() => {
    setReloj(Date.now());
    if (!real || !esperando) return;
    const iv = setInterval(() => setReloj(Date.now()), 30_000);
    return () => clearInterval(iv);
  }, [real, esperando, n]);
  return reloj;
}

/** Lo que enseña la cabecera única (`Principal`) del chat: el paso en curso y si la caja no contesta. */
export function useEstadoChatCabecera(): { estado: string | null; conexion: AvisoConexion } {
  const { variante } = useDemo();
  const chat = useChat();
  const real = !useModo().demo;
  const r = useChatReal();
  const conexion = useConexionVisible(r.linea, real);
  const reloj = useRelojPensando(real, r.esperando, r.items.length);
  const normal = real || variante === "normal";
  const estado = real ? etiquetaEstado(r, reloj) : variante === "escribiendo" ? "Mirando tus plazos" : normal ? chat.estado : null;
  return { estado, conexion: real ? conexion : variante === "sinconexion" ? "sin_conexion" : null };
}

function itemsDe(variante: VarianteChat, extras: { id: number; quien: "yo" | "naru"; texto: string }[], escribiendo: boolean): Item[] {
  const b = (id: string, yo: boolean, t: string): Item => ({ k: "b", id, yo, t });
  const o = (id: string, nodo: ReactNode): Item => ({ k: "otro", id, nodo });
  switch (variante) {
    case "escribiendo":
      return [{ k: "dia", t: "Hoy a las 18:48" }, b("e1", true, "¿Qué me queda para esta semana?"), { k: "escribiendo" }];
    case "sinconexion":
      return [
        { k: "dia", t: "Hoy a las 18:44" },
        b("s1", true, "¿Me bajas el enunciado del Lab 9?"),
        o("noenv", <NoEnviado />),
        o("off", <Desconectado />),
        o(
          "offl",
          <LineaHilo icono="cloudoff" tono="mal" titulo="Sin conexión: no he enviado nada" sub="El correo a la profesora de APRNS sigue esperando tu aprobación" />,
        ),
      ];
    case "secreto":
      return [
        { k: "dia", t: "Hoy a las 18:20" },
        b("x1", false, "Para leer tus entregas del campus necesito un token nuevo."),
        o(
          "canc",
          <LineaHilo icono="key" titulo="Cancelado. Pídemelo cuando quieras" sub="No he guardado nada" derecha={<Enlace>Volver a pedir</Enlace>} />,
        ),
        { k: "dia", t: "Hoy a las 18:32" },
        b("x2", false, `Te lo pido otra vez: el de antes caducó ayer, ${dia(-1)}.`),
        o("inv", <TarjetaSecreto invalidoInicial />),
        o("ok", <LineaHilo icono="lock" tono="ok" titulo="He guardado el token del campus" sub="Guardado · no se muestra" />),
      ];
    case "compositor":
      return [{ k: "dia", t: "Hoy a las 18:47" }, b("c1", false, "¿Te preparo algo para el parcial de APRNS?")];
    case "finales":
      return [
        { k: "dia", t: "Así queda cada aprobación en su sitio del hilo" },
        o("f1", <LineaHilo icono="ok" tono="ok" titulo="He enviado el correo a la profesora de APRNS" sub="Editado por ti" />),
        o(
          "f2",
          <LineaHilo icono="download" tono="ok" titulo="He descargado el enunciado del Lab 9" sub="En tu carpeta de APRNS" derecha={<Enlace>Abrir</Enlace>} />,
        ),
        o("f3", <LineaHilo icono="slash" titulo="No he respondido al profesor de CAP-GIA" derecha={<Enlace>Recuperar</Enlace>} />),
        o(
          "f4",
          <LineaHilo
            icono="alert"
            tono="mal"
            peligro
            titulo="No se pudo enviar: la sesión del campus ha caducado"
            sub="No ha salido nada"
            derecha={<Enlace>Reintentar</Enlace>}
          />,
        ),
        o("f5", <LineaHilo icono="info" titulo="Ya estaba enviado; no he podido deshacerlo" sub="Llegó tarde el Deshacer" />),
        o("f6", <LineaHilo icono="clock" titulo={`Caducó hoy, ${dia(0)}, a las 19:31`} sub="Pídemelo otra vez si aún lo quieres" />),
        o("f7", <LineaHilo icono="cloudoff" tono="mal" titulo="Sin conexión: no he enviado nada" sub="Vuelve a salir abajo cuando vuelva tu ordenador" />),
      ];
    case "sesion":
      return [
        { k: "dia", t: "Hoy a las 18:52" },
        b("ss1", false, "Tu sesión del campus ha caducado. Para volver a entrar necesito tu contraseña."),
        o("ss2", <SesionCampus />),
      ];
    case "navegador":
    case "normal":
      break;
  }
  const base: Item[] = [
    { k: "dia", t: "Hoy a las 18:31" },
    b("n1", true, "¿Le puedes escribir a la profesora de APRNS que el Lab 8 lo subo mañana?"),
    b("n2", false, "Te lo he redactado. Revísalo abajo y, si te vale, lo envío."),
    o("pasos", <Pasos />),
    o("ap-aprns", <FilaAprobacion id="aprns" />),
    b("n3", true, "Y al de CAP-GIA, que sí voy a la tutoría de mañana"),
    b("n4", false, "Le he preparado la respuesta."),
    b("n5", false, "Ya que estaba, tienes el enunciado del Lab 9 listo para bajar del campus."),
    o("ap-capgia", <FilaAprobacion id="capgia" />),
    o("ap-lab9", <FilaAprobacion id="lab9" />),
    b("n6", false, `Para leer tus entregas del campus necesito un token nuevo. El de antes caducó ayer, ${dia(-1)}.`),
    o("secreto", <Secreto />),
    b("n7", true, "Y avísame menos de lo de GitHub, porfa"),
    o("github", <LineaGithub />),
  ];
  for (const e of extras) base.push(b(`x${e.id}`, e.quien === "yo", e.texto));
  if (escribiendo) base.push({ k: "escribiendo" });
  return base;
}

/** Una burbuja con su pulsación larga (copiar, seleccionar, «Esto falló») y lo que va debajo. */
function BurbujaHilo({ it, cont }: { it: Extract<Item, { k: "b" }>; cont: boolean }) {
  const { mantener, debajo } = useAccionesBurbuja(it.t, it.yo ? undefined : it.seq, !it.yo);
  return (
    <>
      {it.yo ? <Burbuja yo texto={it.t} cont={cont} mantener={mantener} /> : <BurbujaNaru texto={it.t} vivo={it.vivo} cont={cont} mantener={mantener} />}
      {debajo}
    </>
  );
}

/** Una respuesta de la secre solo con adjuntos: sin texto que copiar, pero con «Esto falló». */
function AdjuntosNaru({ adj, seq }: { adj: AdjuntoMensaje[]; seq: number | undefined }) {
  const { mantener, debajo } = useAccionesBurbuja("", seq, true);
  return (
    <>
      <Pressable
        ref={mantener.ref}
        onLongPress={mantener.onLongPress}
        delayLongPress={380}
        accessibilityLabel={`Adjuntos: ${adj.map((a) => a.nombre).join(", ")}`}
        accessibilityActions={mantener.acciones}
        onAccessibilityAction={(e) => mantener.onAccion(e.nativeEvent.actionName)}
        accessibilityHint={mantener.pista}
      >
        <AdjuntosMensaje adj={adj} yo={false} />
      </Pressable>
      {debajo}
    </>
  );
}

/** Una fila del hilo. Memorizada: el reloj, el teclado o el scroll no repintan todo el hilo (I7). */
const FilaHilo = memo(
  function FilaHilo({ fila }: { fila: Fila }) {
    const { it, mt, cont, contTyping } = fila;
    return (
      <View style={{ marginTop: mt }}>
        {it.k === "dia" ? <DiaSep texto={it.t} /> : null}
        {it.k === "b" && it.adj ? !it.yo && !it.t ? <AdjuntosNaru adj={it.adj} seq={it.seq} /> : <AdjuntosMensaje adj={it.adj} yo={it.yo} /> : null}
        {it.k === "b" && (it.t || !it.adj) ? <BurbujaHilo it={it} cont={cont} /> : null}
        {it.k === "escribiendo" ? <Escribiendo cont={contTyping} /> : null}
        {it.k === "pieza" ? <PiezaRealVista p={it.p} /> : null}
        {it.k === "otro" ? it.nodo : null}
      </View>
    );
  },
  (p, q) => p.fila === q.fila,
);

/* Cada celda de la lista dice dónde ha quedado (para la píldora y las miniaturas). */
const MedirCelda = createContext<((clave: string, y: number, h: number) => void) | null>(null);

type PropsCelda = React.ComponentProps<NonNullable<FlatListProps<Fila>["CellRendererComponent"]>>;

function CeldaHilo({ cellKey, onLayout, children, style, onFocusCapture }: PropsCelda) {
  const medir = useContext(MedirCelda);
  return (
    <View
      style={style}
      onFocusCapture={onFocusCapture}
      onLayout={(e) => {
        onLayout?.(e);
        medir?.(cellKey, e.nativeEvent.layout.y, e.nativeEvent.layout.height);
      }}
    >
      {children}
    </View>
  );
}

const claveFila = (f: Fila) => f.key;
const pintarFila: ListRenderItem<Fila> = ({ item }) => <FilaHilo fila={item} />;
/* Lista invertida: lo nuevo entra abajo (índice 0).
   - Abajo (a menos de 40 pt): la respuesta que crece se queda a la vista y lo que llega, también.
   - Tras arrastrar hacia arriba: lo que lees no se mueve. El ancla es la fila 1, no la 0: si lees
     dentro de la respuesta que aún se escribe (la 0), ella no se mueve por abajo y no serviría.
   Solo cambia al cruzar esa raya por un gesto, no a cada fotograma. */
const SEGUIR = { minIndexForVisible: 0, autoscrollToTopThreshold: 40 } as const;
const QUIETO = { minIndexForVisible: 1 } as const;

export function ChatPantalla({ activa }: { activa: boolean }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { height: H } = useWindowDimensions();
  const menu = useMenu();
  const { variante, version } = useDemo();
  const chat = useChat();
  const mazoAprob = useAprobaciones();
  const real = !useModo().demo;
  const r = useChatReal();
  const reloj = useRelojPensando(real, r.esperando, r.items.length);
  const cliente = useClienteReal();
  // Lo dictado (y lo pegado) entra en el compositor para revisarlo; no se envía solo.
  const [insertar, setInsertar] = useState<{ texto: string; n: number }>();
  const alTexto = useCallback((texto: string) => setInsertar((p) => ({ texto, n: (p?.n ?? 0) + 1 })), []);
  const dictado = useDictado(real ? cliente : null, alTexto);
  const adj = useAdjuntos(real ? cliente : null);
  const [hojaAdjuntar, setHojaAdjuntar] = useState(false);
  const nav = useEstadoNavegador();
  const acciones = useAccionesNavegador();
  const conducida = useTareaConducida();
  const normal = real || variante === "normal";
  const enNavegador = !real && variante === "navegador";
  const pzNav = useMemo(() => piezasNavegador(nav, chat.pendientes), [nav, chat.pendientes]);
  const [indiceNav, setIndiceNav] = useState(0);
  /* qué tarjetas de navegador están en pantalla: solo esas pintan su miniatura, y solo con la
     pestaña del chat activa, la pantalla enfocada y la app en primer plano (I3) */
  const [visiblesScroll, setVisibles] = useState<ReadonlySet<string>>(new Set());
  const enfocada = useIsFocused();
  const [appActiva, setAppActiva] = useState(AppState.currentState === "active");
  useEffect(() => {
    const s = AppState.addEventListener("change", (e) => setAppActiva(e === "active"));
    return () => s.remove();
  }, []);
  const visibles = useMemo<ReadonlySet<string>>(() => (activa && enfocada && appActiva ? visiblesScroll : new Set()), [activa, enfocada, appActiva, visiblesScroll]);
  // «Pegar lo copiado»: el texto va al compositor; una imagen, como adjunto.
  const textoComp = useRef("");
  const anadirAdjunto = adj.anadir;
  const alImagen = useCallback((e: Parameters<typeof anadirAdjunto>[0][number]) => anadirAdjunto([e]), [anadirAdjunto]);
  const pegar = usePegar({ activo: real && activa && enfocada, texto: textoComp, alTexto, alImagen });
  useEffect(() => setIndiceNav(0), [nav.revision]);
  const items = useMemo(
    () =>
      real
        ? conTareasReales(itemsReal(hiloReal(r, reloj)), r.items, nav, acciones, visibles)
        : enNavegador
          ? itemsNavegador(nav, acciones, pzNav.enHilo, visibles)
          : itemsDe(variante, chat.extras, chat.escribiendo),
    // `r` cambia en cada render; lo que pinta el hilo son sus items y sus banderas
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [real, r.items, r.escribiendo, r.esperando, r.estado, reloj, enNavegador, nav, acciones, pzNav.enHilo, visibles, variante, chat.extras, chat.escribiendo],
  );

  /* teclado: la pila de abajo lo sigue en el hilo de UI (también al arrastrarlo para cerrarlo), sin
     saltos ni hueco negro; el estado de JS solo da el relleno del hilo cuando el teclado ya está quieto */
  const kb = useAnimatedKeyboard();
  const pila = useAnimatedStyle(() => ({ transform: [{ translateY: -subidaCompositor(kb.height.value, CROMO.compositorAbajo) }] }));
  const [teclado, setTeclado] = useState(0);
  useEffect(() => {
    // Sin LayoutAnimation: con ella Expo Go se cerraba (SIGSEGV) al salir del editor con el teclado abierto.
    const a = Keyboard.addListener("keyboardWillShow", (e) => setTeclado(e.endCoordinates.height));
    const b = Keyboard.addListener("keyboardWillHide", () => setTeclado(0));
    return () => {
      a.remove();
      b.remove();
    };
  }, []);

  /* pila de abajo: compositor → barras → mazo (se recalcula cuando crecen, M-04) */
  const [altoComp, setAltoComp] = useState(CAMPO.min + 2 * CAMPO.margen);
  const [altoBarras, setAltoBarras] = useState(0);
  const [altoMazo, setAltoMazo] = useState(0);
  const subida = subidaCompositor(teclado, CROMO.compositorAbajo);
  const abajoComp = CROMO.compositorAbajo;
  const abajoBarras = abajoComp + altoComp + 8;
  const abajoMazo = abajoBarras + (altoBarras ? altoBarras + 8 : 0);
  const hayMazo = normal ? mazoAprob.pendientes.length > 0 : enNavegador && pzNav.mazo.length > 0;
  const mazo = hayMazo ? altoMazo : 0;
  const altoMaxMazo = H - (ins.top + CROMO.cabecera) - abajoMazo - subida - 8;
  const relleno = abajoMazo + mazo + 24 + subida;

  /* hilo: lista invertida (`estado/hilo.ts`). Abre en el último mensaje (M-11) sin medir nada,
     se queda abajo mientras crece la respuesta y cuenta las burbujas que acaban bajo el borde */
  const lista = useRef<FlatList<Fila>>(null);
  const filasPrevias = useRef<ReadonlyMap<string, Fila>>(new Map());
  const crudas = useMemo(() => {
    const f = filasHilo(items, filasPrevias.current);
    filasPrevias.current = new Map(f.map((x) => [x.key, x]));
    return f;
  }, [items]);
  /* se ha ido hacia arriba con el dedo (y no ha vuelto abajo): lo que ve no se mueve */
  const lect = useRef<Lectura>(SIN_LEER);
  const [leyendo, setLeyendo] = useState(false);
  const gesto = useCallback((e: EventoLectura) => {
    lect.current = lectura(lect.current, e);
    setLeyendo(lect.current.leyendo);
  }, []);
  /* lo que se escribía cuando se fue del fondo se queda como estaba (`congelar`) hasta que vuelva */
  const filasRef = useRef<Fila[]>(crudas);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- se congela lo que se veía al empezar a leer
  const congeladas = useMemo(() => (leyendo ? vivasDe(filasRef.current) : null), [leyendo]);
  const { filas, ocultas } = useMemo(() => congelar(crudas, congeladas), [crudas, congeladas]);
  filasRef.current = filas;
  const ocultasRef = useRef(ocultas);
  ocultasRef.current = ocultas;
  const rellenoRef = useRef(relleno);
  rellenoRef.current = relleno;
  const celdas = useRef(new Map<string, Celda>());
  const vista = useRef({ y: 0, h: 0 });
  const [debajo, setDebajo] = useState(0);
  /* bajando al último mensaje (la píldora, un mensaje mío): la píldora no vuelve a salir a medio camino */
  const bajando = useRef(false);
  /* una cuenta por fotograma como mucho: con una respuesta que crece se mueven todas las celdas */
  const contando = useRef(0);
  const contar = useCallback(() => {
    if (contando.current) return;
    contando.current = requestAnimationFrame(() => {
      contando.current = 0;
      const { y, h } = vista.current;
      if (bajando.current && y <= 2) bajando.current = false;
      setDebajo(bajando.current ? 0 : Math.max(ocultasRef.current, debajoDelBorde(filasRef.current.map((f) => f.key), celdas.current, y, rellenoRef.current)));
      if (!h) return;
      const v = new Set<string>();
      for (const k of visiblesEn(filasRef.current.map((f) => f.key), celdas.current, rellenoRef.current, y, h)) if (k.startsWith("tarea-")) v.add(k);
      setVisibles((prev) => (prev.size === v.size && [...v].every((x) => prev.has(x)) ? prev : v));
    });
  }, []);
  useEffect(() => () => cancelAnimationFrame(contando.current), []);
  const medirCelda = useCallback(
    (clave: string, _y: number, h: number) => {
      const f = filasPrevias.current.get(clave);
      if (!f) return;
      const previa = celdas.current.get(clave);
      if (previa && previa.h === h) return; // solo se ha movido: la posición sale de los altos
      celdas.current.set(clave, { h, burbuja: f.it.k === "b" });
      contar();
    },
    [contar],
  );
  /* lo que ya no está en el hilo no cuenta; y al cambiar el borde (teclado, mazo) o volver a la pestaña, se recuenta */
  useEffect(() => {
    for (const k of celdas.current.keys()) if (!filasPrevias.current.has(k)) celdas.current.delete(k);
    contar();
  }, [filas, relleno, activa, enfocada, contar]);

  const abajo = useCallback((animado: boolean) => {
    gesto({ tipo: "abajo" });
    bajando.current = animado && vista.current.y > 2;
    lista.current?.scrollToOffset({ offset: 0, animated: animado });
    if (!animado) vista.current.y = 0;
    setDebajo(0);
  }, []);
  useEffect(() => {
    requestAnimationFrame(() => abajo(false));
  }, [variante, version, nav.revision, abajo]);
  /* al entrar en el chat (otra pestaña, el cajón) o volver la app tras más de un minuto: al último
     mensaje. Solo se conserva la posición mientras sigues dentro (`aterrizar`). */
  const { cajon } = usePestana();
  const visibleChat = activa && enfocada && !cajon;
  const visibleAntes = useRef(visibleChat);
  useEffect(() => {
    if (aterrizar({ visibleAntes: visibleAntes.current, visible: visibleChat })) requestAnimationFrame(() => abajo(false));
    visibleAntes.current = visibleChat;
  }, [visibleChat, abajo]);
  const visibleRef = useRef(visibleChat);
  visibleRef.current = visibleChat;
  useEffect(() => {
    let fueraDesde: number | null = AppState.currentState === "background" ? Date.now() : null;
    const s = AppState.addEventListener("change", (e) => {
      if (e === "background") fueraDesde ??= Date.now();
      else if (e === "active" && fueraDesde !== null) {
        const fueraMs = Date.now() - fueraDesde;
        fueraDesde = null;
        if (aterrizar({ visibleAntes: true, visible: visibleRef.current, fueraMs })) requestAnimationFrame(() => abajo(false));
      }
    });
    return () => s.remove();
  }, [abajo]);
  /* lo que acabo de escribir yo lleva abajo aunque estuviera leyendo arriba; lo de Naru, solo si
     estaba abajo (eso lo hace la lista sola: `MANTENER`) */
  /* el último mío que aún no ha confirmado la caja: cambia al mandar uno (desde el compositor, una
     opción, una idea o «Reintentar»), aunque lo que se escribe abajo siga siendo lo último del hilo */
  const mioUltimo = useMemo(() => {
    if (!real) return undefined;
    for (let i = r.items.length - 1; i >= 0; i--) {
      const x = r.items[i]!;
      if (x.clase === "mensaje" && x.quien === "yo" && x.envio !== "hecho") return x.clave;
    }
    return undefined;
  }, [real, r.items]);
  useEffect(() => {
    if (chat.extras.length || chat.escribiendo || mioUltimo) requestAnimationFrame(() => abajo(true));
  }, [chat.extras.length, chat.escribiendo, mioUltimo, abajo]);

  /* modo real: al acercarse arriba, los anteriores (una petición cada vez, y solo tras arrastrar:
     al abrir no se pide nada por estar cerca de arriba con el hilo aún corto) */
  const arrastrado = useRef(false);
  const cargando = useRef(false);
  const { cargarAnteriores, hayAnteriores } = r;
  const anteriores = useCallback(() => {
    if (!real || !arrastrado.current || cargando.current || !hayAnteriores) return;
    cargando.current = true;
    cargarAnteriores()
      .catch(() => {})
      .finally(() => {
        cargando.current = false;
      });
  }, [real, hayAnteriores, cargarAnteriores]);
  const onScroll = useCallback(
    (e: NativeSyntheticEvent<NativeScrollEvent>) => {
      const ne = e.nativeEvent;
      vista.current.y = ne.contentOffset.y;
      vista.current.h = ne.layoutMeasurement.height;
      gesto({ tipo: "scroll", y: ne.contentOffset.y });
      contar();
    },
    [contar],
  );

  const masRef = useRef<VistaRef>(null);

  return (
    <View style={{ flex: 1 }}>
      <MedirCelda.Provider value={medirCelda}>
        <FlatList
          ref={lista}
          data={filas}
          inverted
          keyExtractor={claveFila}
          renderItem={pintarFila}
          CellRendererComponent={CeldaHilo}
          onScroll={onScroll}
          onScrollBeginDrag={() => {
            arrastrado.current = true;
            gesto({ tipo: "empieza" });
            bajando.current = false;
          }}
          onScrollEndDrag={(e) => gesto({ tipo: "suelta", y: e.nativeEvent.contentOffset.y, impulso: Math.abs(e.nativeEvent.velocity?.y ?? 0) > 0.05 })}
          onMomentumScrollEnd={(e) => gesto({ tipo: "para", y: e.nativeEvent.contentOffset.y })}
          onLayout={(e) => {
            vista.current.h = e.nativeEvent.layout.height;
            contar();
          }}
          scrollEventThrottle={32}
          maintainVisibleContentPosition={leyendo ? QUIETO : SEGUIR}
          onEndReached={anteriores}
          onEndReachedThreshold={0.5}
          initialNumToRender={20}
          maxToRenderPerBatch={10}
          windowSize={11}
          automaticallyAdjustKeyboardInsets={false}
          keyboardDismissMode="interactive"
          showsVerticalScrollIndicator={false}
          showsHorizontalScrollIndicator={false}
          /* invertida: el relleno de arriba queda abajo en pantalla (bajo el compositor) y al revés */
          contentContainerStyle={{ paddingTop: relleno, paddingBottom: ins.top + CROMO.cabecera, paddingHorizontal: 16 }}
        />
      </MedirCelda.Provider>

      {real && items.length === 0 ? <ChatVacio arriba={ins.top + CROMO.cabecera} abajo={relleno} /> : null}
      <Animated.View pointerEvents="box-none" style={[StyleSheet.absoluteFill, { zIndex: 25 }, pila]}>
      {/* fundido hasta abajo: solo los 24 pt bajo la barra de pestañas son del color del fondo */}
      <VeloAbajo alto={abajoBarras + 24} opaco={CROMO.tabsAbajo} />

      {normal || enNavegador ? <BarrasDeshacer abajo={abajoBarras} onAlto={setAltoBarras} /> : null}
      {hayMazo ? (
        enNavegador ? (
          <Mazo abajo={abajoMazo} altoMax={altoMaxMazo} onAlto={setAltoMazo} piezas={pzNav.mazo} indice={indiceNav} setIndice={setIndiceNav} />
        ) : (
          <Mazo abajo={abajoMazo} altoMax={altoMaxMazo} onAlto={setAltoMazo} />
        )
      ) : null}

      {debajo > 0 ? (
        <View pointerEvents="box-none" style={{ position: "absolute", left: 0, right: 0, bottom: abajoMazo + (mazo ? mazo + 4 : 0), alignItems: "center", zIndex: 27 }}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${debajo} ${debajo === 1 ? "mensaje" : "mensajes"} más abajo. Ir al último`}
            accessibilityLiveRegion="polite"
            onPress={() => abajo(true)}
            style={{ minHeight: 44, justifyContent: "center" }}
          >
            <View style={[{ height: 32, paddingLeft: 14, paddingRight: 10, borderRadius: 16, backgroundColor: t.btn1, flexDirection: "row", alignItems: "center", gap: 4 }, SOMBRA.e1]}>
              <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "500", color: t.btn1T }}>
                {debajo} {debajo === 1 ? "mensaje" : "mensajes"}
              </Text>
              <Icono n="down" size={16} trazo={2} color={t.btn1T} />
            </View>
          </Pressable>
        </View>
      ) : null}

      <View style={{ position: "absolute", left: 16, right: 16, bottom: abajoComp, zIndex: 25 }}>
        <Cristal radio={R.compositor}>
          <Compositor
            key={real ? "real" : `${variante}-${version}`}
            inicial={
              !real && variante === "compositor"
                ? "Sí, porfa. Hazme fichas de los temas 1 a 4, pero céntrate en el 3, que es el que peor llevo. Y si puedes, mira si en el campus hay exámenes de otros años y dime qué tipo de preguntas suelen caer."
                : undefined
            }
            /* en real, parar corta el turno en curso (`POST /api/tareas/actual/parar`) */
            ocupado={real ? r.puedeParar && estadoTurno(r, reloj) === "ocupado" : variante === "escribiendo" || (normal && !!chat.estado)}
            onEnviar={
              real
                ? (texto) => {
                    if (!adj.resumen.puede) return;
                    void r.enviar(texto, adj.resumen.listos);
                    adj.vaciar();
                  }
                : chat.enviar
            }
            onParar={real ? r.parar : chat.parar}
            pararTarea={
              !real && conducida ? { label: `Parar la tarea ${nombreSitio(conducida.sitio).en}`, onPress: () => acciones.parar(conducida.id) } : undefined
            }
            masRef={masRef}
            adjuntar={!real || !!cliente}
            dictar={!real || !!cliente}
            onDictar={real ? () => void dictado.micro() : undefined}
            grabando={real && dictado.estado.fase === "grabando" ? <BarraGrabacion d={dictado} /> : undefined}
            encima={
              real ? (
                <>
                  <FilaAdjuntos adj={adj} />
                  {dictado.estado.fase === "reposo" ? <ChipPegar p={pegar} /> : null}
                  <LineaDictado d={dictado} />
                </>
              ) : undefined
            }
            listo={real && adj.lista.length > 0}
            onCambio={(v) => {
              textoComp.current = v;
            }}
            onFoco={(f) => {
              if (f && real) void pegar.sondear();
            }}
            bloqueado={real && !adj.resumen.puede}
            insertar={insertar}
            onMas={() =>
              real ? setHojaAdjuntar(true) : menu(masRef, [
                { label: "Foto", icono: "photo" },
                { label: "Archivo", icono: "file" },
                { label: "Enunciado del campus", icono: "book" },
              ], () => {})
            }
            onAlto={setAltoComp}
          />
        </Cristal>
      </View>
      {real ? <HojaAdjuntar visible={hojaAdjuntar} onCerrar={() => setHojaAdjuntar(false)} onElegir={(o) => void adj.elegir(o)} /> : null}
      </Animated.View>
    </View>
  );
}

/* ---------- navegador en tu ordenador (§4.3, §4.4) ---------- */

/** Piezas que van al hilo y al mazo: una sola va al hilo; varias a la vez, todas al mazo. */
function piezasNavegador(n: EstadoNavegador, pendientes: readonly string[]): { enHilo: Necesidad | null; mazo: PiezaMazo[] } {
  const pieza =
    n.tareas.map((t) => t.necesidad).find((x): x is Necesidad => !!x && x.tipo !== "aprobacion" && x.tipo !== "control" && !n.respuestas[x.id]) ?? null;
  const aprob: PiezaMazo[] = [];
  for (const id of n.aprobaciones) {
    const ap = idAprobacion(id);
    if (!ap || !pendientes.includes(ap)) continue;
    // La aprobación que pide una tarea lleva su enlace y su caducidad.
    const t = n.tareas.find((x) => x.necesidad?.aprobacion_id === id);
    aprob.push(t?.necesidad ? { k: "aprobacion", id: ap, tarea: t, caduca: t.necesidad.caduca } : { k: "aprobacion", id: ap });
  }
  if (pieza && aprob.length) return { enHilo: null, mazo: [{ k: "necesidad", n: pieza }, ...aprob] };
  return { enHilo: pieza, mazo: aprob };
}

/** Demo: lo que pides y lo que contesta Naru antes de cada tarea del hilo, en orden. */
const PETICIONES_DEMO: [string, string][] = [
  ["¿Me entregas la práctica del Lab 8 en el campus?", "Voy. La subo desde tu ordenador y te pido el visto bueno antes de entregar."],
  ["Y luego mira mis notas", "Hecho. Empiezo cuando acabe con la entrega."],
];

function deSitio(sitio: string) {
  return `de ${nombreSitio(sitio).nombre}`.replace("de el ", "del ");
}

function itemsNavegador(n: EstadoNavegador, acc: AccionesNavegador, enHilo: Necesidad | null, visibles: ReadonlySet<string>): Item[] {
  const b = (id: string, yo: boolean, t: string): Item => ({ k: "b", id, yo, t });
  const o = (id: string, nodo: ReactNode): Item => ({ k: "otro", id, nodo });
  const tarjeta = (t: Tarea, tras?: string) => (
    <TarjetaNavegador tarea={t} fotograma={n.fotogramas[t.id] ?? null} conexion={n.conexion} tras={tras} enPantalla={visibles.has(`tarea-${t.id}`)} />
  );
  const otraVez = (t: Tarea) => <Enlace onPress={() => acc.reintentar(t.id)}>Volver a intentarlo</Enlace>;
  const items: Item[] = [{ k: "dia", t: "Hoy a las 18:50" }];
  n.tareas.forEach((t, i) => {
    const p = PETICIONES_DEMO[i];
    if (p) items.push(b(`v${2 * i + 1}`, true, p[0]), b(`v${2 * i + 2}`, false, p[1]));
    // Los intentos parados de la primera tarea se quedan encima de ella.
    if (i === 0)
      n.anteriores.forEach((x, j) => {
        items.push(o(`ant-${j}`, tarjeta(x)));
        const titulo = x.estado === "no_aprobada" ? "No la aprobaste" : x.estado === "fallida" ? "Falló" : "Has parado la tarea";
        items.push(o(`ant-l-${j}`, <LineaHilo icono={x.estado === "fallida" ? "alert" : x.estado === "no_aprobada" ? "slash" : "hand"} titulo={titulo} sub="Lo has vuelto a intentar" />));
      });
    const anterior = i > 0 ? n.tareas[i - 1] : undefined;
    items.push(o(`tarea-${t.id}`, tarjeta(t, anterior ? `la ${deSitio(anterior.sitio)}` : undefined)));
  });
  const ids = new Set(n.tareas.map((t) => t.id));
  for (const [id, { n: p }] of Object.entries(n.respuestas)) {
    if (ids.has(p.tarea_id)) items.push(o(`resp-${id}`, <PiezaPregunta n={p} />));
  }
  if (enHilo) items.push(o(`nec-${enHilo.id}`, <PiezaNecesidad n={enHilo} />));
  for (const id of n.aprobaciones) {
    const ap = idAprobacion(id);
    if (ap) items.push(o(`ap-nav-${ap}`, <FilaAprobacion id={ap} />));
  }
  n.tareas.forEach((t, i) => {
    if (i > 0) {
      if (t.estado === "parada") items.push(o(`parada-${t.id}`, <LineaHilo icono="hand" titulo={`Has parado la tarea ${deSitio(t.sitio)}`} derecha={otraVez(t)} />));
      return;
    }
    // La primera tarea del hilo, con su resultado de demo.
    if (t.estado === "parada") items.push(o("parada", <LineaHilo icono="hand" titulo="Has parado la tarea" derecha={otraVez(t)} />));
    if (t.estado === "no_aprobada")
      items.push(o("noap", <LineaHilo icono="slash" titulo="No he entregado la práctica del Lab 8" sub="No lo has aprobado" derecha={otraVez(t)} />));
    if (t.estado === "fallida") items.push(o("falla", <LineaHilo icono="alert" tono="mal" titulo="No he podido terminar" sub={t.motivo} derecha={otraVez(t)} />));
    if (t.estado === "hecha") {
      items.push(b("v5", false, "Entregada. El campus la da por recibida."));
      items.push(o("res", <LineaHilo icono="ok" tono="ok" titulo="Entrega del Lab 8" sub="Fuente: Campus virtual · APRNS · Entregas" derecha={<Enlace>Ver</Enlace>} />));
    }
  });
  return items;
}

/**
 * Modo real: la tarjeta de cada tarea del navegador en su sitio del hilo (tras lo anterior a su
 * inicio) y, al pararla, «Has parado la tarea · Volver a intentarlo».
 */
function conTareasReales(items: Item[], mensajes: readonly { clave: string; creado?: string }[], n: EstadoNavegador, acc: AccionesNavegador, visibles: ReadonlySet<string>): Item[] {
  if (!n.activo || !capacidadesUI(false).navegador) return items;
  const horas = new Map<string, number>();
  for (const m of mensajes) {
    const t = m.creado ? Date.parse(m.creado) : NaN;
    if (!Number.isNaN(t)) horas.set(m.clave, t);
  }
  const porId = new Map(n.tareas.map((t) => [t.id, t]));
  const fuera = colocarTareas<Item>(
    items,
    (x) => (x.k === "b" ? (horas.get(x.id) ?? null) : null),
    (x) => x.k === "escribiendo",
    n.tareas,
    (x) => {
      const t = porId.get(x.id)!;
      return {
        k: "otro",
        id: `tarea-${t.id}`,
        nodo: <TarjetaNavegador tarea={t} fotograma={n.fotogramas[t.id] ?? null} conexion={n.conexion} enPantalla={visibles.has(`tarea-${t.id}`)} />,
      };
    },
  );
  for (const t of n.tareas) {
    if (t.estado !== "parada") continue;
    const i = fuera.findIndex((x) => x.k === "otro" && x.id === `tarea-${t.id}`);
    fuera.splice(i + 1, 0, {
      k: "otro",
      id: `parada-${t.id}`,
      nodo: <LineaHilo icono="hand" titulo="Has parado la tarea" derecha={<Enlace onPress={() => acc.reintentar(t.id)}>Volver a intentarlo</Enlace>} />,
    });
  }
  return fuera;
}

/** ¿Tapa el teclado las pestañas? Lo usa Principal para esconderlas. */
export function useTecladoVisible() {
  const [v, setV] = useState(false);
  useEffect(() => {
    const a = Keyboard.addListener("keyboardWillShow", () => setV(true));
    const b = Keyboard.addListener("keyboardWillHide", () => setV(false));
    return () => {
      a.remove();
      b.remove();
    };
  }, []);
  return v;
}
