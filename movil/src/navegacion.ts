import { useNavigation, type NavigationProp } from "@react-navigation/native";

import type { IdAprobacion } from "./datos/demo";
import type { EscenaOnboarding } from "./datos/onboardingDemo";

/** Lo de antes de emparejar, en la demo: desde qué estado se abre. */
export type EscenaEntrada = "inicio" | "escaner" | "sin_permiso" | "codigo" | "sin_red" | "caducado";

export type Rutas = {
  Principal: undefined;
  Conexiones: undefined;
  Ficha: { nombre: string };
  Apariencia: undefined;
  /** el sitio único de lo de la app (engranaje del cajón) */
  Configuracion: undefined;
  Dispositivos: undefined;
  /** «Cómo funciona la secre», en una pantalla */
  Bienvenida: undefined;
  Demo: undefined;
  /** bienvenida, escáner y emparejar con datos de demostración; en real van fuera del navegador (`App`) */
  Entrada: { escena: EscenaEntrada };
  /** el modelo y las herramientas tras emparejar (`pantallas/onboarding/`); `escena`, solo en la demo */
  Onboarding: { escena?: EscenaOnboarding } | undefined;
  /** la versión de tu ordenador, buscar, instalar y el canal (`pantallas/Actualizar.tsx`, contratos §6) */
  Actualizar: undefined;
  /** «Informar de un fallo»: los borradores de issue de tu ordenador (`pantallas/Informes.tsx`, contratos §7) */
  Informes: undefined;
  Actividad: undefined;
  Editor: { id: IdAprobacion };
  /** `demo`: la de la galería, sin micro ni caja aunque la app esté en real */
  Previa: { demo?: boolean } | undefined;
  Llamada: { demo?: boolean } | undefined;
  /** `navegador`: maqueta de la Live Activity del navegador (§4.6) */
  LiveActivity: { navegador?: "trabajando" | "esperandote" | "hecha" } | undefined;
  /** pantalla Navegador a pantalla completa (§4.5) */
  Navegador: { tarea: string };
  /** ficha del ordenador (§4.8) */
  Ordenador: undefined;
  /** hoja para añadir o cambiar una contraseña */
  Secreto: { sitio?: string; usuario?: string };
};

export function useNav() {
  return useNavigation<NavigationProp<Rutas>>();
}
