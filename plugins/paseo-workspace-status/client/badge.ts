import type { Live } from "./live";
import type { Conclusion } from "../shared/unified";

const labels = {
  error: ["运行报错", "danger"], permission: ["等待授权", "danger"],
  running: ["运行中", "success"], background: ["运行中 · 后台子任务", "success"],
  syncing: ["刚回复 · 同步摘要中", "muted"], done: ["已完成", "success"],
  ready: ["定时就绪 · 待下次触发", "muted"], wait: ["等回执", "info"],
  hand: ["待拍板", "danger"], block: ["有异常", "warning"], none: ["暂无待办", "muted"],
} as const;

export function displayBadge(live?: Live, row?: Conclusion, fallback?: string) {
  if (!live && row) return { label: row.label, tone: row.tone };
  const key = live ?? (fallback && Object.hasOwn(labels, fallback) ? fallback as keyof typeof labels : "none");
  const [label, tone] = labels[key];
  return { label, tone };
}

// A missing peer never suppresses the only renderer. On equal generations radar wins.
export function ownsBadge(self: "status" | "radar", stamp: number, peer?: number) {
  return peer === undefined || stamp > peer || (stamp === peer && self === "radar");
}
