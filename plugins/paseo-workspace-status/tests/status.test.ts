import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { pathToFileURL } from "node:url";
import { isWandaProvider, liveGroup, membership, priority } from "../client/live";
import { companionBadge } from "../client/badge";
import { ownership, readStatus } from "../index.server";
import { watch } from "../shared/status";

type Agent = Parameters<ReturnType<typeof liveGroup>>[0];
const workspaceId = "wks_sample";
const root: Agent = {
  id: "main", workspaceId, status: "idle", provider: "test", parentAgentId: null,
  labels: {}, background: false, requiresAttention: false, attentionReason: null,
  updatedAt: new Date(5000).toISOString(),
};
const child = { ...root, id: "child", parentAgentId: root.id };
function live(agents: Agent[], synced: number | undefined) {
  const query = membership(workspaceId);
  const visible = agents.filter(query.where);
  const members = visible.map(a => ({ key: query.groupBy(a), items: [a] }));
  const states = visible.map(liveGroup(members, synced));
  return priority.find(key => states.includes(key));
}

test("Wanda roots never wait for a summary and linked work stays in the background", () => {
  for (const provider of ["wanda", "wanda/demo", "WANDA/demo", "wanda-claude/demo", "Wanda-Codex/demo"]) {
    const agent = { ...child, provider };
    assert.equal(isWandaProvider(provider), true);
    assert.equal(live([agent], 0), undefined);
    assert.equal(live([{ ...agent, status: "initializing" }], 0), "running");
    assert.equal(live([agent, { ...child, status: "running" }], 0), "background");
  }
  for (const provider of ["wandabot", "other/wanda", "wanda_extra"]) assert.equal(isWandaProvider(provider), false);
});

test("sync waits only for an observed, stale main session watermark", () => {
  assert.equal(live([root], undefined), undefined);
  assert.equal(live([root], 4000), undefined);
  assert.equal(live([root], 3999), "syncing");
  assert.equal(live([{ ...root, updatedAt: new Date(0).toISOString() }, child], 0), undefined);
  assert.equal(live([{ ...root, backgroundWork: { count: 1, heartbeatCount: 1 } }], 5000), undefined);
  assert.equal(live([{ ...root, backgroundWork: { count: 2, heartbeatCount: 1 } }], 0), "background");
  assert.equal(live([root, { ...child, requiresAttention: true, attentionReason: "permission" }], 0), "permission");
  assert.equal(live([root, { ...child, status: "error" }], 0), "error");
});

const now = [
  "## Running / Waiting — Main", "- **示例**：归档、清理 wks_old（wks_sample · abcdef01）",
  "## Handed Off", "- 示例 agent: 01234567", "- 甲 wks_a、乙 wks_b",
  "## Just Completed", "- 示例（wks_reused · 01234567）", "- 示例（wks_done）",
  "## Notes", "- wks_ignored",
].join("\r\n");
const far = "# Assistant Radar — Later\n- 示例（wks_far）";

test("ownership follows sections, paired pointers, split lists and reused pointers", async t => {
  const dir = await mkdtemp(join(tmpdir(), "radar-test-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  await mkdir(join(dir, "workspace/memory"), { recursive: true });
  await mkdir(join(dir, "state"));
  await writeFile(join(dir, "workspace/memory/now.md"), now);
  await writeFile(join(dir, "workspace/memory/assistant-radar.md"), far);
  const badges = join(dir, "state/workspace-badges.json");
  for (const data of ["invalid", '{"wks_done":"done","wks_sample":"wait","wks_far":"wait"}']) {
    await writeFile(badges, data);
    const result = watch.event.parse(await readStatus(dir));
    assert.deepEqual(Object.keys(result.managed).sort(),
      ["wks_a", "wks_b", "wks_done", "wks_far", "wks_reused", "wks_sample"]);
    for (const key of ["wks_a", "wks_b", "wks_reused", workspaceId]) assert.equal(result.states[key], "original");
    assert.equal(result.states.wks_done, data === "invalid" ? undefined : "done");
    assert.equal(result.states.wks_far, data === "invalid" ? undefined : "wait");
  }
  await writeFile(join(dir, "state/workspace-synced.json"), '{"wks_done":1000}');
  assert.deepEqual((await readStatus(dir)).synced, { wks_done: 1000 });
});

test("sync and fallback labels fill only vacant rows", () => {
  for (const [status, label] of [
    ["done", "已完成"], ["wait", "等待外部结果"], ["none", "暂无明确任务"], [undefined, "状态待同步"],
  ] as const) {
    assert.equal(companionBadge(status, undefined, false)?.[0], label);
    assert.equal(companionBadge(status, "syncing", false)?.[0], "刚回复 · 同步摘要中");
  }
});

const sections = ["running", "handed", "done", "radar", undefined] as const;
const phases = [...priority, undefined] as const;
test("one badge per section and phase without cross-plugin globals", () => {
  for (const section of sections) for (const phase of phases) {
    const active = section === "running" || section === "handed";
    const owns = active || (!!section && !!phase && phase !== "syncing");
    const state = active ? "original" : "done";
    const extra = companionBadge(state, phase, !!section);
    assert.equal(Number(owns) + Number(!!extra), 1, String([section, phase]));
  }
});

const source = process.env.RADAR_SOURCE;
if (source) test("real radar model and ownership match across all sections and phases", async () => {
  const load = (file: string) => import(pathToFileURL(join(source, file)).href);
  const { workspaceBadge } = await load("client/model.ts");
  const { items } = await load("server/wanda.ts");
  for (const [text, topic] of [[now, "now"], [far, "assistant-radar"]]) {
    assert.deepEqual(ownership(text, topic !== "now").map(r => r.id),
      items(text, topic, 0).map((r: { workspaceId?: string }) => r.workspaceId));
  }
  for (const section of sections) for (const phase of phases) {
    const rows = section ? [{ section, workspaceId, summary: "示例" }] : [];
    const main = rows.length && workspaceBadge(rows, phase === "syncing" ? undefined : phase);
    const active = section === "running" || section === "handed";
    const extra = companionBadge(active ? "original" : "done", phase, !!section);
    assert.equal(Number(!!main) + Number(!!extra), 1);
  }
});
