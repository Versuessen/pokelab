import {
  Activity, BookOpen, ClipboardList, FlaskConical, FileText, Library, Map, Play, Settings, Swords, Wrench,
} from "lucide-react";

/** The app in three places: train, your teams, the team library. */
export const NAV = [
  { id: "home", label: "Train", icon: Play },
  { id: "teams", label: "My teams", icon: Swords },
  { id: "library", label: "Library", icon: Library },
];
/** "More": smaller tools and settings. */
export const NAV_LOWER = [
  { id: "review", label: "Replay review", icon: ClipboardList },
  { id: "help", label: "Reading the numbers", icon: BookOpen },
  { id: "settings", label: "Settings", icon: Settings },
];
/** Expert tools (Settings → Show expert tools): the lab's full controls. */
export const NAV_EXPERT = [
  { id: "xtrain", label: "Expert training", icon: FlaskConical },
  { id: "sessions", label: "All sessions", icon: FileText },
  { id: "plan", label: "Game plans", icon: Map },
  { id: "activity", label: "Activity", icon: Activity, meta: "running" },
  { id: "setup", label: "Components", icon: Wrench },
];
export const ALL_NAV = [...NAV, ...NAV_LOWER, ...NAV_EXPERT, { id: "training", label: "Training" }, { id: "team", label: "Team files" }];
export const titleOf = (id) => ALL_NAV.find((n) => n.id === id)?.label || "PokeLab";
