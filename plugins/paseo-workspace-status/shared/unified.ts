import { z } from "zod";

export const timestamps = z.record(z.string(), z.number().int().nonnegative());
export const business = z.enum(["hand", "block", "wait", "done", "ready", "none"]);
export const workspace = z.object({
  workspaceId: z.string(), serverId: z.string().min(1), hostLabel: z.string(),
  agentId: z.string(), name: z.string(), kind: business, label: z.string().min(1),
  tone: z.enum(["danger", "warning", "info", "success", "muted"]),
  syncedMs: z.number().int().nonnegative(), agentSynced: timestamps, pending: z.boolean(),
  lastMessageMs: z.number().int().nonnegative(),
});
export const envelope = z.object({
  generation: z.string().min(1), publishedAtMs: z.number().int().positive(),
  workspaces: z.record(z.string(), workspace), staleHosts: z.array(z.string()).optional(),
});
export type Conclusion = z.infer<typeof workspace>;
export function times(workspaces: Record<string, Conclusion>) {
  return Object.fromEntries(Object.entries(workspaces).map(([id, row]) => [id, row.syncedMs]));
}
