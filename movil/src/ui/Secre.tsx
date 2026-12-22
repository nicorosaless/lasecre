import { useState } from "react";
import { View, type StyleProp, type ViewStyle } from "react-native";

import type { PoseMiga } from "../estado/navegador";
import { useApariencia } from "../tema/apariencia";
import { Atenta, AtentaFija, type GestoAtenta } from "./Atenta";

/**
 * La secre en pantalla: Atenta (La persona, 2026-12-15) con el color de La secre que se elige en Apariencia.
 * Sustituye a Miga; las poses de la app se quedan y cada una se pinta con su gesto.
 */

const GESTO: Record<PoseMiga, GestoAtenta> = {
  reposo: "reposo",
  trabajando: "conduce",
  esperandote: "esperando",
  hecho: "hecho",
  sinconexion: "sinConexion",
};

export const DESCRIPCION_POSE: Record<PoseMiga, string> = {
  reposo: "La secre en reposo",
  trabajando: "La secre trabajando",
  esperandote: "La secre te espera",
  hecho: "La secre ha terminado",
  sinconexion: "La secre sin conexión",
};

export function SecreAnimada({ pose, size, nace, style }: { pose: PoseMiga; size: number; nace?: boolean; style?: StyleProp<ViewStyle> }) {
  const { cuerpo, cara } = useApariencia().colorSecre;
  return (
    <View accessible accessibilityRole="image" accessibilityLabel={DESCRIPCION_POSE[pose]} style={[{ width: size, height: size }, style]}>
      <Atenta gesto={GESTO[pose]} size={size} cuerpo={cuerpo} cara={cara} nace={nace} />
    </View>
  );
}

/**
 * La secre que se toca y se arrastra (cabecera, Apariencia): bota, mira hacia el dedo y avisa con
 * cuántos toques lleva; mientras la arrastras pone cara de arrastre. Quien la usa pinta el bocadillo.
 */
export function SecreViva({
  pose,
  size,
  alTocar,
  etiqueta,
  pausada,
}: {
  pose: PoseMiga;
  size: number;
  alTocar?: (seguidos: number) => void;
  etiqueta?: string;
  /** no se ve (pantalla encima, cajón abierto): no anima */
  pausada?: boolean;
}) {
  const { cuerpo, cara } = useApariencia().colorSecre;
  const [arrastrando, setArrastrando] = useState(false);
  return (
    <View
      accessible
      accessibilityRole="button"
      accessibilityLabel={etiqueta ?? DESCRIPCION_POSE[pose]}
      accessibilityHint="Tócala para ver en qué está. También la puedes arrastrar."
      accessibilityActions={[{ name: "activate" }]}
      onAccessibilityAction={() => alTocar?.(1)}
      style={{ width: size, height: size }}
    >
      <Atenta gesto={arrastrando ? "arrastre" : GESTO[pose]} size={size} cuerpo={cuerpo} cara={cara} interactiva alTocar={alTocar} alArrastrar={setArrastrando} pausada={pausada} />
    </View>
  );
}

/** Lo que dice el bocadillo al tocarla: lo que está haciendo o, con muchos toques, que pare. */
export function textoBocadillo(pose: PoseMiga, linea: string | null, seguidos: number): string {
  if (seguidos >= 4) return "¡Eh! Que me mareas.";
  if (linea) return linea;
  if (pose === "sinconexion") return "No llego a tu ordenador. Sigo intentándolo.";
  if (pose === "esperandote") return "Te espero: tengo algo para que lo mires.";
  if (pose === "hecho") return "Listo, ya está hecho.";
  return "Estoy atenta. Ahora mismo no tengo nada en marcha.";
}

/** Un fotograma fijo por pose: la Live Activity no anima (§4.6). */
export function SecreFija({ pose, size }: { pose: PoseMiga; size: number }) {
  const { cuerpo, cara } = useApariencia().colorSecre;
  return (
    <View accessible accessibilityRole="image" accessibilityLabel={DESCRIPCION_POSE[pose]} style={{ width: size, height: size }}>
      <AtentaFija gesto={GESTO[pose]} size={size} cuerpo={cuerpo} cara={cara} />
    </View>
  );
}
