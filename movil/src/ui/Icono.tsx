// uno a uno: importar de la raíz mete en la app los 6.900 iconos de la librería (12 MB más)
import IconAdjustmentsHorizontal from "@tabler/icons-react-native/IconAdjustmentsHorizontal";
import IconAlertTriangle from "@tabler/icons-react-native/IconAlertTriangle";
import IconArrowBackUp from "@tabler/icons-react-native/IconArrowBackUp";
import IconArrowUp from "@tabler/icons-react-native/IconArrowUp";
import IconBan from "@tabler/icons-react-native/IconBan";
import IconBell from "@tabler/icons-react-native/IconBell";
import IconBolt from "@tabler/icons-react-native/IconBolt";
import IconBook from "@tabler/icons-react-native/IconBook";
import IconBrandGithub from "@tabler/icons-react-native/IconBrandGithub";
import IconBuildingBank from "@tabler/icons-react-native/IconBuildingBank";
import IconBulb from "@tabler/icons-react-native/IconBulb";
import IconBulbFilled from "@tabler/icons-react-native/IconBulbFilled";
import IconCalendar from "@tabler/icons-react-native/IconCalendar";
import IconCamera from "@tabler/icons-react-native/IconCamera";
import IconCategory2 from "@tabler/icons-react-native/IconCategory2";
import IconCategory2Filled from "@tabler/icons-react-native/IconCategory2Filled";
import IconCheck from "@tabler/icons-react-native/IconCheck";
import IconChevronDown from "@tabler/icons-react-native/IconChevronDown";
import IconChevronLeft from "@tabler/icons-react-native/IconChevronLeft";
import IconChevronRight from "@tabler/icons-react-native/IconChevronRight";
import IconClipboardText from "@tabler/icons-react-native/IconClipboardText";
import IconClock from "@tabler/icons-react-native/IconClock";
import IconCloudOff from "@tabler/icons-react-native/IconCloudOff";
import IconCoin from "@tabler/icons-react-native/IconCoin";
import IconCopy from "@tabler/icons-react-native/IconCopy";
import IconCursorText from "@tabler/icons-react-native/IconCursorText";
import IconDeviceLaptop from "@tabler/icons-react-native/IconDeviceLaptop";
import IconDeviceMobile from "@tabler/icons-react-native/IconDeviceMobile";
import IconDots from "@tabler/icons-react-native/IconDots";
import IconDownload from "@tabler/icons-react-native/IconDownload";
import IconEdit from "@tabler/icons-react-native/IconEdit";
import IconEye from "@tabler/icons-react-native/IconEye";
import IconEyeOff from "@tabler/icons-react-native/IconEyeOff";
import IconFaceId from "@tabler/icons-react-native/IconFaceId";
import IconFile from "@tabler/icons-react-native/IconFile";
import IconFileMusic from "@tabler/icons-react-native/IconFileMusic";
import IconFileText from "@tabler/icons-react-native/IconFileText";
import IconFileTypePdf from "@tabler/icons-react-native/IconFileTypePdf";
import IconFlag from "@tabler/icons-react-native/IconFlag";
import IconGitBranch from "@tabler/icons-react-native/IconGitBranch";
import IconHandStop from "@tabler/icons-react-native/IconHandStop";
import IconInbox from "@tabler/icons-react-native/IconInbox";
import IconInboxFilled from "@tabler/icons-react-native/IconInboxFilled";
import IconInfoCircle from "@tabler/icons-react-native/IconInfoCircle";
import IconKey from "@tabler/icons-react-native/IconKey";
import IconLock from "@tabler/icons-react-native/IconLock";
import IconMail from "@tabler/icons-react-native/IconMail";
import IconMenu2 from "@tabler/icons-react-native/IconMenu2";
import IconMessage from "@tabler/icons-react-native/IconMessage";
import IconMessageCircle from "@tabler/icons-react-native/IconMessageCircle";
import IconMessageCircleFilled from "@tabler/icons-react-native/IconMessageCircleFilled";
import IconMicrophone from "@tabler/icons-react-native/IconMicrophone";
import IconMicrophoneOff from "@tabler/icons-react-native/IconMicrophoneOff";
import IconMoon from "@tabler/icons-react-native/IconMoon";
import IconMovie from "@tabler/icons-react-native/IconMovie";
import IconPalette from "@tabler/icons-react-native/IconPalette";
import IconPencil from "@tabler/icons-react-native/IconPencil";
import IconPhone from "@tabler/icons-react-native/IconPhone";
import IconPhoto from "@tabler/icons-react-native/IconPhoto";
import IconPlayerStopFilled from "@tabler/icons-react-native/IconPlayerStopFilled";
import IconPlug from "@tabler/icons-react-native/IconPlug";
import IconPlus from "@tabler/icons-react-native/IconPlus";
import IconRefresh from "@tabler/icons-react-native/IconRefresh";
import IconRosette from "@tabler/icons-react-native/IconRosette";
import IconSchool from "@tabler/icons-react-native/IconSchool";
import IconSearch from "@tabler/icons-react-native/IconSearch";
import IconSelector from "@tabler/icons-react-native/IconSelector";
import IconServer from "@tabler/icons-react-native/IconServer";
import IconSettings from "@tabler/icons-react-native/IconSettings";
import IconShieldCheck from "@tabler/icons-react-native/IconShieldCheck";
import IconSparkles from "@tabler/icons-react-native/IconSparkles";
import IconSquareCheck from "@tabler/icons-react-native/IconSquareCheck";
import IconSquareCheckFilled from "@tabler/icons-react-native/IconSquareCheckFilled";
import IconTerminal2 from "@tabler/icons-react-native/IconTerminal2";
import IconThumbDown from "@tabler/icons-react-native/IconThumbDown";
import IconThumbUp from "@tabler/icons-react-native/IconThumbUp";
import IconTrash from "@tabler/icons-react-native/IconTrash";
import IconVolume from "@tabler/icons-react-native/IconVolume";
import IconWifi from "@tabler/icons-react-native/IconWifi";
import IconWorld from "@tabler/icons-react-native/IconWorld";
import IconX from "@tabler/icons-react-native/IconX";
import type { Icon } from "@tabler/icons-react-native";
import { View } from "react-native";

/** Significados fijos (K-05): sello = fuente, escudo = verificado, llave = secretos, auricular = colgar. */
const MAPA = {
  chat: IconMessageCircle,
  chatF: IconMessageCircleFilled,
  tray: IconInbox,
  trayF: IconInboxFilled,
  check: IconSquareCheck,
  checkF: IconSquareCheckFilled,
  bulb: IconBulb,
  bulbF: IconBulbFilled,
  conn: IconCategory2,
  connF: IconCategory2Filled,
  menu: IconMenu2,
  phone: IconPhone,
  hangup: IconPhone,
  plus: IconPlus,
  mic: IconMicrophone,
  micoff: IconMicrophoneOff,
  down: IconChevronDown,
  shield: IconShieldCheck,
  clock: IconClock,
  key: IconKey,
  pencil: IconPencil,
  stop: IconPlayerStopFilled,
  more: IconDots,
  search: IconSearch,
  edit: IconEdit,
  plug: IconPlug,
  bell: IconBell,
  up: IconArrowUp,
  lock: IconLock,
  env: IconMail,
  ok: IconCheck,
  seal: IconRosette,
  up2: IconThumbUp,
  down2: IconThumbDown,
  hand: IconHandStop,
  chev: IconChevronRight,
  back: IconChevronLeft,
  spk: IconVolume,
  moon: IconMoon,
  eye: IconEye,
  eyeoff: IconEyeOff,
  globe: IconWorld,
  branch: IconGitBranch,
  cal: IconCalendar,
  srv: IconServer,
  book: IconBook,
  wifi: IconWifi,
  flash: IconBolt,
  cam: IconCamera,
  trash: IconTrash,
  download: IconDownload,
  alert: IconAlertTriangle,
  info: IconInfoCircle,
  retry: IconRefresh,
  updown: IconSelector,
  term: IconTerminal2,
  coin: IconCoin,
  paint: IconPalette,
  photo: IconPhoto,
  file: IconFile,
  pdf: IconFileTypePdf,
  audio: IconFileMusic,
  doc: IconFileText,
  video: IconMovie,
  pegar: IconClipboardText,
  copiar: IconCopy,
  seleccionar: IconCursorText,
  bandera: IconFlag,
  cloudoff: IconCloudOff,
  slash: IconBan,
  close: IconX,
  movil: IconDeviceMobile,
  faceid: IconFaceId,
  gear: IconSettings,
  filtros: IconAdjustmentsHorizontal,
  responder: IconArrowBackUp,
  mensaje: IconMessage,
  banco: IconBuildingBank,
  uni: IconSchool,
  github: IconBrandGithub,
  portatil: IconDeviceLaptop,
  chispa: IconSparkles,
} satisfies Record<string, Icon>;

export type NombreIcono = keyof typeof MAPA;

export function Icono({
  n,
  size = 20,
  color,
  trazo = 1.75,
}: {
  n: NombreIcono;
  size?: number;
  color: string;
  trazo?: number;
}) {
  const C = MAPA[n];
  if (n === "hangup") {
    // Colgar es el auricular tumbado (K-05): el mismo teléfono girado 135°.
    return (
      <View style={{ transform: [{ rotate: "135deg" }] }}>
        <C size={size} color={color} strokeWidth={trazo} />
      </View>
    );
  }
  return <C size={size} color={color} strokeWidth={trazo} />;
}
