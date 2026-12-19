import { useNavigation, type NavigationProp } from "@react-navigation/native";

import type { IdAprobacion } from "./datos/demo";

export type Rutas = {
  Principal: undefined;
  Conexiones: undefined;
  Ficha: { nombre: string };
  Apariencia: undefined;
  /** el sitio único de lo de la app (engranaje del cajón) */
  Configuracion: undefined;
  Dispositivos: undefined;
  /** «Cómo funciona Naru»: los pasos 1–4 de la bienvenida */
  Bienvenida: undefined;
  Demo: undefined;
  /** quiz de 5 preguntas tras emparejar y «Esta semana» (`pantallas/Onboarding.tsx`) */
  Onboarding: undefined;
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
