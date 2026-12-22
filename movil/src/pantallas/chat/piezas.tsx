import { normalizarCodigo, type Verificacion } from "../../api/chat";
import type { VistaRef } from "../../ui/menu";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AppState, Pressable, Text, TextInput, View } from "react-native";
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withDelay, withRepeat, withSequence, withTiming } from "react-native-reanimated";

import { NOMBRE, NOMBRE_TITULO } from "../../datos/demo";
import { anadirDictado } from "../../estado/dictado";
import { useChat } from "../../estado/chat";
import { corteVisible, inicioRevelado, revelar, type Revelado } from "../../estado/revelado";
import { useTema } from "../../tema/apariencia";
import { R } from "../../tema/tokens";
import { Baldosa, Boton, F, Interruptor, Tarjeta, Pulsable, VeloPulsado, alSoltar, type Haptica } from "../../ui/base";
import { botonesCompositor, CAMPO } from "../../ui/compositor";
import { Icono, type NombreIcono } from "../../ui/Icono";
import { analizarVivo, recortar, vacioVivo, type Vivo } from "../../ui/markdown";
import { Markdown } from "../../ui/Markdown";
import type { Mantener } from "./Fallo";

/**
 * Burbujas: se ajustan al texto (78 % como mucho), píldora de radio 21 en una línea y sin cola.
 * Los turnos se separan con aire en el hilo, no con la forma (feedback de la persona, jueves 10 de diciembre).
 */
export const ANCHO_HILO = { width: "78%", maxWidth: 300 } as const;

export function Burbuja({ yo, texto, children, mantener }: { yo: boolean; texto?: string; cont: boolean; children?: ReactNode; mantener?: Mantener }) {
  const t = useTema();
  const estilo = {
    maxWidth: "78%",
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: 21,
    borderCurve: "continuous",
    alignSelf: yo ? "flex-end" : "flex-start",
    backgroundColor: yo ? t.bn : t.bs,
  } as const;
  const cuerpo = children ?? <Text style={[F.cuerpo, { color: yo ? t.bnT : t.t1 }]}>{texto}</Text>;
  if (!mantener) return <View style={estilo}>{cuerpo}</View>;
  /* mantener pulsado: «Copiar», «Seleccionar texto» y, en la secre, «Esto falló» (`chat/Fallo`).
     Los enlaces de dentro conservan su propia pulsación larga. */
  return (
    <Pressable
      ref={mantener.ref}
      onLongPress={mantener.onLongPress}
      delayLongPress={380}
      accessibilityActions={mantener.acciones}
      onAccessibilityAction={(e) => mantener.onAccion(e.nativeEvent.actionName)}
      accessibilityHint={mantener.pista}
      style={estilo}
    >
      {cuerpo}
    </Pressable>
  );
}

/** Cuánto dura el fundido de lo recién revelado. */
const FUNDIDO_MS = 140;
/** Como mucho 20 repintados por segundo mientras se revela: el Markdown entero se vuelve a montar en cada uno. */
const REPINTAR_MS = 50;

/**
 * La burbuja de Naru. Si nace mientras se escribe (`vivo`), revela su texto con
 * suavidad (`estado/revelado`) hasta alcanzarlo, también tras el `final`: es la
 * misma burbuja (misma clave) de principio a fin. Lo recién revelado entra con
 * un fundido corto. Del historial, o con «Reducir movimiento», el texto tal cual.
 */
export function BurbujaNaru({ texto, vivo, cont, mantener }: { texto: string; vivo?: boolean; cont: boolean; mantener?: Mantener }) {
  const t = useTema();
  const quieto = useReducedMotion();
  const animar = useRef(!!vivo && !quieto);
  const r = useRef<Revelado>({ n: 0, v: 0, para: 0 });
  const previo = useRef("");
  const fresco = useRef({ desde: 0, hasta: 0 });
  const [, repintar] = useState(0);
  /* mientras crece, solo se vuelve a leer el bloque abierto (`analizarVivo`) */
  const vivoMd = useRef<Vivo>(vacioVivo());
  const bloques = useMemo(() => {
    vivoMd.current = analizarVivo(vivoMd.current, texto);
    return vivoMd.current.bloques;
  }, [texto]);
  if (previo.current !== texto) {
    const inicio = inicioRevelado(previo.current, texto, r.current.n);
    if (inicio < r.current.n) r.current = { n: inicio, v: 0, para: inicio };
    previo.current = texto;
  }
  useEffect(() => {
    if (!animar.current) return;
    let id = 0;
    let antes = performance.now();
    let pintado = 0;
    /* lo que se enseñó en el último repintado: el fundido va desde ahí */
    let corteAntes = corteVisible(texto, r.current.n);
    let fin: ReturnType<typeof setTimeout> | undefined;
    const tick = (ahora: number) => {
      r.current = revelar(r.current, texto.length, ahora - antes);
      antes = ahora;
      const corte = corteVisible(texto, r.current.n);
      const acabado = r.current.n >= texto.length;
      if (corte !== corteAntes && (acabado || ahora - pintado >= REPINTAR_MS)) {
        if (ahora >= fresco.current.hasta) fresco.current = { desde: corteAntes, hasta: ahora + FUNDIDO_MS };
        corteAntes = corte;
        pintado = ahora;
        repintar((x) => x + 1);
      }
      if (r.current.n < texto.length) id = requestAnimationFrame(tick);
      else fin = setTimeout(() => repintar((x) => x + 1), FUNDIDO_MS);
    };
    id = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(id);
      if (fin) clearTimeout(fin);
    };
  }, [texto]);
  const corte = animar.current ? corteVisible(texto, r.current.n) : texto.length;
  const desde = animar.current && performance.now() < fresco.current.hasta ? Math.min(fresco.current.desde, corte) : corte;
  /* el Markdown se lee del texto entero y se corta por lo revelado: no asoman asteriscos */
  const visibles = corte < texto.length || desde < corte ? recortar(bloques, corte, desde) : bloques;
  return (
    <Burbuja yo={false} cont={cont} mantener={mantener}>
      <Markdown bloques={visibles} color={t.t1} />
    </Burbuja>
  );
}

/** «Escribiendo»: tres puntos en una burbuja de Naru. */
export function Escribiendo({ cont }: { cont: boolean }) {
  const t = useTema();
  return (
    <Burbuja yo={false} cont={cont}>
      <View accessibilityLabel={`${NOMBRE_TITULO} está escribiendo`} accessibilityLiveRegion="polite" style={{ flexDirection: "row", gap: 4, alignItems: "center", height: 22 }}>
        {[0, 1, 2].map((i) => (
          <Punto key={i} retraso={i * 150} color={t.t2} />
        ))}
      </View>
    </Burbuja>
  );
}

function Punto({ retraso, color }: { retraso: number; color: string }) {
  const v = useSharedValue(0);
  useEffect(() => {
    v.value = withDelay(retraso, withRepeat(withSequence(withTiming(1, { duration: 300 }), withTiming(0, { duration: 300 }), withTiming(0, { duration: 400 })), -1));
  }, [v, retraso]);
  const st = useAnimatedStyle(() => ({ opacity: 0.35 + 0.65 * v.value, transform: [{ translateY: -3 * v.value }] }));
  return <Animated.View style={[{ width: 8, height: 8, borderRadius: 4, backgroundColor: color }, st]} />;
}

export function DiaSep({ texto }: { texto: string }) {
  return (
    <Text style={[F.hora, { alignSelf: "center" }]} accessibilityRole="header">
      <TextoT2>{texto}</TextoT2>
    </Text>
  );
}
function TextoT2({ children }: { children: ReactNode }) {
  const t = useTema();
  return <Text style={{ color: t.t2 }}>{children}</Text>;
}

/** «2 pasos: leí el campus y tu correo», plegable. */
export function Pasos() {
  const t = useTema();
  const [abierto, setAbierto] = useState(false);
  return (
    <View style={{ alignSelf: "flex-start" }}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: abierto }}
        onPress={() => setAbierto((v) => !v)}
        style={{ flexDirection: "row", gap: 6, alignItems: "center", minHeight: 44, paddingHorizontal: 6 }}
      >
        <View style={{ transform: [{ rotate: abierto ? "90deg" : "0deg" }] }}>
          <Icono n="chev" size={16} color={t.t2} />
        </View>
        <Text style={[F.nota, { color: t.t2 }]}>2 pasos: leí el campus y tu correo</Text>
      </Pressable>
      {abierto ? (
        <View style={{ gap: 6, paddingLeft: 28, paddingRight: 10, paddingBottom: 4 }}>
          <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
            <Icono n="book" size={16} color={t.t2} />
            <Text style={[F.nota, { color: t.t2 }]}>Leí el enunciado del Lab 8 en el campus</Text>
          </View>
          <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
            <Icono n="env" size={16} color={t.t2} />
            <Text style={[F.nota, { color: t.t2 }]}>Busqué tu último hilo con la profesora</Text>
          </View>
        </View>
      ) : null}
    </View>
  );
}

/* ---------- filas compactas del hilo: aprobación en su sitio y líneas de resultado ---------- */

export function LineaHilo({
  icono,
  tono,
  titulo,
  sub,
  derecha,
  onPress,
  peligro,
}: {
  icono: NombreIcono;
  tono?: "ok" | "mal";
  titulo: string;
  sub?: string;
  derecha?: ReactNode;
  onPress?: () => void;
  peligro?: boolean;
}) {
  const t = useTema();
  const contenido = (
    <>
      <Baldosa n={icono} size={32} fondo={t.chip} color={tono === "ok" ? t.acc : tono === "mal" ? t.hot : t.t1} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.apoyoM, { color: peligro ? t.hot : t.t1, fontWeight: "600" }]}>{titulo}</Text>
        {sub ? <Text style={[F.nota, { color: t.t2 }]}>{sub}</Text> : null}
      </View>
      {derecha}
    </>
  );
  const estilo = {
    alignSelf: "flex-start" as const,
    maxWidth: "78%" as const,
    flexDirection: "row" as const,
    gap: 10,
    alignItems: "center" as const,
    paddingVertical: 6,
    paddingLeft: 6,
    paddingRight: derecha ? 6 : 12,
    borderRadius: 20,
    backgroundColor: t.bs,
    minHeight: 44,
  };
  if (onPress)
    return (
      <Pulsable onPress={onPress} radio={20} style={estilo}>
        {contenido}
      </Pulsable>
    );
  return <View style={estilo}>{contenido}</View>;
}

/* ---------- tarjeta de secreto inline (I-08, X-11) ---------- */

/** «Caduca en 4:59» que corre cada segundo, o «Caduca a las 19:50» si falta más de una hora. */
export function CuentaAtras({ hasta, onFin }: { hasta: number; onFin?: () => void }) {
  const t = useTema();
  const [ahora, setAhora] = useState(() => Date.now());
  const resto = Math.max(0, hasta - ahora);
  useEffect(() => {
    if (resto <= 0) return;
    const iv = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(iv);
  }, [resto <= 0]);
  const fin = useRef(false);
  useEffect(() => {
    if (resto <= 0 && !fin.current) {
      fin.current = true;
      onFin?.();
    }
  }, [resto, onFin]);
  const s = Math.ceil(resto / 1000);
  const texto =
    s <= 0
      ? "Ha caducado"
      : s > 3600
        ? `Caduca a las ${new Date(hasta).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}`
        : `Caduca en ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  return (
    <View style={{ flexDirection: "row", gap: 6, alignItems: "center" }}>
      <Icono n="clock" size={16} color={s <= 0 ? t.hot : t.t2} />
      <Text accessibilityLiveRegion={s <= 60 ? "polite" : "none"} style={[F.nota, { color: s <= 0 ? t.hot : t.t2, fontVariant: ["tabular-nums"] }]}>
        {texto}
      </Text>
    </View>
  );
}

/** Lo que Naru pide desde una tarea del navegador: iniciar sesión o un código (§4.4). */
export type PiezaSecreto = {
  tipo: "secreto" | "codigo";
  titulo: string;
  sitio: string;
  caduca: number;
  /** `recordar`: el interruptor «Guardar para la próxima vez» (apagado por defecto) */
  onHecho: (opciones: { recordar: boolean }) => void;
  onCancelar: () => void;
};

/** Una cajita real del backend: `enviar` lleva el valor directo a `POST /api/secretos/<token>`. */
export type SecretoBackend = Verificacion & {
  titulo: string;
  sub: string;
  /** lo último que dijo el backend de esta cajita */
  error?: string;
  enviar: (valor: string) => Promise<boolean>;
  cancelar: () => void;
};

/**
 * El valor vive solo en el campo nativo y en una referencia local mientras se escribe.
 * No pasa por ningún estado de React, ni por el almacenamiento, ni por los logs, y se borra al guardar o cancelar.
 * Sin `pieza` es el token de Atenea de siempre; con `pieza`, el inicio de sesión o el código de una tarea;
 * con `real`, la cajita que pide el backend (sin Face ID: así lo pide el contrato).
 */
export function TarjetaSecreto({
  invalidoInicial,
  pieza,
  enMazo,
  real,
}: {
  invalidoInicial?: boolean;
  pieza?: PiezaSecreto;
  enMazo?: boolean;
  real?: SecretoBackend;
}) {
  const t = useTema();
  const { setSecreto } = useChat();
  const valor = useRef("");
  const campo = useRef<React.ComponentRef<typeof TextInput>>(null);
  const [mostrar, setMostrar] = useState(false);
  const [fase, setFase] = useState<"normal" | "falta" | "comprobando" | "malo" | "caducado">(invalidoInicial || real?.error ? "malo" : "normal");
  const [foco, setFoco] = useState(false);
  /* el espaciado de código o contraseña solo con texto: el placeholder va normal */
  const [vacio, setVacio] = useState(true);
  /** «Guardar para la próxima vez»: apagado por defecto (§2, gestor de contraseñas) */
  const [recordar, setRecordar] = useState(false);
  const [caduca, setCaduca] = useState(pieza?.caduca ?? 0);
  const tm = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (tm.current) clearTimeout(tm.current);
      valor.current = "";
    },
    [],
  );
  const codigo = !!real?.codigo || pieza?.tipo === "codigo";
  const login = pieza?.tipo === "secreto";
  const sitio = pieza?.sitio ?? "el campus";
  const txt = real
    ? { titulo: real.titulo, sub: real.host ? "Acceso a " + real.host : real.sub || "Va directo a tu máquina.",
        campo: codigo ? "Código de verificación" : "Escríbelo aquí", label: real.titulo, ok: codigo ? "Enviar código" : "Enviar" }
    : codigo
    ? { titulo: pieza!.titulo, sub: "El que te acaban de mandar por mensaje.", campo: "Código de 6 cifras", label: "Código de verificación", ok: "Enviar código" }
    : login
      ? { titulo: pieza.titulo, sub: "Tu usuario ya está puesto.", campo: "Tu contraseña", label: "Contraseña", ok: "Iniciar sesión" }
      : { titulo: "Token del campus", sub: "Solo lectura de entregas y calificaciones.", campo: "Pega el token", label: "Token del campus", ok: "Guardar" };

  const borrar = () => {
    valor.current = "";
    campo.current?.clear();
  };

  useEffect(() => {
    if (!real) return;
    const sub = AppState.addEventListener("change", estado => {
      if (estado !== "active") setMostrar(false);
      if (estado === "background") { borrar(); setVacio(true); }
    });
    const timer = real.caduca ? setTimeout(() => {
      borrar();
      setFase("caducado");
    }, Math.max(0, real.caduca - Date.now())) : undefined;
    return () => { sub.remove(); clearTimeout(timer); };
  }, [real?.caduca, !!real]);

  const guardar = () => {
    if (fase === "comprobando" || fase === "caducado") return;
    if (real?.caduca && real.caduca <= Date.now()) { borrar(); setFase("caducado"); return; }
    const v = normalizarCodigo(valor.current, real?.codigo);
    if (real?.codigo && valor.current && !v) { setFase("malo"); return; }
    if (!v) {
      setFase("falta");
      campo.current?.focus();
      return;
    }
    if (!real && codigo && !/^\d{6}$/.test(v)) {
      setFase("malo");
      return;
    }
    setFase("comprobando");
    if (real) {
      // Se borra ya: si no llega, se vuelve a escribir. El valor no se queda en memoria.
      borrar();
      void real.enviar(v).then((ok) => {
        if (!ok) setFase("malo");
      });
      return;
    }
    tm.current = setTimeout(() => {
      // Demo: un token de menos de 12 caracteres se rechaza.
      if (!pieza && v.length < 12) {
        setFase("malo");
        return;
      }
      borrar();
      if (pieza) pieza.onHecho({ recordar });
      else setSecreto("guardado");
    }, 1100);
  };

  const mal = fase === "malo" || fase === "falta" || fase === "caducado";
  const msg =
    fase === "caducado"
      ? { i: "alert" as const, s: real ? "Esta petición ha caducado. Pide otra en el chat." : "El código ha caducado. Pide otro y escríbelo en 5 min.", c: t.hot }
      : fase === "falta"
        ? { i: "alert" as const, s: codigo ? "Escribe el código para seguir." : login ? "Escribe la contraseña para seguir." : "Pega el token para poder guardarlo.", c: t.hot }
        : fase === "malo"
          ? {
              i: "alert" as const,
              s: real
                ? (real.error ?? (real.codigo === "numerico" ? "Revisa el código de 4 a 8 cifras o vuelve a enviarlo." : "Revisa el dato y vuelve a enviarlo."))
                : codigo
                ? "El código tiene 6 cifras. Míralo otra vez en el mensaje que te han mandado."
                : "Ese token no vale: el campus lo rechaza. Cópialo otra vez desde tu perfil del campus.",
              c: t.hot,
            }
          : fase === "comprobando"
            ? { i: "clock" as const, s: real ? "Entregando…" : `Comprobando con ${sitio.replace(/^en /, "")}…`, c: t.t2 }
            : {
                i: "lock" as const,
                s: real
                  ? "Va directo a tu máquina. No se queda en el chat."
                  : codigo
                  ? `No se guarda. ${NOMBRE_TITULO} no lo ve.`
                  : login
                    ? `Cifrada. ${NOMBRE_TITULO} no la ve.`
                    : `Cifrado. ${NOMBRE_TITULO} no lo ve.`,
                c: t.t2,
              };

  const Caja = enMazo ? View : Tarjeta;
  return (
    <Caja style={enMazo ? undefined : { alignSelf: "flex-start", ...ANCHO_HILO, padding: 12 }}>
      <View accessibilityLabel={codigo ? "Petición de código" : "Petición de secreto"} style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
        <Baldosa n={codigo ? "shield" : "key"} size={32} />
        <View style={{ flex: 1 }}>
          <Text style={[F.apoyoM, { color: t.t1, fontWeight: "600" }]}>{txt.titulo}</Text>
          <Text style={[F.nota, { color: t.t2 }]}>{txt.sub}</Text>
        </View>
      </View>
      {pieza ? (
        <View style={{ marginTop: 10 }}>
          <CuentaAtras key={caduca} hasta={caduca} onFin={codigo ? () => setFase("caducado") : undefined} />
        </View>
      ) : null}
      <View
        style={{
          marginTop: 10,
          minHeight: 44,
          borderRadius: R.campo,
          backgroundColor: t.quote,
          flexDirection: "row",
          alignItems: "center",
          paddingLeft: 14,
          paddingRight: codigo ? 14 : 4,
          gap: 8,
          borderWidth: 1.5,
          borderColor: mal ? t.hot : foco ? t.acc : "transparent",
        }}
      >
        <Icono n={codigo ? "shield" : "lock"} size={16} color={t.t2} />
        <TextInput
          ref={campo}
          defaultValue={invalidoInicial ? "tok-atn-000" : undefined}
          secureTextEntry={real ? !mostrar : !codigo && !mostrar}
          keyboardType={codigo && real?.codigo !== "alfanumerico" ? "number-pad" : "default"}
          maxLength={!real && codigo ? 6 : undefined}
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete={codigo ? "one-time-code" : "off"}
          textContentType={codigo ? "oneTimeCode" : "none"}
          importantForAutofill={codigo ? "yes" : "no"}
          spellCheck={false}
          placeholder={txt.campo}
          placeholderTextColor={t.t3}
          accessibilityLabel={txt.label}
          accessibilityState={{ disabled: fase === "comprobando" || fase === "caducado" }}
          editable={fase !== "comprobando" && fase !== "caducado"}
          onFocus={() => setFoco(true)}
          onBlur={() => setFoco(false)}
          onChangeText={(v) => {
            valor.current = v;
            setVacio(v.length === 0);
            if (fase !== "normal" && fase !== "comprobando" && fase !== "caducado") setFase("normal");
          }}
          style={{ flex: 1, fontSize: 17, lineHeight: 22, color: t.t1, paddingVertical: 12, letterSpacing: vacio ? 0 : codigo ? 4 : mostrar ? 0 : 2, fontVariant: codigo ? ["tabular-nums"] : undefined }}
        />
        {codigo ? null : (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={mostrar ? `Ocultar ${login ? "la contraseña" : "lo que escribes"}` : `Mostrar ${login ? "la contraseña" : "lo que escribes"}`}
            onPress={() => setMostrar((m) => !m)}
            style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center" }}
          >
            <Icono n={mostrar ? "eyeoff" : "eye"} size={20} color={t.t2} />
          </Pressable>
        )}
      </View>
      <View accessibilityLiveRegion={mal ? "assertive" : "polite"} style={{ marginTop: 8, flexDirection: "row", gap: 6, alignItems: "flex-start" }}>
        <View style={{ marginTop: 1 }}>
          <Icono n={msg.i} size={16} color={msg.c} />
        </View>
        <Text style={[F.nota, { color: msg.c, flex: 1 }]}>{msg.s}</Text>
      </View>
      {login ? (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 12, marginTop: 12, minHeight: 44 }}>
          <View style={{ flex: 1 }}>
            <Text style={[F.apoyo, { color: t.t1 }]}>Guardar para la próxima vez</Text>
            <Text style={[F.nota, { color: t.t2 }]}>En tu ordenador. Lo ves en Conexiones.</Text>
          </View>
          <Interruptor on={recordar} onChange={setRecordar} label="Guardar para la próxima vez" />
        </View>
      ) : null}
      <View style={{ flexDirection: "row", gap: 8, marginTop: 12 }}>
        <Boton
          compacto
          disabled={fase === "comprobando"}
          onPress={() => {
            borrar();
            if (real) real.cancelar();
            else if (pieza) pieza.onCancelar();
            else setSecreto("cancelado");
          }}
        >
          Cancelar
        </Boton>
        {fase === "caducado" && !real ? (
          <Boton
            compacto
            tipo="pri"
            onPress={() => {
              borrar();
              setCaduca(Date.now() + 5 * 60_000);
              setFase("normal");
            }}
          >
            Pedir otro
          </Boton>
        ) : (
          <Boton compacto tipo="pri" disabled={fase === "comprobando" || fase === "caducado"} onPress={guardar}>
            {txt.ok}
          </Boton>
        )}
      </View>
    </Caja>
  );
}

/* ---------- compositor de 42 pt que crece hasta 6 líneas y mantiene el radio 21 (I-11) ---------- */

/** Una línea: 22 de texto + 7 + 7. Los botones miden 36 y llegan a 44 de toque con `hitSlop`. */
const BOTON = CAMPO.boton;
const TOQUE = { top: 4, bottom: 4, left: 4, right: 4 };

export function Compositor({
  inicial,
  ocupado,
  onEnviar,
  onParar,
  onMas,
  masRef,
  onAlto,
  onFoco,
  pararTarea,
  adjuntar = true,
  dictar = true,
  onDictar,
  grabando,
  encima,
  insertar,
  listo = false,
  bloqueado = false,
  onCambio,
}: {
  /** sin «+» ni micro donde no hay con qué (capacidadesUI) */
  adjuntar?: boolean;
  dictar?: boolean;
  /** el micro (en real, `Dictado.tsx`) */
  onDictar?: () => void;
  /** mientras se graba, esto ocupa el sitio del campo y sus botones */
  grabando?: ReactNode;
  /** encima de la línea de escribir, dentro del cristal: adjuntos, «Pegar lo copiado», el dictado */
  encima?: ReactNode;
  /** texto que llega de fuera (dictado, portapapeles): se añade cada vez que cambia `n` */
  insertar?: { texto: string; n: number };
  /** hay algo que mandar aunque no haya texto (adjuntos listos) */
  listo?: boolean;
  /** hay adjuntos subiendo o con error: «Enviar» se ve, pero espera */
  bloqueado?: boolean;
  onCambio?: (texto: string) => void;
  /** tarea del navegador que conduce Naru: sale el botón de parar a la izquierda del micro (§4.2) */
  pararTarea?: { label: string; onPress: () => void };
  inicial?: string;
  ocupado: boolean;
  onEnviar: (t: string) => void;
  onParar: () => void;
  onMas: () => void;
  masRef: React.RefObject<VistaRef | null>;
  onAlto?: (h: number) => void;
  onFoco?: (f: boolean) => void;
}) {
  const t = useTema();
  const [texto, setTextoCrudo] = useState(inicial ?? "");
  const setTexto = (v: string) => {
    setTextoCrudo(v);
    onCambio?.(v);
  };
  const insertado = useRef(insertar?.n ?? 0);
  const actual = useRef(texto);
  actual.current = texto;
  useEffect(() => {
    if (!insertar || insertar.n === insertado.current) return;
    insertado.current = insertar.n;
    const nuevo = anadirDictado(actual.current, insertar.texto);
    actual.current = nuevo;
    setTextoCrudo(nuevo);
    onCambio?.(nuevo);
  }, [insertar]);
  const hay = texto.trim().length > 0 || listo;
  const enviar = () => {
    if (!hay || bloqueado) return;
    onEnviar(texto);
    setTexto("");
  };
  return (
    <View onLayout={(e) => onAlto?.(e.nativeEvent.layout.height)}>
    {encima}
    <View style={{ flexDirection: "row", alignItems: "flex-end", padding: CAMPO.margen, minHeight: CAMPO.min + 2 * CAMPO.margen }}>
      {grabando ? grabando : <>
      {adjuntar ? (
        <Pressable
          ref={masRef}
          accessibilityRole="button"
          accessibilityLabel="Adjuntar"
          onPress={onMas}
          hitSlop={TOQUE}
          style={{ width: BOTON, height: CAMPO.min, alignItems: "center", justifyContent: "center" }}
        >
          <Icono n="plus" size={22} color={t.t2} />
        </Pressable>
      ) : (
        <View style={{ width: 10 }} />
      )}
      <TextInput
        value={texto}
        onChangeText={setTexto}
        multiline
        placeholder={`Escribe a ${NOMBRE}`}
        placeholderTextColor={t.t3}
        accessibilityLabel={`Mensaje para ${NOMBRE}`}
        onFocus={() => onFoco?.(true)}
        onBlur={() => onFoco?.(false)}
        /* lo mide el propio campo entre min y max (6 líneas); más, scroll por dentro. Sin
           `onContentSizeChange`: no salta cuando el texto llega del dictado y la caja se
           quedaba en una línea sin poder bajar (La persona, viernes 11 de diciembre) */
        scrollEnabled
        style={{ flex: 1, ...F.cuerpo, color: t.t1, paddingTop: CAMPO.relleno, paddingBottom: CAMPO.relleno, paddingHorizontal: 4, minHeight: CAMPO.min, maxHeight: CAMPO.max }}
      />
      {botonesCompositor({ ocupado, hay, dictar, pararTarea: !!pararTarea }).map((b) =>
        b === "parar" ? (
          <BotonCirculoAccion key={b} label="Parar" onPress={onParar} icono="stop" />
        ) : b === "pararTarea" && pararTarea ? (
          <BotonCirculoAccion key={b} label={pararTarea.label} onPress={pararTarea.onPress} icono="stop" />
        ) : b === "enviar" ? (
          <BotonCirculoAccion key={b} label={bloqueado ? "Enviar, cuando acaben los adjuntos" : "Enviar"} onPress={enviar} icono="up" desactivado={bloqueado} haptica="enviar" />
        ) : b === "dictar" ? (
          <Pressable
            key={b}
            accessibilityRole="button"
            accessibilityLabel="Dictar"
            onPress={onDictar}
            hitSlop={TOQUE}
            style={{ width: BOTON, height: CAMPO.min, alignItems: "center", justifyContent: "center" }}
          >
            <Icono n="mic" size={21} color={t.t2} />
          </Pressable>
        ) : (
          <View key={b} style={{ width: BOTON, height: CAMPO.min }} />
        ),
      )}
      </>}
    </View>
    </View>
  );
}

function BotonCirculoAccion({ label, onPress, icono, desactivado = false, haptica = "firme" }: { label: string; onPress: () => void; icono: NombreIcono; desactivado?: boolean; haptica?: Haptica }) {
  const t = useTema();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: desactivado }}
      disabled={desactivado}
      onPress={() => {
        alSoltar(haptica);
        onPress();
      }}
      hitSlop={TOQUE}
      style={{ width: BOTON, height: CAMPO.min, alignItems: "center", justifyContent: "center" }}
    >
      {({ pressed }) => (
        <View style={{ width: 30, height: 30, borderRadius: 15, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center", opacity: desactivado ? 0.4 : 1 }}>
          <Icono n={icono} size={18} trazo={2} color={t.btn1T} />
          {pressed ? <VeloPulsado radio={15} /> : null}
        </View>
      )}
    </Pressable>
  );
}
