import { requireOptionalNativeModule, type NativeModule } from "expo";

import type { EventoVoz } from "../estado/llamada";

declare class Telefono extends NativeModule<{
  abrir: (evento: { id: string }) => void;
  /** la llamada real (`VozNaru.swift`): fase, micro, nivel y fallos de la web de la voz */
  voz: (evento: EventoVoz) => void;
}> {
  sesion(url: string, token: string): Promise<void>;
  reintentar(): Promise<number>;
  leerBandeja(base: string, token: string): Promise<string | null>;
  guardarBandeja(base: string, token: string, texto: string): Promise<void>;
  olvidar(): Promise<void>;
  activar(pedir: boolean): Promise<string>;
  estado(): Promise<string>;
  dictar(ruta: string): Promise<string | null>;
  vozEmpezar(): Promise<void>;
  vozSilenciar(si: boolean): Promise<void>;
  vozSonido(): Promise<void>;
  vozReintentar(): Promise<void>;
  vozColgar(): Promise<void>;
}

export const telefono = requireOptionalNativeModule<Telefono>("NaruNativo");
