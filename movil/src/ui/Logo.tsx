import { useState } from "react";
import { Image, Text, View } from "react-native";
import Svg, { Path } from "react-native-svg";

import type { Marca } from "../estado/conexiones";
import { colorLogo } from "../estado/conexiones";
import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Baldosa, Ilus } from "./base";
import { LOGOS, type SlugLogo } from "./logos";

/** Logo de marca (Simple Icons) en su color sobre la baldosa neutra de siempre. */
export function Logo({ slug, size = 40 }: { slug: SlugLogo; size?: number }) {
  const t = useTema();
  const l = LOGOS[slug];
  const lado = Math.round(size * 0.55);
  return (
    <View
      accessible
      accessibilityLabel={l.titulo}
      style={{ width: size, height: size, borderRadius: R.baldosa, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center", borderCurve: "continuous" }}
    >
      <Svg width={lado} height={lado} viewBox="0 0 24 24">
        <Path d={l.path} fill={colorLogo(l.hex, t.t1)} />
      </Svg>
    </View>
  );
}

/** La inicial de una app sin logo: letra blanca sobre un tono sólido estable por app. */
export function Inicial({ letra, tono, size = 40 }: { letra: string; tono: string; size?: number }) {
  return (
    <View
      accessible={false}
      style={{ width: size, height: size, borderRadius: R.baldosa, backgroundColor: tono, alignItems: "center", justifyContent: "center", borderCurve: "continuous" }}
    >
      <Text style={{ color: "#FFFFFF", fontSize: Math.round(size * 0.45), fontWeight: "600" }} allowFontScaling={false}>
        {letra}
      </Text>
    </View>
  );
}

/** El logo de Composio (en caché de imagen del sistema), con la inicial debajo mientras carga o si falla. */
function Remoto({ url, letra, tono, size }: { url: string; letra: string; tono: string; size: number }) {
  const t = useTema();
  const [fallo, setFallo] = useState(false);
  if (fallo) return <Inicial letra={letra} tono={tono} size={size} />;
  const lado = Math.round(size * 0.62);
  return (
    <View style={{ width: size, height: size, borderRadius: R.baldosa, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center", borderCurve: "continuous" }}>
      <Image source={{ uri: url, cache: "force-cache" }} style={{ width: lado, height: lado }} resizeMode="contain" onError={() => setFallo(true)} accessibilityIgnoresInvertColors />
    </View>
  );
}

/** Lo que va a la izquierda de una fila de Conexiones: logo, ilustración, icono o inicial, siempre de `size` pt. */
export function MarcaVista({ marca, size = 40 }: { marca: Marca; size?: number }) {
  if (marca.tipo === "logo") return <Logo slug={marca.slug} size={size} />;
  if (marca.tipo === "ilus") return <Ilus n={marca.n} size={size} />;
  if (marca.tipo === "remoto") return <Remoto url={marca.url} letra={marca.letra} tono={marca.tono} size={size} />;
  if (marca.tipo === "inicial") return <Inicial letra={marca.letra} tono={marca.tono} size={size} />;
  return <Baldosa n={marca.n} size={size} />;
}
