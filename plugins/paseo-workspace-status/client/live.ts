// Both plugins are bundled independently. Keep this projection identical in both.
import type { PluginAgentSnapshot } from "@getpaseo/plugin";
import { useAgents } from "@getpaseo/plugin/client";
import { useLayoutEffect, useSyncExternalStore } from "react";

type Agent = Pick<PluginAgentSnapshot, "id" | "provider" | "workspaceId" | "parentAgentId" |
  "labels" | "background" | "status" | "requiresAttention" | "attentionReason" | "updatedAt"> & {
  backgroundWork?: { count: number; runningCount?: number; heartbeatCount?: number };
  archivedAt?: string | null;
};
const parent = (a: Agent) => a.labels["paseo.parent-agent-id"] || a.parentAgentId;
export const isWandaProvider = (provider: string) => provider === "wanda" || /^wanda[-/]/i.test(provider);
const wanda = (a: Agent) => isWandaProvider(a.provider);
export const priority = ["error", "permission", "running", "background", "syncing"] as const;
export type Live = typeof priority[number];

export function membership(workspaceId: string) {
  return {
    where: (a: Agent) => a.workspaceId === workspaceId && !a.background && !a.archivedAt,
    groupBy: (a: Agent) => !parent(a) || wanda(a) ? "root" : "linked",
  };
}

type Group = { key: string; items: readonly { id: string }[] };
export function liveGroup(members: readonly Group[], syncedMs?: number, stamps?: Record<string, number>,
  snapshotLoaded = syncedMs !== undefined || stamps !== undefined) {
  // A child launched into its own workspace can be that workspace's only root.
  return (a: Agent): Live | "quiet" => {
    if (a.status === "error" || (a.requiresAttention && a.attentionReason === "error")) return "error";
    if (a.requiresAttention && a.attentionReason === "permission") return "permission";
    const id = parent(a);
    const child = !!id && !wanda(a) && members.some(g => g.items.some(item => item.id === id));
    if (a.status === "running" || a.status === "initializing") return child ? "background" : "running";
    // Paseo 0.22.4 projects runningCount into count. Also accept raw daemon snapshots.
    const work = a.backgroundWork;
    if (work && (work.runningCount ?? (work.count - (work.heartbeatCount ?? 0))) > 0) return "background";
    // A child finishing after its parent invalidates the same conclusion.
    const mark = stamps ? stamps[a.id] ?? 0 : syncedMs ?? 0;
    if (!wanda(a) && snapshotLoaded && Date.parse(a.updatedAt) > mark) return "syncing";
    return "quiet";
  };
}

export function useLive(hostId: string, workspaceId: string, syncedMs?: number, stamps?: Record<string, number>,
  snapshotLoaded = syncedMs !== undefined || stamps !== undefined) {
  const hosts = [hostId];
  const query = membership(workspaceId);
  const members = useAgents({ hosts, ...query });
  // useAgents returns refs. Group on the snapshot so changes to status or time trigger a render.
  const groups = useAgents({ hosts, where: query.where, groupBy: liveGroup(members, syncedMs, stamps, snapshotLoaded) });
  return priority.find(key => groups.some(g => g.key === key));
}

// The two subscriptions can arrive in either order. Exchange only the eligible
// row's timestamp (-1 = not eligible) before paint. An absent plugin is optional.
type Peer = "status" | "radar";
type Registry = { stamps: Map<string, number>; listeners: Set<() => void> };
const slot = Symbol.for("paseo.wanda.row.v2");
const registry = (globalThis as typeof globalThis & { [slot]?: Registry })[slot] ??=
  { stamps: new Map<string, number>(), listeners: new Set<() => void>() };
function subscribe(fn: () => void) {
  registry.listeners.add(fn);
  return () => { registry.listeners.delete(fn); };
}
export function usePeerStamp(self: Peer, hostId: string, workspaceId: string, stamp: number) {
  const key = "/" + hostId + "/" + workspaceId;
  const peer = (self === "status" ? "radar" : "status") + key;
  useLayoutEffect(() => {
    registry.stamps.set(self + key, stamp);
    registry.listeners.forEach(fn => fn());
    return () => {
      registry.stamps.delete(self + key);
      registry.listeners.forEach(fn => fn());
    };
  }, [self, key, stamp]);
  return useSyncExternalStore(subscribe, () => registry.stamps.get(peer));
}
