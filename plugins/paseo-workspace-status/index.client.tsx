import type { PluginClientContext, PluginWorkspaceRowBadgeItemProps } from "@getpaseo/plugin/client";
import { WorkspaceRowBadge } from "@getpaseo/plugin/client/ui";
import { useSyncExternalStore } from "react";
import { watch, type Snapshot } from "./shared/status";
import { useLive, usePeerStamp } from "./client/live";

import { displayBadge, ownsBadge } from "./client/badge";

export default function contribute(client: PluginClientContext) {
  let data: Snapshot | undefined, closed = false, retry: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<() => void>();
  function update(next?: Snapshot) {
    data = next;
    listeners.forEach(fn => fn());
  }
  function listen(fn: () => void) { listeners.add(fn); return () => { listeners.delete(fn); }; }
  function offline() {
    if (closed || retry) return;
    update();
    retry = setTimeout(() => { retry = undefined; stream = connect(); }, 3000);
  }
  function connect() {
    const handle = client.subscribe(watch, {}, update, { onClosed: offline });
    void handle.ready.catch(offline);
    return handle;
  }
  let stream = connect();
  const remove = client.addWorkspaceRowBadgeItem({
    id: "status", title: "工作区状态补充", icon: "Activity",
    Component: ({ workspaceId, host }: PluginWorkspaceRowBadgeItemProps) => {
      const snapshot = useSyncExternalStore(listen, () => data);
      const row = snapshot?.workspaces?.[workspaceId];
      const stamp = snapshot ? snapshot.publishedAtMs ?? 0 : -1;
      const live = useLive(host.id, workspaceId, row?.syncedMs ?? snapshot?.synced[workspaceId], row?.agentSynced, !!snapshot);
      const peer = usePeerStamp("status", host.id, workspaceId, stamp);
      if (!ownsBadge("status", stamp, peer)) return null;
      return <WorkspaceRowBadge {...displayBadge(live, row, snapshot?.states[workspaceId])} />;
    },
  });
  return () => { closed = true; clearTimeout(retry); stream(); remove(); };
}
