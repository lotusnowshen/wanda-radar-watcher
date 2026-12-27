import type { Live } from "./live";
import type { States } from "../shared/status";

const labels = {
  error: ["会话异常", "warning"], permission: ["等待授权", "danger"],
  running: ["进行中", "success"], background: ["进行中 · 后台子任务", "success"],
  syncing: ["刚回复 · 同步摘要中", "muted"], done: ["已完成", "success"],
  wait: ["等待外部结果", "info"], none: ["暂无明确任务", "muted"],
  hand: ["待处理", "danger"], block: ["会话异常", "warning"], run: ["进行中", "success"],
  offline: ["状态待同步", "muted"],
} as const;

export function companionBadge(status: States[string] | undefined, live: Live | undefined, managed: boolean) {
  if (status === "original" || (managed && live && live !== "syncing")) return null;
  return labels[live ?? status ?? "offline"];
}
