import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Pressable, View } from "react-native";
import { GestureDetector, useExclusiveGestures, usePanGesture, useTapGesture } from "react-native-gesture-handler";
import Animated, {
  cancelAnimation, Easing, ReduceMotion, useAnimatedProps, useAnimatedStyle, useDerivedValue, useReducedMotion, useSharedValue,
  withDelay, withRepeat, withSequence, withSpring, withTiming, type SharedValue,
} from "react-native-reanimated";
import Svg, { Circle, Ellipse, G, Path, Rect } from "react-native-svg";
import { scheduleOnRN, scheduleOnUI } from "react-native-worklets";

import {
  armPairs, cascosEn, dBrazo, dCuerpo, dDosCurvas, dOjos, extras, interpolarVector,
  limitar, matrizMuelle, motionSprings, nacimiento, nacimientoEn, planAtenta, poseEn,
} from "./atentaDatos";
import type { ColorAtenta, FiguraAtenta, GestoAtenta, PoseAtenta, VectorAtenta } from "./atentaDatos";

export type { GestoAtenta } from "./atentaDatos";

export type AtentaFijaProps = {
  gesto: GestoAtenta;
  size: number;
  cuerpo: string;
  cara: string;
  acento?: string;
};

export type AtentaProps = AtentaFijaProps & {
  onPress?: () => void;
  /** Reproduce el nacimiento al montar con true o al pasar de false a true. */
  nace?: boolean;
  /**
   * Se toca y se arrastra (2026-12-15): al tocarla bota, mira hacia el dedo y llama a
   * `alTocar` con cuántos toques lleva seguidos; con varios seguidos se enfada un poco. Se arrastra
   * por la pantalla y vuelve a su sitio con muelle.
   */
  interactiva?: boolean;
  alTocar?: (seguidos: number) => void;
  alArrastrar?: (activo: boolean) => void;
  /** Hacia dónde mira (-1 izquierda … 1 derecha; y: -1 arriba … 1 abajo), p. ej. el nodo que se conecta. */
  mirada?: { x: number; y: number };
};

/** Toques seguidos para enfadarse y la ventana en la que cuentan. */
export const TOQUES_ENFADO = 4;
export const VENTANA_TOQUES_MS = 1600;

const AG = Animated.createAnimatedComponent(G<{ matrix?: Matriz }>);
const APath = Animated.createAnimatedComponent(Path);
const ARect = Animated.createAnimatedComponent(Rect);
const AEllipse = Animated.createAnimatedComponent(Ellipse);
type Colores = Record<ColorAtenta, string>;
type Matriz = [number, number, number, number, number, number];
type Muestra = { gesto: GestoAtenta; pose: PoseAtenta; edad: number; peso: number };
type Fuente = { fija: Muestra } | { viva: SharedValue<Muestra> };

const ACCION = { name: "activate", label: "Activar" };
const RELOJ_ENTRADA = 1800;
const FIN_NACIMIENTO = nacimiento.fin + 155;
const RELOJ = { easing: Easing.linear, reduceMotion: ReduceMotion.Never };
const ACCESORIOS = { ...motionSprings.fade, reduceMotion: ReduceMotion.Never };
const GESTO = { ...motionSprings.gesture, reduceMotion: ReduceMotion.Never };
const TRAZO_NACE = Easing.bezier(.42, 0, .58, 1).factory();

function matriz(x = 0, y = 0, r = 0, sx = 1, sy = sx, cx = 50, cy = 53): Matriz {
  "worklet";
  const rad = r * Math.PI / 180;
  const c = Math.cos(rad), s = Math.sin(rad);
  const a = c * sx, b = s * sx, d = c * sy, e = -s * sy;
  return [a, b, e, d, x + cx - a * cx - e * cy, y + cy - b * cx - d * cy];
}

function entorno(pose: PoseAtenta) {
  "worklet";
  return matriz(pose.x, pose.y, pose.r, 1, 1, 50, 64);
}

function volumen(pose: PoseAtenta) {
  "worklet";
  const sy = limitar(pose.sy, .75, 1.27);
  return matriz(0, 0, 0, 1 / sy, sy, 50, 64);
}

function orientar(pose: PoseAtenta, gesto: GestoAtenta): PoseAtenta {
  "worklet";
  if (gesto !== "pensando" && gesto !== "conduce" && gesto !== "buscando") return pose;
  const g = pose.gaze;
  const [a, b, c, d, tx, ty] = matriz(5 * g, -1.7 * Math.abs(g), 2.6 * g, 1 - .08 * Math.abs(g), 1);
  const proyectar = (puntos: VectorAtenta) => puntos.map((n, i) => i % 2
    ? b * puntos[i - 1]! + d * n + ty
    : a * n + c * puntos[i + 1]! + tx);
  return { ...pose, eyes: proyectar(pose.eyes), mouth: proyectar(pose.mouth) };
}

type GrupoProps = { matrix?: Matriz; opacity?: number };
function accesoriosEn(canal: string, gesto: GestoAtenta, muestra: Muestra): GrupoProps {
  "worklet";
  const { pose, edad, peso } = muestra;
  const p = limitar(pose.prop);
  switch (canal) {
    case "capa": return { opacity: muestra.gesto === gesto ? peso : 0 };
    case "rigido": return { matrix: matriz(pose.dragX, pose.dragY, pose.dragR) };
    case "brazos": {
      const sy = 1 + .64 * (limitar(pose.sy, .75, 1.27) - 1);
      return { matrix: matriz(.6 * pose.dragX, .45 * pose.dragY, pose.armR, 1 / sy, sy, 50, 64) };
    }
    case "headset": {
      const vuelo = cascosEn(edad);
      const g = pose.gaze;
      return { matrix: matriz(5.5 * g + vuelo.x, vuelo.y, 5 * g + vuelo.r, vuelo.s * (1 - .09 * Math.abs(g)), vuelo.s, 51, 43) };
    }
    case "wave0":
    case "wave1":
    case "wave2": return { matrix: matriz(0, 0, 0, 1, .55 + .45 * p, 81 + Number(canal[4]) * 7, 38) };
    case "chin": return { opacity: .50 + .50 * limitar(pose.arm) };
    case "pointer": return { opacity: p };
  }
  switch (gesto) {
    case "pensando": return { matrix: matriz(0, 3 * (1 - p), 0, .76 + .24 * p, .76 + .24 * p, 72, 22), opacity: .58 + .42 * p };
    case "conduce": return { matrix: matriz(0, -1.9 * p, 2.4 * p - .9) };
    case "buscando": return { matrix: matriz(-4 + 4 * p, 3 - 4 * p, -13 + 15 * p, 1, 1, 72, 54) };
    case "esperando": return { matrix: matriz(0, 6 * (1 - pose.paper), -4 + 5 * pose.paper, 1, 1, 72, 68) };
    case "hecho": return { matrix: matriz(0, 5 * (1 - p), 0, .66 + .34 * p, .66 + .34 * p, 50, 20), opacity: p };
    case "noHaPodido": return { matrix: matriz(0, -4 + 4 * p, -14 * (1 - p), 1, 1, 79, 37), opacity: limitar(pose.opacity) };
    case "sinConexion": return { matrix: matriz(0, 3 - 5 * p, 0, .91 + .09 * p, .91 + .09 * p, 82, 28), opacity: .58 + .42 * p };
    case "bienvenida": return { matrix: matriz(0, 4 - 4 * p, 4 - 4 * p, 1, 1, 17, 25), opacity: p };
    case "toque": {
      let top = 100;
      for (let i = 1; i < pose.body.length; i += 2) top = Math.min(top, pose.body[i]!);
      const cruza = 34 - (64 + (top - 64) * pose.sy);
      const alza = .5 * (cruza + Math.sqrt(cruza ** 2 + 3));
      return { matrix: matriz(0, 4 - 5 * p - alza, 0, .8 + .2 * p, .8 + .2 * p, 51, 32), opacity: p };
    }
    case "arrastre": return { opacity: p };
    default: return {};
  }
}

function GrupoAnimado({ canal, gesto, viva, children }: {
  canal: string; gesto: GestoAtenta; viva: SharedValue<Muestra>; children: ReactNode;
}) {
  const props = useAnimatedProps<GrupoProps>(() => accesoriosEn(canal, gesto, viva.value));
  return <AG animatedProps={props}>{children}</AG>;
}

function Grupo({ canal, gesto, fuente, children }: {
  canal: string; gesto: GestoAtenta; fuente: Fuente; children: ReactNode;
}) {
  if ("viva" in fuente) return <GrupoAnimado canal={canal} gesto={gesto} viva={fuente.viva}>{children}</GrupoAnimado>;
  const { matrix, opacity } = accesoriosEn(canal, gesto, fuente.fija);
  return <G transform={matrix} opacity={opacity}>{children}</G>;
}

function TrazoRevelado({ viva, d, largo, stroke, strokeWidth, borde }: {
  viva: SharedValue<Muestra>; d: string; largo: number; stroke: string; strokeWidth: number; borde?: string;
}) {
  const props = useAnimatedProps(() => ({ strokeDashoffset: largo * (1 - limitar(viva.value.pose.prop)) }));
  return <>
    {borde && <APath d={d} stroke={borde} strokeWidth={strokeWidth + 2.2}
      strokeDasharray={[largo, largo]} animatedProps={props} />}
    <APath d={d} stroke={stroke} strokeWidth={strokeWidth} strokeDasharray={[largo, largo]} animatedProps={props} />
  </>;
}

function BrazoAnimado({ viva, gesto, lado, stroke }: {
  viva: SharedValue<Muestra>; gesto: GestoAtenta; lado: number; stroke: string;
}) {
  const props = useAnimatedProps(() => ({
    d: dBrazo(gesto, lado, viva.value.pose.arm), opacity: limitar(viva.value.pose.armOpacity),
  }));
  return <APath animatedProps={props} stroke={stroke} strokeWidth={5.7} />;
}

type Rectangulo = Extract<FiguraAtenta, { tipo: "rect" }>;
type Pupila = Extract<FiguraAtenta, { tipo: "ellipse" }>;
function anchoCasco(figura: Rectangulo, mirada: number) {
  "worklet";
  return figura.width + (figura.canal === "cupleft" ? -2.8 : 2.8) * mirada;
}
function pupilaEn(mirada: number) {
  "worklet";
  return { cx: 75 + 4.4 * mirada, rx: 4.9 - .6 * Math.abs(mirada) };
}
function Almohadilla({ figura, viva, fill, borde }: {
  figura: Rectangulo; viva: SharedValue<Muestra>; fill?: string; borde?: string;
}) {
  const props = useAnimatedProps(() => ({ width: anchoCasco(figura, viva.value.pose.gaze) }));
  return <ARect x={figura.x} y={figura.y} height={figura.height} rx={figura.rx} fill={fill}
    stroke={borde} strokeWidth={borde ? 1.8 : undefined} animatedProps={props} />;
}
function Lente({ figura, viva, fill }: { figura: Pupila; viva: SharedValue<Muestra>; fill?: string }) {
  const props = useAnimatedProps(() => pupilaEn(viva.value.pose.gaze));
  return <AEllipse cy={figura.cy} ry={figura.ry} fill={fill} animatedProps={props} />;
}

function Pieza({ figura, fuente, gesto, colores, hereda }: {
  figura: FiguraAtenta; fuente: Fuente; gesto: GestoAtenta; colores: Colores; hereda?: { stroke: ColorAtenta; width: number };
}) {
  const fill = figura.fill && colores[figura.fill];
  const stroke = figura.stroke && colores[figura.stroke];
  const monocroma = colores.acento === colores.cara;
  if (figura.tipo === "g") {
    const herencia = figura.stroke && figura.strokeWidth ? { stroke: figura.stroke, width: figura.strokeWidth } : hereda;
    const contenido = <G fill={fill} stroke={stroke} strokeWidth={figura.strokeWidth}>
      {figura.hijos.map((hijo, i) => <Pieza key={i} figura={hijo} fuente={fuente} gesto={gesto} colores={colores} hereda={herencia} />)}
    </G>;
    return figura.canal ? <Grupo canal={figura.canal} gesto={gesto} fuente={fuente}>{contenido}</Grupo> : contenido;
  }

  if (figura.tipo === "circle") {
    const contorno = monocroma && gesto === "pensando";
    return <Circle cx={figura.cx} cy={figura.cy} r={figura.r} fill={fill} stroke={contorno ? colores.cuerpo : stroke}
      strokeWidth={contorno ? 1.8 : figura.strokeWidth} />;
  }
  if (figura.tipo === "rect") {
    const borde = monocroma ? colores.cuerpo : undefined;
    if ("viva" in fuente) return <Almohadilla figura={figura} viva={fuente.viva} fill={fill} borde={borde} />;
    return <Rect x={figura.x} y={figura.y} width={anchoCasco(figura, fuente.fija.pose.gaze)}
      height={figura.height} rx={figura.rx} fill={fill} stroke={borde} strokeWidth={borde ? 1.8 : undefined} />;
  }
  if (figura.tipo === "ellipse") {
    if ("viva" in fuente) return <Lente figura={figura} viva={fuente.viva} fill={fill} />;
    return <Ellipse cy={figura.cy} ry={figura.ry} fill={fill} {...pupilaEn(fuente.fija.pose.gaze)} />;
  }
  const { d, canal, strokeWidth } = figura;
  if (canal === "draw") {
    const largo = gesto === "esperando" ? 26.61 : 14.15;
    const ancho = strokeWidth ?? 3.2;
    const borde = monocroma ? colores.cuerpo : undefined;
    if ("viva" in fuente) return <TrazoRevelado viva={fuente.viva} d={d} largo={largo}
      stroke={colores.acento} strokeWidth={ancho} borde={borde} />;
    const dash = { strokeDasharray: [largo, largo], strokeDashoffset: largo * (1 - limitar(fuente.fija.pose.prop)) };
    return <>
      {borde && <Path d={d} stroke={borde} strokeWidth={ancho + 2.2} {...dash} />}
      <Path d={d} stroke={colores.acento} strokeWidth={ancho} {...dash} />
    </>;
  }
  // El acento sigue siendo la cara. Un filo fino del cuerpo hace visibles las
  // marcas sueltas (zetas, ondas, rayos) cuando cara y fondo comparten color.
  const borde = monocroma && hereda?.stroke === "acento" ? hereda.width + 2.6 : 0;
  const trazo = <>
    {borde > 0 && <Path d={d} stroke={colores.cuerpo} strokeWidth={borde} />}
    <Path d={d} fill={fill} stroke={stroke} strokeWidth={strokeWidth} />
  </>;
  return canal ? <Grupo canal={canal} gesto={gesto} fuente={fuente}>{trazo}</Grupo> : trazo;
}

function Accesorios({ gesto, fuente, colores, lado }: {
  gesto: GestoAtenta; fuente: Fuente; colores: Colores; lado: "front" | "back";
}) {
  const piezas = extras[gesto][lado] ?? [];
  const brazos = lado === "front" ? armPairs[gesto] ?? [] : [];
  if (!piezas.length && !brazos.length) return null;
  return <Grupo canal="capa" gesto={gesto} fuente={fuente}>
    {piezas.length > 0 && <Grupo canal="rigido" gesto={gesto} fuente={fuente}>
      {piezas.map((figura, i) => <Pieza key={i} figura={figura} fuente={fuente} gesto={gesto} colores={colores} />)}
    </Grupo>}
    {brazos.length > 0 && <Grupo canal="brazos" gesto={gesto} fuente={fuente}>
      {brazos.map((_, lado) => "viva" in fuente
        ? <BrazoAnimado key={lado} viva={fuente.viva} gesto={gesto} lado={lado} stroke={colores.cuerpo} />
        : <Path key={lado} d={dBrazo(gesto, lado, fuente.fija.pose.arm)} stroke={colores.cuerpo}
          strokeWidth={5.7} opacity={limitar(fuente.fija.pose.armOpacity)} />)}
    </Grupo>}
  </Grupo>;
}

function Lienzo({ size, label, children }: { size: number; label?: string; children: ReactNode }) {
  return <Svg width={size} height={size} viewBox="0 0 100 100" fill="none" strokeLinecap="round" strokeLinejoin="round"
    accessible={label !== undefined} accessibilityRole="image" accessibilityLabel={label}>
    {children}
  </Svg>;
}

/** Fotograma de cabecera y Live Activity, sin valores compartidos ni reloj. */
export function AtentaFija({ gesto, size, cuerpo, cara, acento = cara }: AtentaFijaProps) {
  const { label, fotograma } = planAtenta(gesto);
  const pose = orientar(poseEn(gesto, fotograma), gesto);
  const colores = { cuerpo, cara, acento };
  const fuente = { fija: { gesto, pose, edad: RELOJ_ENTRADA, peso: 1 } };
  return <Lienzo size={size} label={`Atenta · ${label}`}>
    <G transform={entorno(pose)}>
      <Accesorios gesto={gesto} lado="back" fuente={fuente} colores={colores} />
      <G transform={volumen(pose)}>
        <Path d={dCuerpo(pose.body)} fill={cuerpo} />
        <Path d={dOjos(pose.eyes)} stroke={cara} strokeWidth={pose.width} />
        <Path d={dDosCurvas(pose.mouth)} stroke={cara} strokeWidth={3.6} opacity={limitar(pose.visible)} />
      </G>
      <Accesorios gesto={gesto} lado="front" fuente={fuente} colores={colores} />
    </G>
  </Lienzo>;
}

type Correccion = { diferencia: VectorAtenta; velocidad: VectorAtenta };
type Capa = { gesto: GestoAtenta; fase: number; edad: number };
type Reproduccion = { gesto: GestoAtenta; anterior?: Capa; correccion?: Correccion };

function vectorPose(pose: PoseAtenta): number[] {
  "worklet";
  return [...pose.body, ...pose.eyes, ...pose.mouth, pose.x, pose.y, pose.r, pose.sy, pose.width, pose.visible];
}

function poseMezclada(pose: PoseAtenta, v: VectorAtenta): PoseAtenta {
  "worklet";
  return {
    ...pose, body: v.slice(0, 32), eyes: v.slice(32, 44), mouth: v.slice(44, 54),
    x: v[54]!, y: v[55]!, r: v[56]!, sy: v[57]!, width: v[58]!, visible: v[59]!,
  };
}

function poseVisible(reproduccion: Reproduccion, fase: number, edad: number): PoseAtenta {
  "worklet";
  const { gesto, correccion } = reproduccion;
  const pose = orientar(poseEn(gesto, fase), gesto);
  if (!correccion || edad >= RELOJ_ENTRADA) return pose;
  const [a, b] = matrizMuelle(edad, motionSprings.bridge);
  return poseMezclada(pose, vectorPose(pose).map((n, i) =>
    n + a * correccion.diferencia[i]! + b * correccion.velocidad[i]!));
}

function conservarVelocidad(reproduccion: Reproduccion, fase: number, edad: number, gesto: GestoAtenta): Correccion {
  "worklet";
  const objetivo = (t: number) => vectorPose(orientar(poseEn(gesto, t), gesto));
  const previo = (dt: number) => vectorPose(poseVisible(reproduccion, fase + dt, edad + dt));
  const a = previo(-.25), b = previo(.25);
  const c = objetivo(-.25), d = objetivo(.25);
  const origen = previo(0), destino = objetivo(0);
  return {
    diferencia: origen.map((n, i) => n - destino[i]!),
    velocidad: a.map((n, i) => 2000 * (b[i]! - n - (d[i]! - c[i]!))),
  };
}

function TintaNacimiento({ reloj, cara }: { reloj: SharedValue<number>; cara: string }) {
  const reveal = useDerivedValue(() => {
    const t = reloj.value;
    const progreso = TRAZO_NACE(limitar((t - nacimiento.empiezaTrazo) / (nacimiento.fin - nacimiento.empiezaTrazo)));
    return { progreso, opacidad: 1 - limitar((t - nacimiento.fin) / (FIN_NACIMIENTO - nacimiento.fin)) };
  });
  const ojos = useAnimatedProps(() => ({
    strokeDashoffset: 46.16 * (1 - reveal.value.progreso),
    opacity: reveal.value.progreso === 0 ? 0 : reveal.value.opacidad,
  }));
  const presion = useAnimatedProps(() => {
    const avance = limitar((reveal.value.progreso - .03) * 4.5);
    return { strokeDashoffset: 9.51 * (1 - avance), opacity: avance === 0 ? 0 : reveal.value.opacidad };
  });
  return <>
    <APath d={nacimiento.cara} stroke={cara} strokeWidth={4.7} strokeDasharray={[46.16, 46.16]} animatedProps={ojos} />
    <APath d={nacimiento.presion} stroke={cara} strokeWidth={6.1} strokeDasharray={[9.51, 9.51]} animatedProps={presion} />
  </>;
}

/** Muelles de lo que se toca: con peso y sin golpe. */
const MIRA = { damping: 18, stiffness: 120, mass: 1, reduceMotion: ReduceMotion.Never };
const VUELTA = { damping: 13, stiffness: 110, mass: 1.15, reduceMotion: ReduceMotion.Never };
const ATERRIZA = { damping: 9, stiffness: 150, mass: 1, reduceMotion: ReduceMotion.Never };
const ENFADO = { damping: 16, stiffness: 140, mass: 1, reduceMotion: ReduceMotion.Never };

/** Ojos con el ceño fruncido: los extremos de dentro bajan y el arco se aplana. */
function fruncir(ojos: VectorAtenta, e: number): number[] {
  "worklet";
  if (e < .001) return [...ojos];
  const o = [...ojos];
  // ojo izquierdo: M(0,1) Q(2,3) (4,5); el de dentro es el final. Derecho: M(6,7) Q(8,9) (10,11); el de dentro es el principio.
  o[1] = o[1]! - 2 * e; o[3] = o[3]! + 3.2 * e; o[5] = o[5]! + 4 * e;
  o[7] = o[7]! + 4 * e; o[9] = o[9]! + 3.2 * e; o[11] = o[11]! - 2 * e;
  return o;
}

function desplazar(puntos: VectorAtenta, x: number, y: number): number[] {
  "worklet";
  return puntos.map((n, i) => (i % 2 ? n + y : n + x));
}

function AtentaActiva({ gesto, size, cuerpo, cara, acento = cara, onPress, nace = false, interactiva = false, alTocar, alArrastrar, mirada }: AtentaProps) {
  const { periodo, duracion, label } = planAtenta(gesto);
  const [capas, montar] = useState<{ actual: GestoAtenta; anterior?: GestoAtenta }>({ actual: gesto });
  const ultimoGesto = useRef(gesto);
  const pidioNacimiento = useRef(false);
  const reproduccion = useSharedValue<Reproduccion>({ gesto });
  const fase = useSharedValue(0);
  const edad = useSharedValue(RELOJ_ENTRADA);
  const relojNacimiento = useSharedValue(nace ? 0 : FIN_NACIMIENTO);
  const entrada = useSharedValue(1);
  const salida = useSharedValue(0);
  const dx = useSharedValue(0);
  const dy = useSharedValue(0);
  const compresion = useSharedValue(0);
  const iniciado = useSharedValue(false);
  const miraX = useSharedValue(0);
  const miraY = useSharedValue(0);
  const salto = useSharedValue(0);
  const enfado = useSharedValue(0);
  const temblor = useSharedValue(0);
  const lleva = useSharedValue({ x: 0, y: 0 });
  const toques = useSharedValue<number[]>([]);
  const fuera = useSharedValue(0);
  const fueraY = useSharedValue(0);
  // la mirada de fuera (onboarding): se sigue con muelle; un toque la sustituye un rato
  useLayoutEffect(() => {
    miraX.value = withSpring(mirada?.x ?? 0, MIRA);
    miraY.value = withSpring(mirada?.y ?? 0, MIRA);
  }, [mirada?.x, mirada?.y, miraX, miraY]);
  const retirar = useCallback((actual: GestoAtenta, anterior: GestoAtenta) => {
    montar((previas) => previas.actual === actual && previas.anterior === anterior ? { actual } : previas);
  }, []);

  useLayoutEffect(() => {
    const comenzarNacimiento = nace && !pidioNacimiento.current;
    const cancelarNacimiento = !nace && pidioNacimiento.current;
    pidioNacimiento.current = nace;
    if (ultimoGesto.current !== gesto) {
      montar({ actual: gesto, anterior: ultimoGesto.current });
      ultimoGesto.current = gesto;
    } else if (comenzarNacimiento || cancelarNacimiento) {
      montar({ actual: gesto });
    }
    scheduleOnUI(
      (siguiente: GestoAtenta, bucle: number, tiempo: number, nacer: boolean, abortar: boolean) => {
        "worklet";
        if (abortar) relojNacimiento.value = FIN_NACIMIENTO;
        if (nacer) {
          relojNacimiento.value = 0;
          relojNacimiento.value = withTiming(FIN_NACIMIENTO, { ...RELOJ, duration: FIN_NACIMIENTO });
        }
        const previa = reproduccion.value;
        const cambia = iniciado.value && previa.gesto !== siguiente;
        if (cambia) {
          reproduccion.value = {
            gesto: siguiente,
            anterior: { gesto: previa.gesto, fase: fase.value, edad: edad.value },
            correccion: conservarVelocidad(previa, fase.value, edad.value, siguiente),
          };
          salida.value = limitar(entrada.value);
          salida.value = withSpring(0, { ...ACCESORIOS, velocity: 0 }, (termina) => {
            if (termina) scheduleOnRN(retirar, siguiente, previa.gesto);
          });
          entrada.value = 0;
          entrada.value = withDelay(68, withSpring(1, { ...ACCESORIOS, velocity: 0 }), ReduceMotion.Never);
        } else if (!iniciado.value || nacer || abortar) {
          reproduccion.value = { gesto: siguiente };
          entrada.value = 1;
          salida.value = 0;
        } else {
          return;
        }
        iniciado.value = true;
        fase.value = 0;
        edad.value = 0;
        const espera = Math.max(0, nacimiento.fin - relojNacimiento.value);
        const recorrido = withTiming(bucle || tiempo, { ...RELOJ, duration: bucle || tiempo });
        const ciclo = bucle ? withRepeat(recorrido, -1, false, undefined, ReduceMotion.Never) : recorrido;
        fase.value = withDelay(espera, ciclo, ReduceMotion.Never);
        edad.value = withDelay(espera, withTiming(RELOJ_ENTRADA, { ...RELOJ, duration: RELOJ_ENTRADA }), ReduceMotion.Never);
      },
      gesto, periodo, duracion, comenzarNacimiento, cancelarNacimiento,
    );
  }, [gesto, periodo, duracion, nace, reproduccion, fase, edad, relojNacimiento, entrada, salida, iniciado, retirar]);

  const viva = useDerivedValue<Muestra>(() => {
    const tNace = relojNacimiento.value;
    const aparece = limitar((tNace - nacimiento.fin) / (FIN_NACIMIENTO - nacimiento.fin));
    return {
      gesto: reproduccion.value.gesto, pose: poseEn(reproduccion.value.gesto, fase.value),
      edad: edad.value, peso: limitar(entrada.value) * aparece,
    };
  });

  const retirada = useDerivedValue<Muestra>(() => {
    const anterior = reproduccion.value.anterior;
    const peso = limitar(salida.value);
    if (!anterior || peso < .001) return { ...viva.value, peso: 0 };
    return { gesto: anterior.gesto, pose: poseEn(anterior.gesto, anterior.fase + edad.value), edad: anterior.edad + edad.value, peso };
  });

  // Tres d cambian durante el morph y SVG vuelve a parsearlos. Un solo
  // muestreo compartido alimenta el cuerpo y la cara. Solo se montan los
  // accesorios de las dos poses visibles y no hay llamadas a JS por cuadro.
  const dibujo = useDerivedValue(() => {
    const actual = viva.value;
    const { gesto: activo, correccion } = reproduccion.value;
    let pose = orientar(actual.pose, activo);
    if (correccion && actual.edad < RELOJ_ENTRADA) {
      const [a, b] = matrizMuelle(actual.edad, motionSprings.bridge);
      pose = poseMezclada(pose, vectorPose(pose).map((n, i) =>
        n + a * correccion.diferencia[i]! + b * correccion.velocidad[i]!));
    }
    const x = dx.value, y = dy.value;
    const estiramiento = .065 * limitar(Math.hypot(x, y) / 9);
    const sy = limitar(pose.sy - compresion.value + estiramiento - .04 * enfado.value, .75, 1.27);
    const mx = miraX.value, my = miraY.value, e = enfado.value;
    pose = {
      ...pose, x: pose.x + x + 1.2 * mx, y: pose.y + y + salto.value, r: pose.r - .5 * x - 2.2 * mx + temblor.value, sy,
      eyes: fruncir(desplazar(pose.eyes, 3.6 * mx, 2.6 * my), e), mouth: desplazar(pose.mouth, 3.2 * mx, 2.2 * my + 1.2 * e),
    };
    let granMatriz = entorno(pose);
    let cuerpoMatriz = volumen(pose);
    let opacidadCara = 1;
    const tNace = relojNacimiento.value;
    if (tNace < FIN_NACIMIENTO) {
      const n = nacimientoEn(Math.min(tNace, nacimiento.fin));
      opacidadCara = limitar((tNace - nacimiento.fin) / (FIN_NACIMIENTO - nacimiento.fin));
      const p = opacidadCara * opacidadCara * (3 - 2 * opacidadCara);
      const base = matriz(n.x, n.y, n.r);
      const escala = matriz(0, 0, 0, n.sx, n.sy, 50, 53);
      granMatriz = [
        base[0] + (granMatriz[0] - base[0]) * p, base[1] + (granMatriz[1] - base[1]) * p,
        base[2] + (granMatriz[2] - base[2]) * p, base[3] + (granMatriz[3] - base[3]) * p,
        base[4] + (granMatriz[4] - base[4]) * p, base[5] + (granMatriz[5] - base[5]) * p,
      ];
      cuerpoMatriz = [
        escala[0] + (cuerpoMatriz[0] - escala[0]) * p, 0, 0,
        escala[3] + (cuerpoMatriz[3] - escala[3]) * p,
        escala[4] + (cuerpoMatriz[4] - escala[4]) * p, escala[5] + (cuerpoMatriz[5] - escala[5]) * p,
      ];
      pose = { ...pose, body: interpolarVector(n.body, pose.body, p) };
    }
    return {
      granMatriz, cuerpoMatriz, cuerpo: dCuerpo(pose.body), ojos: dOjos(pose.eyes), boca: dDosCurvas(pose.mouth),
      opacidadCara, opacidadBoca: opacidadCara * limitar(pose.visible), grosor: pose.width,
    };
  });
  const mundo = useAnimatedProps(() => ({ matrix: dibujo.value.granMatriz }));
  const forma = useAnimatedProps(() => ({ matrix: dibujo.value.cuerpoMatriz }));
  const cuerpoProps = useAnimatedProps(() => ({ d: dibujo.value.cuerpo }));
  const ojosProps = useAnimatedProps(() => ({
    d: dibujo.value.ojos, strokeWidth: dibujo.value.grosor, opacity: dibujo.value.opacidadCara,
  }));
  const bocaProps = useAnimatedProps(() => ({ d: dibujo.value.boca, opacity: dibujo.value.opacidadBoca }));

  const unidades = 55 / size;
  const pan = usePanGesture({
    minDistance: 6,
    maxPointers: 1,
    onUpdate: (ev) => {
      dx.value = withSpring(limitar(ev.translationX * unidades, -10, 10),
        { ...GESTO, velocity: limitar(ev.velocityX * unidades, -120, 120) });
      dy.value = withSpring(limitar(ev.translationY * unidades, -9, 9),
        { ...GESTO, velocity: limitar(ev.velocityY * unidades, -120, 120) });
    },
    onDeactivate: (ev) => {
      dx.value = withSpring(0, { ...GESTO, velocity: limitar(ev.velocityX * unidades, -120, 120) });
      dy.value = withSpring(0, { ...GESTO, velocity: limitar(ev.velocityY * unidades, -120, 120) });
    },
  });
  const tap = useTapGesture({
    maxDistance: 6,
    onActivate: () => {
      compresion.value = withSequence(ReduceMotion.Never,
        withSpring(.13, { ...GESTO, velocity: .4, energyThreshold: .028 }),
        withSpring(0, { ...GESTO, velocity: 0 }),
      );
      if (onPress) scheduleOnRN(onPress);
    },
  });
  const tacto = useExclusiveGestures(pan, tap);

  /* ---------- interactiva: tocar, mirar, enfadarse y arrastrar ---------- */
  const avisarToque = (n: number) => alTocar?.(n);
  const avisarArrastre = (activo: boolean) => alArrastrar?.(activo);
  const arrastre = usePanGesture({
    minDistance: 4,
    maxPointers: 1,
    enabled: interactiva,
    onActivate: () => {
      lleva.value = { x: fuera.value, y: fueraY.value };
      scheduleOnRN(avisarArrastre, true);
    },
    onUpdate: (ev) => {
      fuera.value = lleva.value.x + ev.translationX;
      fueraY.value = lleva.value.y + ev.translationY;
      // se estira hacia donde va y mira hacia allí
      dx.value = withSpring(limitar(ev.velocityX * unidades * .012, -8, 8), GESTO);
      dy.value = withSpring(limitar(ev.velocityY * unidades * .012, -7, 7), GESTO);
      miraX.value = withSpring(limitar(ev.translationX / 80, -1, 1), MIRA);
      miraY.value = withSpring(limitar(ev.translationY / 80, -1, 1), MIRA);
    },
    onDeactivate: (ev) => {
      fuera.value = withSpring(0, { ...VUELTA, velocity: ev.velocityX });
      fueraY.value = withSpring(0, { ...VUELTA, velocity: ev.velocityY });
      dx.value = withSpring(0, GESTO);
      dy.value = withSpring(0, GESTO);
      miraX.value = withDelay(500, withSpring(0, MIRA));
      miraY.value = withDelay(500, withSpring(0, MIRA));
      // al soltarla, un pequeño aterrizaje
      compresion.value = withSequence(ReduceMotion.Never, withSpring(.09, { ...ATERRIZA, velocity: .3 }), withSpring(0, ATERRIZA));
      scheduleOnRN(avisarArrastre, false);
    },
  });
  const golpe = useTapGesture({
    maxDistance: 8,
    enabled: interactiva,
    onActivate: (ev) => {
      const ahora = Date.now();
      const lista = [...toques.value.filter((t) => ahora - t < VENTANA_TOQUES_MS), ahora];
      toques.value = lista;
      const seguidos = lista.length;
      // mira hacia el dedo y, al rato, vuelve
      const mx = limitar((ev.x - size / 2) / (size / 2), -1, 1);
      const my = limitar((ev.y - size / 2) / (size / 2), -1, 1);
      miraX.value = withSequence(ReduceMotion.Never, withSpring(mx, MIRA), withDelay(1300, withSpring(mirada?.x ?? 0, MIRA)));
      miraY.value = withSequence(ReduceMotion.Never, withSpring(my, MIRA), withDelay(1300, withSpring(mirada?.y ?? 0, MIRA)));
      // bota: se agacha, sube con peso y cae con muelle
      compresion.value = withSequence(ReduceMotion.Never,
        withTiming(.1, { duration: 90, easing: Easing.out(Easing.quad) }),
        withSpring(-.05, { ...ATERRIZA, velocity: 0 }),
        withSpring(0, ATERRIZA),
      );
      salto.value = withSequence(ReduceMotion.Never,
        withDelay(70, withTiming(-9, { duration: 210, easing: Easing.out(Easing.cubic) })),
        withSpring(0, { ...ATERRIZA, velocity: 30 }),
      );
      if (seguidos >= TOQUES_ENFADO) {
        enfado.value = withSequence(ReduceMotion.Never, withSpring(1, ENFADO), withDelay(1700, withSpring(0, ENFADO)));
        temblor.value = withSequence(ReduceMotion.Never,
          withTiming(-5, { duration: 60 }), withTiming(5, { duration: 90 }), withTiming(-4, { duration: 90 }),
          withTiming(3, { duration: 90 }), withSpring(0, ENFADO),
        );
        // sin reiniciar la cuenta: si sigues tocando, sigue enfadada hasta que la dejas en paz
      }
      scheduleOnRN(avisarToque, seguidos);
    },
  });
  const manos = useExclusiveGestures(arrastre, golpe);
  const fueraSt = useAnimatedStyle(() => ({ transform: [{ translateX: fuera.value }, { translateY: fueraY.value }] }));

  useLayoutEffect(() => () => {
    // withRepeat es infinito mientras el avatar está montado.
    cancelAnimation(fase);
    cancelAnimation(edad);
    cancelAnimation(relojNacimiento);
    cancelAnimation(entrada);
    cancelAnimation(salida);
    cancelAnimation(dx);
    cancelAnimation(dy);
    cancelAnimation(compresion);
    cancelAnimation(salto);
    cancelAnimation(enfado);
    cancelAnimation(temblor);
    cancelAnimation(miraX);
    cancelAnimation(miraY);
    cancelAnimation(fuera);
    cancelAnimation(fueraY);
    iniciado.value = false;
  }, [fase, edad, relojNacimiento, entrada, salida, dx, dy, compresion, iniciado, salto, enfado, temblor, miraX, miraY, fuera, fueraY]);

  const colores = { cuerpo, cara, acento };
  const accesorios = (lado: "front" | "back") => <>
    {capas.anterior && <Accesorios key={capas.anterior} gesto={capas.anterior} fuente={{ viva: retirada }} lado={lado} colores={colores} />}
    <Accesorios key={capas.actual} gesto={capas.actual} fuente={{ viva }} lado={lado} colores={colores} />
  </>;
  const lienzo = <View collapsable={false} accessible accessibilityRole={onPress ? "button" : "image"}
      accessibilityLabel={`Atenta · ${label}`} accessibilityActions={onPress ? [ACCION] : undefined}
      onAccessibilityAction={onPress ? (event) => {
        if (event.nativeEvent.actionName === ACCION.name) onPress();
      } : undefined}>
      <Lienzo size={size}>
        <AG animatedProps={mundo}>
          {accesorios("back")}
          <AG animatedProps={forma}>
            <APath animatedProps={cuerpoProps} fill={cuerpo} />
            <APath animatedProps={ojosProps} stroke={cara} />
            <APath animatedProps={bocaProps} stroke={cara} strokeWidth={3.6} />
            {nace && <TintaNacimiento reloj={relojNacimiento} cara={cara} />}
          </AG>
          {accesorios("front")}
        </AG>
      </Lienzo>
    </View>;
  if (interactiva)
    return <GestureDetector gesture={manos}>
      <Animated.View style={fueraSt}>{lienzo}</Animated.View>
    </GestureDetector>;
  // Sin `onPress`, Atenta no atiende toques: los recibe quien la contiene (la cabecera abre la Actividad).
  return onPress ? <GestureDetector gesture={tacto}>{lienzo}</GestureDetector> : lienzo;
}

export function Atenta(props: AtentaProps) {
  const quieta = useReducedMotion();
  if (!quieta) return <AtentaActiva {...props} />;
  const retrato = <AtentaFija {...props} />;
  const alPulsar = props.onPress ?? (props.interactiva && props.alTocar ? () => props.alTocar?.(1) : undefined);
  if (!alPulsar) return retrato;
  return <Pressable onPress={alPulsar} accessibilityRole="button"
    accessibilityLabel={`Atenta · ${planAtenta(props.gesto).label}`}>
    {retrato}
  </Pressable>;
}
