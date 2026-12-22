import { Linking } from "react-native";

export const TAILSCALE_APP_STORE = "https://apps.apple.com/app/tailscale/id1470499037";

/** Abre Tailscale; si no está instalado, su ficha de la App Store. */
export function abrirTailscale(): void {
  Linking.openURL("tailscale://").catch(() => Linking.openURL(TAILSCALE_APP_STORE).catch(() => {}));
}
