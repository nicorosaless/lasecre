import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, ScrollView, TextInput, View, type TextInputProps } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { analizarEnlace, normalizarCodigoCorto, normalizarUrl } from "../api/sesion";
import type { Sesion } from "../api/tipos";
import { NOMBRE_TITULO } from "../datos/demo";
import { useModo } from "../estado/modo";
import { useSesion } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { R } from "../tema/tokens";
import { Boton, Cara, SeccionH, Tarjeta, Titulo, Tx } from "../ui/base";
import { Fondo } from "../ui/fondo";
import { Icono } from "../ui/Icono";

/**
 * Emparejar este iPhone con la máquina (contrato v1, §3): abrir el enlace
 * `secre://emparejar?…` (o el QR, que lo abre la cámara), pegarlo aquí, o escribir
 * la dirección y el código corto `XXXX-XXXX` que enseña la web de bienvenida.
 * Fuera del navegador de pantallas: se pinta en lugar de la app mientras no hay sesión.
 * El enlace que abre la app lo recibe `App` (decide si va antes la bienvenida) y llega aquí
 * como `oferta`: se intenta una vez y se avisa con `alUsarOferta`.
 */
export function EmparejarPantalla({
  onListo,
  oferta,
  alUsarOferta,
  explicarQr,
}: {
  onListo?: (s: Sesion) => void;
  oferta?: { url: string; codigo: string } | null;
  alUsarOferta?: () => void;
  /** viene de «Escanear el QR» de la bienvenida: cómo se escanea */
  explicarQr?: boolean;
}) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { emparejar, revocada } = useSesion();
  const { setDemo } = useModo();
  const [enlace, setEnlace] = useState("");
  const [direccion, setDireccion] = useState("");
  const [codigo, setCodigo] = useState("");
  const [nombre, setNombre] = useState("iPhone");
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const intentar = useCallback(
    async (url: string, cod: string) => {
      setError(null);
      setOcupado(true);
      try {
        const s = await emparejar({ url, codigo: cod, nombre });
        onListo?.(s);
      } catch (e) {
        setError(e instanceof Error ? e.message : "No se ha podido emparejar");
      } finally {
        setOcupado(false);
      }
    },
    [emparejar, nombre, onListo],
  );

  /* el enlace que abrió la app (QR o toque), al arrancar o con la app abierta: una vez cada uno */
  useEffect(() => {
    if (!oferta) return;
    alUsarOferta?.();
    void intentar(oferta.url, oferta.codigo);
    // solo con cada oferta nueva: `intentar` cambia con el nombre y no debe reabrir el enlace
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [oferta]);

  const conEnlace = () => {
    const oferta = analizarEnlace(enlace);
    if (!oferta) return setError("Ese enlace no es de emparejar. Empieza por secre://emparejar");
    void intentar(oferta.url, oferta.codigo);
  };

  const conCodigo = () => {
    const url = normalizarUrl(direccion);
    const cod = normalizarCodigoCorto(codigo);
    if (!url) return setError("Revisa la dirección de tu máquina");
    if (!cod) return setError("El código son 8 letras y números, como ABCD-EFGH");
    void intentar(url, cod);
  };

  /* «abcdefgh» → «ABCD-EFGH» mientras se escribe */
  const escribirCodigo = (v: string) => {
    const limpio = v.toUpperCase().replace(/[^0-9A-Z]/g, "").slice(0, 8);
    setCodigo(limpio.length > 4 ? `${limpio.slice(0, 4)}-${limpio.slice(4)}` : limpio);
  };

  const campo: TextInputProps = {
    placeholderTextColor: t.t3,
    autoCapitalize: "none",
    autoCorrect: false,
    editable: !ocupado,
    style: { fontSize: 17, lineHeight: 22, color: t.t1, backgroundColor: t.btn2, borderRadius: R.campo, paddingHorizontal: 14, paddingVertical: 11 },
  };

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Fondo />
      <ScrollView
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
        contentContainerStyle={{ paddingTop: ins.top + 40, paddingBottom: Math.max(ins.bottom, 20) + 40, paddingHorizontal: 16 }}
      >
        <View style={{ alignItems: "center", marginBottom: 16 }}>
          <Cara size={72} sombra />
        </View>
        {/* pulsación larga: «Datos de demostración», como el título de Apariencia abre el menú de demo */}
        <Titulo onLongPress={() => setDemo(true)}>Empareja tu iPhone</Titulo>
        <Tx v="apoyo" c="t2" style={{ marginHorizontal: 4, marginBottom: 16 }}>
          Escanea el QR que te enseña tu máquina o abre su enlace. {NOMBRE_TITULO} vivirá allí; este iPhone solo le habla.
        </Tx>

        {explicarQr ? (
          <Tarjeta style={{ marginBottom: 12, flexDirection: "row", gap: 12, alignItems: "center" }}>
            <Icono n="cam" size={22} color={t.t1} />
            <Tx v="apoyo" style={{ flex: 1 }}>
              Abre la Cámara del iPhone y apunta al QR que te enseña tu ordenador. {NOMBRE_TITULO} se abre sola y se empareja.
            </Tx>
          </Tarjeta>
        ) : null}

        {revocada ? (
          <Tarjeta style={{ marginBottom: 12 }}>
            <Tx v="apoyoM" c="warn">
              Este iPhone ya no está emparejado. Pide un código nuevo en tu máquina.
            </Tx>
          </Tarjeta>
        ) : null}

        <SeccionH icono="conn">Con el enlace</SeccionH>
        <Tarjeta style={{ gap: 12 }}>
          <TextInput {...campo} value={enlace} onChangeText={setEnlace} placeholder="Pega el enlace secre://…" keyboardType="url" />
          <Boton tipo="pri" onPress={conEnlace} disabled={ocupado || !enlace.trim()}>
            Emparejar
          </Boton>
        </Tarjeta>

        <SeccionH icono="key">Con el código</SeccionH>
        <Tarjeta style={{ gap: 12 }}>
          <TextInput {...campo} value={direccion} onChangeText={setDireccion} placeholder="Dirección, p. ej. tu-maquina.ts.net:8469" keyboardType="url" />
          <TextInput
            {...campo}
            value={codigo}
            onChangeText={escribirCodigo}
            placeholder="Código XXXX-XXXX"
            autoCapitalize="characters"
            maxLength={9}
          />
          <TextInput {...campo} value={nombre} onChangeText={setNombre} placeholder="Nombre de este iPhone" autoCapitalize="sentences" />
          <Boton tipo="pri" onPress={conCodigo} disabled={ocupado || !direccion.trim() || codigo.length < 9}>
            Emparejar
          </Boton>
        </Tarjeta>

        {ocupado ? (
          <View style={{ flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center", marginTop: 20 }}>
            <ActivityIndicator color={t.t2} />
            <Tx v="apoyo" c="t2">
              Emparejando…
            </Tx>
          </View>
        ) : null}
        {error ? (
          <Tx v="apoyoM" c="hot" accessibilityLiveRegion="polite" style={{ marginTop: 20, marginHorizontal: 4, textAlign: "center" }}>
            {error}
          </Tx>
        ) : null}
      </ScrollView>
    </View>
  );
}
