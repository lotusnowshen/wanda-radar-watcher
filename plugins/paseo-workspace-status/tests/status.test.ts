import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";

import { isWandaProvider, liveGroup, membership, priority } from "../client/live";
import { displayBadge, ownsBadge } from "../client/badge";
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
    const agent = { ...root, provider };
    assert.equal(isWandaProvider(provider), true);
    assert.equal(live([agent], 0), undefined);
    assert.equal(live([{ ...agent, status: "initializing" }], 0), "running");
    assert.equal(live([agent, { ...child, status: "running" }], 0), "background");
  }
  for (const provider of ["wandabot", "other/wanda", "wanda_extra"]) assert.equal(isWandaProvider(provider), false);
});

test("sync waits only for an observed, stale main session watermark", () => {
  assert.equal(live([root], undefined), undefined);
  assert.equal(live([root], 4000), "syncing");
  assert.equal(live([root], 3999), "syncing");
  assert.equal(live([{ ...root, updatedAt: new Date(0).toISOString() }, child], 0), "syncing");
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
    for (const key of ["wks_a", "wks_b", "wks_reused"]) assert.equal(result.states[key], "hand");
    assert.equal(result.states[workspaceId], "wait");
    assert.equal(result.states.wks_done, "done");
    assert.equal(result.states.wks_far, data === "invalid" ? undefined : "wait");
  }
  await writeFile(join(dir, "state/workspace-synced.json"), '{"wks_done":1000}');
  assert.deepEqual((await readStatus(dir)).synced, { wks_done: 1000 });
});

test("both polling orders and either missing plugin retain exactly one owner", () => {
  for (const first of [-1,0,123,124]) for (const second of [-1,0,123,124]) {
    assert.equal(+ownsBadge("radar",first,second) + +ownsBadge("status",second,first),1);
    assert.ok(ownsBadge("radar", first));
    assert.ok(ownsBadge("status", second));
  }
});

test("live labels override every conclusion, finished never flags", () => {
  assert.equal(live([{...root,requiresAttention:true,attentionReason:"finished"}],5000),undefined);
  for (const [phase,label,tone] of [
    ["error","运行报错","danger"],["permission","等待授权","danger"],
    ["running","运行中","success"],["background","运行中 · 后台子任务","success"],
    ["syncing","刚回复 · 同步摘要中","muted"],
  ] as const) assert.deepEqual(displayBadge(phase,undefined,"done"),{label,tone});
  for (const [kind,tone] of Object.entries({hand:"danger",block:"warning",wait:"info",done:"success",ready:"muted",none:"muted"}))
    assert.equal(displayBadge(undefined,undefined,kind).tone,tone);
});

test("one generation supplies both badge and per-agent times even without Markdown",async t=>{
  const dir=await mkdtemp(join(tmpdir(),"radar-"));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  await mkdir(join(dir,"state"));
  const row={workspaceId,serverId:"remote",hostLabel:"对端",agentId:"main",kind:"hand",name:"任务",
    syncedMs:9000,agentSynced:{main:5000,child:4000},pending:false,lastMessageMs:3000,
    label:"待拍板 · 计划是否执行",tone:"danger"};
  await writeFile(join(dir,"state/radar-snapshot.json"),JSON.stringify({generation:"sample",publishedAtMs:9000,workspaces:{[workspaceId]:row},items:[]}));
  const data=watch.event.parse(await readStatus(dir));
  assert.equal(data.synced[workspaceId],9000);
  assert.equal(displayBadge(undefined,data.workspaces?.[workspaceId]).label,row.label);
  assert.equal(liveGroup([],9000,row.agentSynced)(child),"syncing");
});

test("an unseen workspace syncs only after the first frame, including new children", () => {
  assert.equal(liveGroup([], undefined, undefined, false)(root), "quiet");
  assert.equal(liveGroup([], undefined, undefined, true)(root), "syncing");
  assert.equal(liveGroup([], undefined, undefined, true)({ ...root, provider: "wanda" }), "quiet");
  assert.equal(liveGroup([], Number.MAX_SAFE_INTEGER, { main: Number.MAX_SAFE_INTEGER }, true)(child), "syncing");
  assert.equal(liveGroup([], undefined, undefined, true)({ ...root, status: "running" }), "running");
});
