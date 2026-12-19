/**
 * Mantener pulsada una burbuja: «Copiar» (siempre la primera), «Seleccionar texto» y, en
 * una respuesta de la secre ya cerrada, «Esto falló». Marcar pide un motivo opcional, lo
 * apunta en tu ordenador (`POST /api/chat/fallos`) y deja bajo la burbuja «Apuntado como
 * fallo · Deshacer». La secre no contesta nada en el chat. VoiceOver tiene las mismas
 * acciones en el rotor.
 */
import * as Clipboard from "expo-clipboard";
import Constants from "expo-constants";
import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, useState, type ReactNode, type RefObject } from "react";
import { AppState, Modal, Pressable, ScrollView, Text, TextInput, View, type AccessibilityActionInfo } from "react-native";

import { Servidor, SinRed } from "../../api/errores";
import {
  accionTrasDeshacerFallido,
  accionTrasMarcar,
  debeRecargarFallos,
  limpiarMotivo,
  lineaFallo,
  MAX_MOTIVO,
  reducirFallos,
  sePuedeMarcar,
  type EstadoFallo,
  type Fallos,
} from "../../estado/fallos";
import { useClienteReal, useInstancia } from "../../estado/real";
import { useNav } from "../../navegacion";
import { useTema } from "../../tema/apariencia";
import { R } from "../../tema/tokens";
import { alSoltar, Boton, F } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { useEnlaces } from "../../ui/Markdown";
import { useMenu, type VistaRef } from "../../ui/menu";
import { contenidoBurbuja, COPIAR, FALLO, itemsBurbuja, pistaBurbuja, SELECCIONAR } from "./accionesBurbuja";

/** Lo que la burbuja necesita para el gesto: su ancla, la pulsación larga y las acciones de VoiceOver. */
export type Mantener = {
  ref: RefObject<VistaRef | null>;
  onLongPress: () => void;
  acciones: AccessibilityActionInfo[];
  onAccion: (nombre: string) => void;
  /** la pista de VoiceOver, solo con lo que se puede hacer */
  pista: string | undefined;
};

type CtxFallos = { fallos: Fallos; marcar: (seq: number, motivo?: string) => void; deshacer: (seq: number) => void };
const FallosCtx = createContext<CtxFallos | null>(null);

const nuevoUid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

function versionApp(): string | undefined {
  const c = Constants.expoConfig;
  const v = [c?.version, c?.ios?.buildNumber ? `(${c.ios.buildNumber})` : null].filter(Boolean).join(" ");
  return v ? v.slice(0, 40) : undefined;
}

function textoError(e: unknown): string {
  if (e instanceof SinRed) return "No llego a tu ordenador. Prueba otra vez.";
  if (e instanceof Servidor && e.estado === 404) return "Tu ordenador no reconoce esta respuesta. No se ha apuntado.";
  return "No he podido apuntarlo. Prueba otra vez.";
}

/** Solo en el modo real: sin cliente, la burbuja ofrece copiar y seleccionar, nada más. */
export function FallosProvider({ children }: { children: ReactNode }) {
  const cliente = useClienteReal();
  const { conectado } = useInstancia();
  const [fallos, dispatch] = useReducer(reducirFallos, {} as Fallos);
  const actual = useRef(fallos);
  actual.current = fallos;
  /* lo que responde un cliente anterior (re-emparejar) ya no es de esta caja */
  const clienteVivo = useRef(cliente);
  clienteVivo.current = cliente;
  const delMismo = useCallback((c: typeof cliente, f: () => void) => {
    if (clienteVivo.current === c) f();
  }, []);

  /* re-emparejar cambia el cliente sin desmontar esto: las marcas eran de la caja anterior */
  const previo = useRef(cliente);
  useEffect(() => {
    if (previo.current !== cliente) dispatch({ tipo: "reiniciar" });
    previo.current = cliente;
  }, [cliente]);

  /* volver a pedir lo apuntado al recuperar la conexión o al volver a primer plano */
  const [activa, setActiva] = useState(AppState.currentState === "active");
  useEffect(() => {
    const sub = AppState.addEventListener("change", (s) => setActiva(s === "active"));
    return () => sub.remove();
  }, []);
  const [pedir, setPedir] = useState(0);
  const vista = useRef({ conectado, activa });
  useEffect(() => {
    const antes = vista.current;
    vista.current = { conectado, activa };
    if (debeRecargarFallos(antes, vista.current)) setPedir((n) => n + 1);
  }, [conectado, activa]);

  useEffect(() => {
    if (!cliente) return;
    let vivo = true;
    cliente
      .fallos()
      .then((r) => vivo && dispatch({ tipo: "servidor", activos: r.fallos ?? [] }))
      .catch(() => {}); /* sin red o una caja sin esta ruta: se repite al reconectar; se marca igual y el servidor deduplica */
    return () => {
      vivo = false;
    };
  }, [cliente, pedir]);

  const marcar = useCallback(
    (seq: number, motivo?: string) => {
      if (!cliente || !sePuedeMarcar(actual.current[seq])) return;
      const uid = nuevoUid();
      dispatch({ tipo: "enviar", seq, uid });
      cliente
        .marcarFallo({ uid, seq, ...(motivo ? { motivo } : {}), ...(versionApp() ? { version_app: versionApp() } : {}) })
        .then((r) =>
          delMismo(cliente, () => {
            if (r.estado !== "deshecho") alSoltar("firme");
            dispatch(accionTrasMarcar(seq, r));
          }),
        )
        .catch((e) => delMismo(cliente, () => dispatch({ tipo: "error", seq, texto: textoError(e) })));
    },
    [cliente, delMismo],
  );

  const deshacer = useCallback(
    (seq: number) => {
      const f = actual.current[seq];
      if (!cliente || f?.st !== "activo") return;
      dispatch({ tipo: "deshacer", seq });
      cliente
        .deshacerFallo(f.id, nuevoUid())
        .then(() => delMismo(cliente, () => dispatch({ tipo: "deshecho", seq })))
        .catch((e) => delMismo(cliente, () => dispatch(accionTrasDeshacerFallido(seq, e))));
    },
    [cliente, delMismo],
  );

  const valor = useMemo(() => (cliente ? { fallos, marcar, deshacer } : null), [cliente, fallos, marcar, deshacer]);
  return <FallosCtx.Provider value={valor}>{children}</FallosCtx.Provider>;
}

type Hoja = { tipo: "motivo"; onApuntar: (motivo?: string) => void } | { tipo: "seleccion"; texto: string };
const HojasCtx = createContext<((h: Hoja) => void) | null>(null);

/**
 * Las hojas de «Seleccionar texto» y «Esto falló», fuera del hilo. Montadas dentro de una fila
 * del `ScrollView` del chat, el respondedor de React las trata como parte de él: con el teclado
 * abierto (el motivo), el primer toque en «Apuntar» solo cerraba el teclado.
 */
export function HojasBurbujaProvider({ children }: { children: ReactNode }) {
  const [hoja, setHoja] = useState<Hoja | null>(null);
  const cerrar = useCallback(() => setHoja(null), []);
  return (
    <HojasCtx.Provider value={setHoja}>
      {children}
      {hoja?.tipo === "motivo" ? (
        <HojaMotivo
          onCancelar={cerrar}
          onApuntar={(motivo) => {
            setHoja(null);
            hoja.onApuntar(motivo);
          }}
        />
      ) : null}
      {hoja?.tipo === "seleccion" ? <HojaSeleccion texto={hoja.texto} onCerrar={cerrar} /> : null}
    </HojasCtx.Provider>
  );
}

const ENLACE = "enlace:";

/**
 * El gesto de una burbuja y lo que va debajo de ella. `seq`: el de una respuesta de la secre
 * que se puede marcar (`seqMarcable`); sin él, solo copiar y seleccionar. `esMarkdown`: la
 * burbuja pinta Markdown (la secre); lo del usuario se copia tal cual.
 */
export function useAccionesBurbuja(texto: string, seq: number | undefined, esMarkdown: boolean): { mantener: Mantener; debajo: ReactNode } {
  const ref = useRef<VistaRef | null>(null);
  const menu = useMenu();
  const ctx = useContext(FallosCtx);
  const abrirHoja = useContext(HojasCtx);
  const estado: EstadoFallo | undefined = seq !== undefined && ctx ? ctx.fallos[seq] : undefined;
  const marcable = seq !== undefined && !!ctx && sePuedeMarcar(estado);
  const hayTexto = texto.length > 0;
  /* la burbuja es un solo elemento de VoiceOver: sus enlaces van como acciones */
  const { copiar, enlaces } = useMemo(() => contenidoBurbuja(texto, esMarkdown), [texto, esMarkdown]);
  const { abrir } = useEnlaces();

  const pedirMotivo = useCallback(() => {
    if (seq !== undefined && ctx) abrirHoja?.({ tipo: "motivo", onApuntar: (motivo) => ctx.marcar(seq, motivo) });
  }, [seq, ctx, abrirHoja]);

  const hacer = useCallback(
    (nombre: string) => {
      if (nombre === COPIAR) {
        void Clipboard.setStringAsync(copiar).then(() => alSoltar("firme"));
      } else if (nombre === SELECCIONAR) abrirHoja?.({ tipo: "seleccion", texto: copiar });
      else if (nombre === FALLO) pedirMotivo();
      else if (nombre.startsWith(ENLACE)) {
        const e = enlaces[Number(nombre.slice(ENLACE.length))];
        if (e) void abrir(e.url);
      }
    },
    [copiar, abrirHoja, pedirMotivo, enlaces, abrir],
  );

  const onLongPress = useCallback(() => {
    const items = itemsBurbuja({ hayTexto, conFallo: seq !== undefined && !!ctx, marcable });
    if (items.length) menu(ref, items, (i) => hacer(items[i]?.label ?? ""));
  }, [hayTexto, seq, ctx, marcable, menu, hacer]);

  const acciones = useMemo<AccessibilityActionInfo[]>(
    () => [
      ...enlaces.map((e, i) => ({ name: `${ENLACE}${i}`, label: `Abrir enlace: ${e.texto}` })),
      ...(hayTexto
        ? [
            { name: COPIAR, label: COPIAR },
            { name: SELECCIONAR, label: SELECCIONAR },
          ]
        : []),
      ...(marcable ? [{ name: FALLO, label: FALLO }] : []),
    ],
    [hayTexto, marcable, enlaces],
  );
  const pista = pistaBurbuja({ hayTexto, marcable });

  const debajo = seq !== undefined && ctx ? <LineaFallo estado={estado} deshacer={() => ctx.deshacer(seq)} reintentar={pedirMotivo} /> : null;
  return { mantener: { ref, onLongPress, acciones, onAccion: hacer, pista }, debajo };
}

/** «Apuntado como fallo · Deshacer», discreta y alineada con la burbuja de la secre. */
function LineaFallo({ estado, deshacer, reintentar }: { estado: EstadoFallo | undefined; deshacer: () => void; reintentar: () => void }) {
  const t = useTema();
  const nav = useNav();
  const l = lineaFallo(estado);
  if (!l || (estado?.st === "error" && !l.texto)) return null;
  const color = l.tono === "mal" ? t.hot : t.t2;
  return (
    <View accessibilityLiveRegion="polite" style={{ flexDirection: "row", alignItems: "center", gap: 6, marginTop: 2, marginLeft: 14, minHeight: 32 }}>
      <Icono n={l.tono === "mal" ? "alert" : "bandera"} size={14} color={color} />
      <Text style={[F.nota, { color, flexShrink: 1 }]} accessibilityLabel={l.deshacer && l.tono === "normal" ? "Respuesta apuntada como fallo" : l.texto}>
        {l.texto}
      </Text>
      {l.deshacer || l.tono === "mal" ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={l.deshacer ? "Deshacer: quitar la marca de fallo" : "Volver a intentarlo"}
          onPress={l.deshacer ? deshacer : reintentar}
          hitSlop={8}
          style={{ minHeight: 32, justifyContent: "center", paddingHorizontal: 4 }}
        >
          <Text style={[F.nota, { color: t.acc, fontWeight: "600" }]}>{l.deshacer ? "Deshacer" : "Reintentar"}</Text>
        </Pressable>
      ) : null}
      {/* tu ordenador ha preparado el informe para GitHub (contratos §7): se ve y se manda en «Informar de un fallo» */}
      {estado?.st === "activo" && l.tono === "normal" ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Informar de este fallo en GitHub"
          onPress={() => nav.navigate("Informes")}
          hitSlop={8}
          style={{ minHeight: 32, justifyContent: "center", paddingHorizontal: 4 }}
        >
          <Text style={[F.nota, { color: t.acc, fontWeight: "600" }]}>Informar</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

function CabeceraHoja({ titulo, izquierda, derecha }: { titulo: string; izquierda: ReactNode; derecha?: ReactNode }) {
  const t = useTema();
  return (
    <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", padding: 8 }}>
      <View style={{ minWidth: 90 }}>{izquierda}</View>
      <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1, fontWeight: "600" }]}>
        {titulo}
      </Text>
      <View style={{ minWidth: 90, alignItems: "flex-end" }}>{derecha}</View>
    </View>
  );
}

function TextoHoja({ children, onPress, label, fuerte }: { children: string; onPress: () => void; label?: string; fuerte?: boolean }) {
  const t = useTema();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
      <Text style={{ color: t.acc, fontWeight: fuerte ? "600" : "400", fontSize: 17 }}>{children}</Text>
    </Pressable>
  );
}

/** El motivo, opcional. Nada sale hasta «Apuntar». */
function HojaMotivo({ onCancelar, onApuntar }: { onCancelar: () => void; onApuntar: (motivo?: string) => void }) {
  const t = useTema();
  const [motivo, setMotivo] = useState("");
  const apuntar = () => onApuntar(limpiarMotivo(motivo));
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={onCancelar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <CabeceraHoja titulo={FALLO} izquierda={<TextoHoja onPress={onCancelar}>Cancelar</TextoHoja>} derecha={<TextoHoja fuerte onPress={apuntar}>Apuntar</TextoHoja>} />
        <View style={{ paddingHorizontal: 20, paddingTop: 8, gap: 12 }}>
          <Text style={[F.apoyo, { color: t.t2 }]}>Lo apunto para revisarlo. La secre no te contestará.</Text>
          <TextInput
            value={motivo}
            onChangeText={setMotivo}
            placeholder="Qué ha fallado (opcional)"
            placeholderTextColor={t.t3}
            accessibilityLabel="Motivo del fallo, opcional"
            autoFocus
            maxLength={MAX_MOTIVO}
            multiline
            submitBehavior="submit"
            returnKeyType="done"
            onSubmitEditing={apuntar}
            style={[F.cuerpo, { color: t.t1, backgroundColor: t.bs, borderRadius: R.campo, paddingHorizontal: 14, paddingTop: 12, paddingBottom: 12, minHeight: 88, textAlignVertical: "top" }]}
          />
          <Text style={[F.nota, { color: t.t3, textAlign: "right" }]} accessibilityLabel={`${motivo.length} de ${MAX_MOTIVO} caracteres`}>
            {motivo.length}/{MAX_MOTIVO}
          </Text>
          <Boton tipo="pri" icono="bandera" onPress={apuntar} label="Apuntar como fallo">
            Apuntar
          </Boton>
        </View>
      </View>
    </Modal>
  );
}

/**
 * El texto entero, para seleccionar el trozo que quieras con los tiradores del sistema.
 * Un campo de solo lectura: en iOS un `Text` solo deja copiarlo entero.
 */
function HojaSeleccion({ texto, onCerrar }: { texto: string; onCerrar: () => void }) {
  const t = useTema();
  const [copiado, setCopiado] = useState(false);
  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={onCerrar}>
      <View style={{ flex: 1, backgroundColor: t.bg }}>
        <CabeceraHoja
          titulo={SELECCIONAR}
          izquierda={
            <TextoHoja
              label={copiado ? "Copiado" : "Copiar todo el texto"}
              onPress={() =>
                void Clipboard.setStringAsync(texto).then(() => {
                  alSoltar("firme");
                  setCopiado(true);
                })
              }
            >
              {copiado ? "Copiado" : "Copiar todo"}
            </TextoHoja>
          }
          derecha={<TextoHoja fuerte onPress={onCerrar}>Listo</TextoHoja>}
        />
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40 }} keyboardDismissMode="interactive">
          <TextInput
            value={texto}
            readOnly
            multiline
            scrollEnabled={false}
            contextMenuHidden={false}
            accessibilityLabel="Texto de la respuesta"
            style={[F.cuerpo, { color: t.t1, padding: 0 }]}
          />
        </ScrollView>
      </View>
    </Modal>
  );
}
