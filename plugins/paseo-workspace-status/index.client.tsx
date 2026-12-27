import type { PluginClientContext, PluginWorkspaceRowBadgeItemProps } from "@getpaseo/plugin/client";
import { WorkspaceRowBadge } from "@getpaseo/plugin/client/ui";
import { useSyncExternalStore } from "react";
import { watch, type Snapshot } from "./shared/status";
import { useLive } from "./client/live";
import { companionBadge } from "./client/badge";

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
      const live = useLive(host.id, workspaceId, snapshot?.synced[workspaceId]);
      const badge = companionBadge(snapshot?.states[workspaceId], live, !!snapshot?.managed[workspaceId]);
      if (!badge) return null;
      const [label, tone] = badge;
      return <WorkspaceRowBadge label={label} tone={tone} />;
    },
  });
  return () => { closed = true; clearTimeout(retry); stream(); remove(); };
}
