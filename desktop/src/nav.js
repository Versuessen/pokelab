import {
  Activity, BookOpen, ClipboardList, FlaskConical, LayoutGrid, Map, Play, Settings, Swords, Wrench,
} from "lucide-react";

/**
 * Destinations in the order the work happens: set up the team, train or
 * generate, read the results, prepare a game plan, review a game. Activity,
 * Setup, Settings and Help sit below the divider.
 */
export const NAV = [
  { id: "home", label: "Home", icon: LayoutGrid },
  { id: "team", label: "Team", icon: Swords },
  { id: "train", label: "Train", icon: Play },
  { id: "sessions", label: "Results", icon: FlaskConical },
  { id: "plan", label: "Game plan", icon: Map },
  { id: "review", label: "Replay review", icon: ClipboardList },
];
export const NAV_LOWER = [
  { id: "activity", label: "Activity", icon: Activity, meta: "running" },
  { id: "setup", label: "Setup", icon: Wrench },
  { id: "settings", label: "Settings", icon: Settings },
  { id: "help", label: "Reading the numbers", icon: BookOpen },
];
export const ALL_NAV = [...NAV, ...NAV_LOWER];
export const titleOf = (id) => ALL_NAV.find((n) => n.id === id)?.label || "PokeLab";
