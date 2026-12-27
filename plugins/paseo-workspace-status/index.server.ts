import type { PluginServerContext } from "@getpaseo/plugin/server";
import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";
import { watch, schema, timestamps, type Snapshot } from "./shared/status";

// Mirror the radar's section and pointer rules, including a reused completed row.
export function ownership(text: string, far = false) {
  const rows: { active: boolean; id?: string; agent?: string }[] = [];
  let active: boolean | undefined = far ? false : undefined;
  for (const line of text.split(/\r?\n/)) {
    if (!far && line.startsWith("## ")) {
      active = /^## (Running|In Progress|进行中|Handed Off\b|Waiting on\b|待我|待处理)/i.test(line)
        ? true : /^## (Just Completed|Completed|Done|最近完成)/i.test(line) ? false : undefined;
    }
    const bullet = line.match(/^[-*+] +(.+)/)?.[1];
    if (active === undefined || !bullet) continue;
    const parts = bullet.split(/、(?=[^、]*wks_)/);
    const split = parts.length > 1 && parts.every(part => /wks_[a-z0-9]+/.test(part));
    for (const part of split ? parts : [bullet]) {
      const raw = split ? part.replace(/^\*\*.*?\*\*：/, "") : part;
      const clean = raw.replace(/[`*]/g, "").replace(/https?:\/\/[^\s）;；，。]+/g, "");
      const pair = Array.from(clean.matchAll(/(wks_[a-z0-9]+)\s*·\s*([a-f0-9]{8})\b/g)).at(-1);
      const id = pair?.[1] ?? clean.match(/wks_[a-z0-9]+/)?.[0];
      const refs = clean.replace(/Heartbeat +[a-f0-9]{8}\b/gi, "").replace(/\b20\d{6}\b/g, "");
      const agent = pair && !/^20\d{6}$/.test(pair[2]) ? pair[2]
        : refs.match(/(?:唤醒|总控|agent(?:Id)?|wks_[a-z0-9]+)[ :：=（(·]*(\b[a-f0-9]{8}\b)/i)?.[1]
          ?? refs.match(/\b[a-f0-9]{8}\b/i)?.[0];
      rows.push({ active, id, agent: agent?.toLowerCase() });
    }
  }
  for (const row of rows) {
    if (!row.id && row.agent) row.id = rows.find(other => other.id && other.agent === row.agent)?.id;
  }
  return rows;
}

export async function readStatus(dir: string): Promise<Snapshot> {
  const read = (file: string) => readFile(join(dir, file), "utf8");
  const snapshot: Snapshot = { states: {}, synced: {}, managed: {} };
  // The timestamp is published last. Reading it first keeps partial rounds pending.
  try { snapshot.synced = timestamps.parse(JSON.parse(await read("state/workspace-synced.json"))); }
  catch { /* Missing or invalid watermarks cannot establish freshness. */ }
  const [now, radar, badges] = await Promise.all([
    read("workspace/memory/now.md"), read("workspace/memory/assistant-radar.md"),
    read("state/workspace-badges.json").catch(() => ""),
  ]);
  try { snapshot.states = schema.parse(JSON.parse(badges)); }
  catch { /* Still respect the radar when state files are unavailable. */ }
  for (const row of [...ownership(now), ...ownership(radar, true)]) {
    if (!row.id) continue;
    snapshot.managed[row.id] = true;
    if (row.active) snapshot.states[row.id] = "original";
  }
  return snapshot;
}

export default function contribute(server: PluginServerContext) {
  const dir = join(homedir(), ".wanda");
  server.handle(watch, (_, { push }) => {
    let last = "", busy = false, closed = false;
    async function poll() {
      if (busy || closed) return;
      busy = true;
      try {
        const data = await readStatus(dir);
        const key = JSON.stringify(data);
        if (!closed && key !== last) { await push(data); last = key; }
      } catch {
        if (!closed && last !== "offline") {
          await push({ states: {}, synced: {}, managed: {} }).catch(() => {});
          last = "offline";
        }
      } finally { busy = false; }
    }
    void poll();
    const timer = setInterval(poll, 3000);
    return () => { closed = true; clearInterval(timer); };
  });
  return () => {};
}
