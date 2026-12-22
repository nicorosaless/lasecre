import { CameraView, useCameraPermissions } from "expo-camera";
import * as Clipboard from "expo-clipboard";
import * as Haptics from "expo-haptics";
import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { AccessibilityInfo, ActivityIndicator, AppState, Linking, Pressable, StyleSheet, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { analizarEnlace, type Oferta } from "../api/enlace";
import { leerQr, REPETIR_AVISO_MS, type MemoriaQr } from "../estado/emparejar";
import { TemaLocal, useTema } from "../tema/apariencia";
import { crearTema, R } from "../tema/tokens";
import { Boton, Pulsable, Tx } from "../ui/base";
import { Icono } from "../ui/Icono";

export type EscenaEscaner = "camara" | "sin_permiso";

type Props = {
  /** ya hay un código en marcha o un fallo encima: la cámara no lee */
  pausado: boolean;
  /** lo ya leído; vive fuera para sobrevivir a los fallos */
  memoria: RefObject<MemoriaQr>;
  alLeer: (o: Oferta) => void;
  alCodigo: () => void;
  alCerrar: () => void;
  /** datos de demostración: sin cámara; tocar el recuadro es leer el QR */
  demo?: { escena: EscenaEscaner; leer: () => void };
};

/** El QR del servidor, con la cámara dentro de la app. Siempre en oscuro: manda la imagen. */
export function Escaner(p: Props) {
  const { acento } = useTema();
  const tema = useMemo(() => crearTema("oscuro", acento, "liso"), [acento]);
  return (
    <TemaLocal tema={tema}>
      <StatusBar style="light" />
      <EscanerVista {...p} />
    </TemaLocal>
  );
}

function EscanerVista({ pausado, memoria, alLeer, alCodigo, alCerrar, demo }: Props) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const [permiso, pedir, leerPermiso] = useCameraPermissions();
  const pedido = useRef(false);
  const [sinCamara, setSinCamara] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  const quitar = useRef<ReturnType<typeof setTimeout> | null>(null);

  /* se pide aquí, justo después de tocar «Escanear el QR»: se entiende para qué */
  useEffect(() => {
    if (demo || pedido.current || !permiso || permiso.granted || !permiso.canAskAgain) return;
    pedido.current = true;
    void pedir();
  }, [demo, permiso, pedir]);
  /* al volver de Ajustes */
  useEffect(() => {
    const sub = AppState.addEventListener("change", (s) => {
      if (s === "active") void leerPermiso();
    });
    return () => sub.remove();
  }, [leerPermiso]);
  useEffect(() => () => {
    if (quitar.current) clearTimeout(quitar.current);
  }, []);

  const avisar = useCallback((texto: string) => {
    setAviso(texto);
    AccessibilityInfo.announceForAccessibility(texto);
    Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning).catch(() => {});
    if (quitar.current) clearTimeout(quitar.current);
    quitar.current = setTimeout(() => setAviso(null), REPETIR_AVISO_MS);
  }, []);

  const alVer = useCallback(
    (texto: string) => {
      const r = leerQr(texto, memoria.current, Date.now());
      memoria.current = r.memoria;
      if (r.lectura.que === "avisar") avisar(r.lectura.texto);
      if (r.lectura.que === "emparejar") {
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
        alLeer(r.lectura.oferta);
      }
    },
    [memoria, avisar, alLeer],
  );

  const pegar = async () => {
    const oferta = analizarEnlace(await Clipboard.getStringAsync().catch(() => ""));
    if (oferta) alLeer(oferta);
    else avisar("Lo que has copiado no es mi enlace. Empieza por secre://emparejar");
  };

  const denegado = demo ? demo.escena === "sin_permiso" : !!permiso && !permiso.granted && !permiso.canAskAgain;
  const lista = !denegado && !sinCamara && (demo ? true : permiso?.granted === true);

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", overflow: "hidden" }}>
        {lista && !demo ? (
          <CameraView
            style={StyleSheet.absoluteFill}
            facing="back"
            active={!pausado}
            barcodeScannerSettings={{ barcodeTypes: ["qr"] }}
            onBarcodeScanned={pausado ? undefined : (r) => alVer(r.data)}
            onMountError={() => setSinCamara(true)}
          />
        ) : null}
        {lista ? (
          <Pressable
            accessible={!!demo}
            accessibilityLabel={demo ? "Simular la lectura del QR" : undefined}
            disabled={!demo}
            onPress={demo?.leer}
            style={{ width: "66%", maxWidth: 280, aspectRatio: 1, borderRadius: R.hoja, borderCurve: "continuous", borderWidth: 3, borderColor: t.t1 }}
          />
        ) : denegado || sinCamara ? (
          <View style={{ paddingHorizontal: 32, paddingTop: ins.top + 44, alignItems: "center", gap: 8 }}>
            <Icono n="cam" size={36} color={t.t2} />
            <Tx accessibilityRole="header" v="cuerpoM" style={{ textAlign: "center", marginTop: 4 }}>
              {denegado ? "No puedo usar la cámara" : "La cámara no se abre"}
            </Tx>
            <Tx v="apoyo" c="t2" style={{ textAlign: "center" }}>
              {denegado ? "Dame permiso en Ajustes, o pega el enlace o el código que te da tu servidor." : "Cierra otras apps que la usen, o pega el enlace o el código que te da tu servidor."}
            </Tx>
            {denegado ? (
              <View style={{ flexDirection: "row", alignSelf: "stretch", marginTop: 12 }}>
                <Boton tipo="pri" onPress={() => void Linking.openSettings().catch(() => {})}>
                  Abrir Ajustes
                </Boton>
              </View>
            ) : null}
          </View>
        ) : (
          <ActivityIndicator color={t.t2} />
        )}
        <Pulsable
          label="Cerrar"
          onPress={alCerrar}
          radio={22}
          style={{ position: "absolute", top: ins.top + 8, left: 16, width: 44, height: 44, borderRadius: 22, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}
        >
          <Icono n="close" size={20} color={t.t1} />
        </Pulsable>
      </View>
      <View style={{ backgroundColor: t.bg, paddingHorizontal: 16, paddingTop: 18, paddingBottom: Math.max(ins.bottom, 16) }}>
        {lista ? (
          <View style={{ marginBottom: 16, minHeight: 66 }}>
            <Tx v="cuerpoM" accessibilityRole="header" style={{ textAlign: "center" }}>
              Apunta al QR de tu servidor
            </Tx>
            <Tx v="apoyo" c={aviso ? "warn" : "t2"} style={{ textAlign: "center", marginTop: 4 }}>
              {aviso ?? "Sale en su terminal al acabar la instalación."}
            </Tx>
          </View>
        ) : aviso ? (
          <Tx v="apoyo" c="warn" style={{ textAlign: "center", marginBottom: 16 }}>
            {aviso}
          </Tx>
        ) : null}
        <View style={{ flexDirection: "row", gap: 10 }}>
          <Boton onPress={() => void pegar()}>Pegar el enlace</Boton>
          <Boton onPress={alCodigo}>Tengo un código</Boton>
        </View>
      </View>
    </View>
  );
}
