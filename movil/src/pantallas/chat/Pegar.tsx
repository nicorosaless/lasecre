/**
 * «Pegar lo copiado» (modo real): un chip discreto encima del compositor cuando hay algo en
 * el portapapeles. Preguntar si hay algo no salta el aviso de privacidad de iOS; leerlo sí
 * (o el «Permitir pegar» de iOS 16+), así que solo se lee al tocar el chip. Las reglas de
 * cuándo se ofrece viven en `estado/pegar` (puras, con tests).
 */
import * as Clipboard from "expo-clipboard";
import { useCallback, useEffect, useReducer, useRef } from "react";
import { AppState, Pressable, Text, View } from "react-native";

import { bytesDeDataUri, nombrePorDefecto, type Elegido } from "../../estado/adjuntos";
import { pegarInicial, reducirPegar, textoAPegar, TEXTO_PEGAR } from "../../estado/pegar";
import { useTema } from "../../tema/apariencia";
import { alSoltar, F } from "../../ui/base";
import { Icono } from "../../ui/Icono";

/**
 * `activo`: el chat a la vista (pestaña activa y pantalla enfocada). `texto`: lo que hay escrito,
 * para no ofrecer lo que ya está. Lo pegado va a `alTexto` (al compositor) o `alImagen` (adjunto).
 */
export function usePegar({
  activo,
  texto,
  alTexto,
  alImagen,
}: {
  activo: boolean;
  texto: React.RefObject<string>;
  alTexto: (t: string) => void;
  alImagen: (e: Elegido) => void;
}) {
  const [estado, dispatch] = useReducer(reducirPegar, pegarInicial);
  const activoRef = useRef(activo);
  activoRef.current = activo;

  const sondear = useCallback(async () => {
    if (!activoRef.current) return;
    try {
      const [hayTexto, hayImagen] = await Promise.all([Clipboard.hasStringAsync(), Clipboard.hasImageAsync()]);
      dispatch({ tipo: "sondeo", hayTexto, hayImagen, compositor: texto.current ?? "" });
    } catch {
      /* sin portapapeles no hay chip */
    }
  }, [texto]);

  /* al volver a primer plano con el chat abierto: pudo copiarse algo en otra app */
  useEffect(() => {
    let fuera = AppState.currentState === "background";
    const s = AppState.addEventListener("change", (e) => {
      if (e === "background") fuera = true;
      else if (e === "active" && fuera) {
        fuera = false;
        dispatch({ tipo: "volver" });
        void sondear();
      }
    });
    return () => s.remove();
  }, [sondear]);

  /* lo que se copia con la app abierta */
  useEffect(() => {
    const s = Clipboard.addClipboardListener(() => {
      dispatch({ tipo: "cambio" });
      void sondear();
    });
    return () => s.remove();
  }, [sondear]);

  /* al dejar el chat, el chip se va; al volver, se pregunta en el siguiente enfoque */
  useEffect(() => {
    if (!activo && estado.oferta) dispatch({ tipo: "sondeo", hayTexto: false, hayImagen: false, compositor: "" });
  }, [activo, estado.oferta]);

  const pegar = useCallback(async () => {
    const que = estado.oferta;
    if (!que) return;
    alSoltar("suave");
    try {
      if (que === "imagen") {
        const img = await Clipboard.getImageAsync({ format: "jpeg", jpegQuality: 0.85 });
        if (img?.data) alImagen({ nombre: nombrePorDefecto("Imagen pegada", new Date()), tipo: "image/jpeg", bytes: bytesDeDataUri(img.data), uri: img.data });
        dispatch({ tipo: "usado" });
        return;
      }
      const leido = await Clipboard.getStringAsync();
      const t = textoAPegar(texto.current ?? "", leido);
      if (t) alTexto(t);
      dispatch({ tipo: "usado", texto: leido });
    } catch {
      dispatch({ tipo: "usado" });
    }
  }, [estado.oferta, alImagen, alTexto, texto]);

  return { oferta: estado.oferta, sondear, pegar, cerrar: () => dispatch({ tipo: "cerrar" }) };
}

export type Pegar = ReturnType<typeof usePegar>;

export function ChipPegar({ p }: { p: Pegar }) {
  const t = useTema();
  if (!p.oferta) return null;
  const que = p.oferta === "imagen" ? TEXTO_PEGAR.imagen : TEXTO_PEGAR.texto;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", alignSelf: "flex-start", marginTop: 8, marginLeft: 8, height: 34, borderRadius: 17, backgroundColor: t.bs }}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${TEXTO_PEGAR.chip}, ${que}`}
        onPress={() => void p.pegar()}
        style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 6, height: 34, paddingLeft: 12, paddingRight: 4, borderRadius: 17, opacity: pressed ? 0.6 : 1 })}
      >
        <Icono n={p.oferta === "imagen" ? "photo" : "pegar"} size={16} color={t.t1} />
        <Text style={[F.nota, { color: t.t1, fontWeight: "500" }]}>{TEXTO_PEGAR.chip}</Text>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={TEXTO_PEGAR.cerrar}
        onPress={p.cerrar}
        hitSlop={{ top: 6, bottom: 6, left: 2, right: 6 }}
        style={{ width: 32, height: 34, alignItems: "center", justifyContent: "center" }}
      >
        <Icono n="close" size={14} trazo={2} color={t.t2} />
      </Pressable>
    </View>
  );
}
