import { defineSubscription } from "@getpaseo/plugin";
import { z } from "zod";
import { business, envelope, timestamps } from "./unified";

export const schema = z.record(z.string(), z.union([business, z.enum(["run","original"])]));
export type States = z.infer<typeof schema>;
const snapshot = envelope.partial().extend({
  states: schema, synced: timestamps, managed: z.record(z.string(), z.boolean()),
});
export type Snapshot = z.infer<typeof snapshot>;
export const watch = defineSubscription({
  name: "workspace.status", input: z.object({}), event: snapshot,
});
