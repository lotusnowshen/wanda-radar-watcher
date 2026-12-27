import { defineSubscription } from "@getpaseo/plugin";
import { z } from "zod";

export const schema = z.record(z.string(), z.enum(["done", "none", "hand", "block", "wait", "run", "original"]));
export type States = z.infer<typeof schema>;
export const timestamps = z.record(z.string(), z.number().int().nonnegative());
const snapshot = z.object({ states: schema, synced: timestamps, managed: z.record(z.string(), z.boolean()) });
export type Snapshot = z.infer<typeof snapshot>;
export const watch = defineSubscription({
  name: "workspace.status", input: z.object({}), event: snapshot,
});
