import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

script = Path(__file__).resolve().parents[1] / "wanda-radar-watch.py"
spec = importlib.util.spec_from_file_location("watch", script)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
aid = str(UUID(int=1))
scheduled_id = str(UUID(int=2 << 96))
wid = "wks_demo"
when = "2026-12-26T08:36:51.461Z"
proof = "你直接在侧边栏点归档就行"
offer = ["A", "归档主工作区待用户确认", "用户在侧边栏点归档，或回复指令由后台归档", proof, "", -1]
raw = "部署已完成并通过验收，" + proof + "，回我一句“帮我归档”即可。拍板 55 条未归档会话清理范围。"
agent = {
    "id": aid,
    "workspaceId": wid,
    "updatedAt": when,
    "status": "idle",
    "archivedAt": None,
    "background": False,
}
space = {"workspaceId": wid, "background": False, "archivedAt": None}
suffix = "（" + wid + " · " + aid[:8] + "）"
manual = "- **示例报告**：回读通过 · 12-26 远端" + suffix + "\n"
base = "# Now\n## Running / Waiting\n## Handed Off\n## Just Completed\n" + manual
far = "# Assistant Radar\n"



class TestCompatibility(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        settings = patch.multiple(w, create=True, root=Path(temp.name), db={}, rows=[],
                                  hosts={False: ([], [dict(space, workspaceId="wks_keep")])},
                                  host_flags=[False], apply=False, preview=False)
        settings.start()
        self.addCleanup(settings.stop)

    def update(self, topic, text):
        with patch.object(w, "topic", return_value={"text": text, "version": "example"}):
            return w.update(topic)

    def test_headings_keep_subtitles_and_line_endings(self):
        for nl in ["\n", "\r\n"]:
            for topic, headers in [
                ("now", [("hand", "## Handed Off - Review"), ("run", "## Running / Waiting–Active"),
                         ("done", "## Just Completed\tRecent")]),
                ("assistant-radar", [("far", "# Assistant Radar — Active Open Threads")]),
            ]:
                text = "Introduction" + nl
                expected = text
                w.rows = []
                for i, (kind, header) in enumerate(headers):
                    workspace = "wks_sample" + str(i)
                    line = "- **示例**：复核（" + workspace + " · abcdef01）"
                    w.rows.append((kind, i, line, "abcdef01", workspace))
                    text += header + nl + "note" + nl
                    expected += header + nl + line + nl + "note" + nl
                out = self.update(topic, text)
                self.assertEqual(out, expected)
                if topic == "now":
                    self.assertEqual(w.section_badges(out, ""), {
                        "wks_sample0": "hand", "wks_sample1": "wait", "wks_sample2": "done",
                    })

    def test_heading_must_be_unique_and_complete(self):
        for text in ["## Assistant Radar\n", "paragraph # Assistant Radar\n", "# Assistant Radars\n",
                     "# Assistant Radar\n# Assistant Radar — Second\n"]:
            with self.assertRaises(ValueError):
                self.update("assistant-radar", text)
        for heading in ["## Handed Off", "## Running / Waiting", "## Just Completed"]:
            with self.assertRaises(ValueError):
                self.update("now", base + heading + " - more\n")

    def test_wanda_variants_are_excluded_but_count_as_roots(self):
        for provider in ["wanda", "wanda/demo", "Wanda/demo", "wanda-claude/demo", "WANDA-CODEX/demo"]:
            self.assertTrue(w.is_wanda_provider(provider))
            root = dict(agent, provider=provider, labels={"paseo.parent-agent-id": "elsewhere"})
            linked = dict(agent, id="b" + aid[1:], provider="other", labels={}, parentAgentId="outside")
            with patch.object(w, "read", side_effect=[[root, linked], [dict(space, name="example")], [], []]):
                self.assertEqual(w.collect()[1], {})
        for provider in ["wandabot", "other/wanda", "wanda_extra"]:
            self.assertFalse(w.is_wanda_provider(provider))

    def test_pruning_only_owns_scanned_patrol_tails(self):
        local = "- **示例**：处理 · 01-01 " + w.labels[False] + suffix + "\n"
        other = local.replace(w.labels[False], w.labels[True])
        handwritten = "- 手写" + suffix + "\n- 手写（" + wid + "）\n"
        heading = "## Handed Off — Active\n"
        text = heading + local + other + handwritten
        keep = heading + other + handwritten
        self.assertEqual(w.prune_archived_base(text, "now"), keep)
        self.assertEqual(w.prune_archived_base(text, "assistant-radar"), keep)
        w.hosts[True] = w.hosts[False]
        self.assertEqual(w.prune_archived_base(text, "now"), keep)
        w.host_flags.append(True)
        self.assertEqual(w.prune_archived_base(text, "now"), heading + handwritten)
        w.hosts = {False: ([], []), True: ([], [space])}
        self.assertEqual(w.prune_archived_base(text, "now"), text)
        w.hosts = {False: ([], [space])}
        self.assertEqual(w.prune_archived_base(text, "now"), text)

    def test_stale_ownership_cache_cannot_remove_manual_or_unscanned_rows(self):
        lines = ["- 手写" + suffix, "- 示例 · 01-01 " + w.labels[True] + suffix]
        (w.root / "radar-owned.json").write_text(json.dumps(lines))
        w.db["replace_exact"] = lines
        text = "## Handed Off\n## Running / Waiting\n" + "\n".join(lines) + "\n## Just Completed\n"
        self.assertEqual(self.update("now", text), text)


class TestRadar(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        env = patch.dict(os.environ, {"WANDA_RADAR_CONFIG": "", "HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        w.home = self.home
        w.root = self.home / ".wanda/state"
        w.configure({})
        w.SCHEDULE_AGENTS = {scheduled_id}
        w.apply = w.preview = False
        w.stats.clear()
        w.hosts = {True: ([agent], [space])}
        w.badges = {aid: ["block", "hand"]}

    def classify(self, cards, old=(), closed=()):
        w.state = {aid: dict(w.fresh(agent, True), cards=list(old))}
        log = {"agentId": aid, "items": [{"type": "assistant_message", "text": raw}]}
        with (
            patch.object(w, "read", return_value=log),
            patch.object(w, "ask", return_value=json.dumps({"cards": cards, "closed": closed})),
        ):
            w.refresh(aid, agent, True, "**示例**")
        return w.state[aid]["cards"]

    def test_excerpt_keeps_decision_cues_in_long_middle(self):
        for cue in ("需要我现在", "要不要我", "是否需要我", "拍板", "扩容", "提 PR", "提PR"):
            with self.subTest(cue=cue):
                middle = f"这里有{cue}的具体说明"
                self.assertIn(middle, w.excerpt("前" * 950 + "\n" + "长" * 200 + middle + "\n" + "后" * 950))

    def test_courtesy_and_current_workspace_archive_leave_only_delivery(self):
        delivery = "检查已完成并通过验收"
        ending = "有其他问题随时说，需要的话可顺手归档当前会话。"
        cards = [
            ["D", "检查完成", "验收通过", delivery, "", -1],
            ["A", "归档当前会话", "是否归档当前会话", "可顺手归档当前会话", "", -1],
        ]
        with patch.object(w, "ask", return_value=json.dumps({"cards": cards, "closed": []})) as ask:
            output, _, dropped = w.reconcile(delivery + "。" + ending, [], [])
        self.assertIn("无具体待定方案的空泛客套寒暄", ask.call_args.args[0])
        self.assertTrue(dropped)
        self.assertEqual([item[0] for item in output], ["done"])

    def test_invalidated_delivery_reclassifies_concrete_question_as_hand(self):
        delivery = "清理已完成并通过验收"
        question = "需要我现在切 worktree 改代码提 PR 吗？"
        text = delivery + "。已定位重复写入原因。\n" + question
        log = {"agentId": aid, "items": [{"type": "assistant_message", "text": text}]}
        answer = {"cards": [
            ["D", "清理完成", "验收通过", delivery, "", -1],
            ["A", "确认修改代码", "是否切 worktree 改代码提 PR", question, "", -1],
        ], "closed": []}
        cached = dict(w.fresh(agent, False), fp=w.digest("assistant_message" + text), version="",
                      cards=[w.card("done", "清理完成", "验收通过", when)])
        with patch.object(w, "state", {aid: cached}, create=True), \
                patch.object(w, "active", {aid: (agent, False, "检查")}, create=True), \
                patch.object(w, "read", return_value=log), \
                patch.object(w, "ask", return_value=json.dumps(answer)) as ask:
            w.refresh(aid, agent, False, "检查")
            w.refresh(aid, agent, False, "检查")
            ask.assert_called_once()
            prompt = ask.call_args.args[0]
            self.assertIn("必须同时生成分类 A", prompt)
            self.assertIn(question, prompt)
            self.assertNotIn("忽略假设和可选提议。", prompt)
            self.assertEqual([c["kind"] for c in cached["cards"]], ["done", "hand"])
            rows, _ = w.render()
            self.assertEqual([row[0] for row in rows], ["hand"])
            self.assertIn("提 PR", rows[0][2])
            self.assertEqual(w.section_badges("## Handed Off\n" + rows[0][2], ""), {wid: "hand"})

    def test_local_schedule_receipt(self):
        message = {"type": "assistant_message", "text": "本轮无异常。\n雷达结果=完成"}
        with patch.object(w, "SCHEDULE_AGENTS", {scheduled_id}):
            self.assertEqual(w.schedule_result(scheduled_id, False, message), ("done", "本轮核验完成", ""))
            self.assertIsNone(w.schedule_result(aid, False, message))

    def test_offers_only(self):
        for label, msg in [
            ("A", "回我“帮我归档”"),
            ("W", "你可在侧边栏点归档"),
            ("F", "随时可以归档"),
            ("A", "关闭当前会话"),
            ("W", "回复「帮我归档」"),
        ]:
            with self.subTest(label=label, msg=msg):
                self.assertEqual(
                    self.classify([[label, "收尾确认", msg, proof, "", -1]]),
                    [w.card("done", "示例", "本轮事项已完成，可随时归档", when)],
                )
        self.assertEqual(self.classify([offer])[0]["kind"], "done")

    def test_bulk(self):
        title = "拍板 55 条未归档会话清理范围"
        self.assertEqual(self.classify([["A", title, "待确认清理范围", title, "", -1]])[0]["kind"], "hand")
        for unit in ["条", "个", "张"]:
            self.assertFalse(w.is_self_archive_offer("far", "归档工作区", "批量清理55 " + unit))

    def test_open_replacement_and_closure(self):
        old = w.card("hand", "旧事项", "请审批", when)
        self.assertEqual(self.classify([offer[:-1] + [0]], [old]), [old])
        self.assertEqual(self.classify([offer], [old], [[0, "部署已完成并通过验收"]])[0]["kind"], "done")
        other = ["W", "平台审批", "等待外部审批", proof, "", -1]
        self.assertEqual([c["kind"] for c in self.classify([offer, other])], ["wait"])
        self.assertFalse(w.is_self_archive_offer("block", "关闭本工作区", "操作失败"))

    def test_done_once(self):
        done = ["D", "部署完成", "验收通过", "部署已完成并通过验收", "", -1]
        expected = [w.card("done", "部署完成", "验收通过", when)]
        self.assertEqual(self.classify([offer, done]), expected)
        self.assertEqual(self.classify([offer], expected), expected)

    def test_final_preview_overrides_stale_cards(self):
        docs = {"now": base, "assistant-radar": far}

        def topic(t, remote=False):
            return {"text": docs[t], "version": "same"}

        old = "- **旧卡**：待处理 · 旧状态" + suffix
        w.rows = [("hand", w.now, old, aid[:8], wid)]
        w.db = {}
        with patch.object(w, "topic", side_effect=topic):
            actual = w.update("now")
            distant = w.update("assistant-radar")
        self.assertEqual(actual, base)
        self.assertEqual(distant, far)
        self.assertEqual(w.host_badges(True, w.section_badges(actual, distant)), {wid: "done"})

    def test_priority(self):
        run = "## Running / Waiting\n- **等待**：审核" + suffix + "\n"
        hand = "## Handed Off\n- **待处理 · 标题**：需决定" + suffix + "\n"
        block = "## Handed Off\n- **阻塞**：待处理 · 暂停" + suffix + "\n"
        for extra, distant, expected in [
            ("", far + manual, "wait"),
            (run, far, "wait"),
            (hand + run, far + manual, "hand"),
            (hand + block, far, "block"),
            (block + hand + run, far + manual, "block"),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(w.section_badges(base + extra, distant), {wid: expected})
        self.assertEqual(
            w.section_badges(base.replace("回读通过", "旧工作区wks_0001已归档"), far), {wid: "done"}
        )

    def test_live_error_and_absent_fallback(self):
        self.assertEqual(w.host_badges(True, {}), {wid: "none"})
        w.badges = {aid: ["done"]}
        self.assertEqual(w.host_badges(True, {}), {wid: "done"})
        w.hosts[True][0].insert(0, dict(agent, id="child", status="error"))
        self.assertEqual(w.host_badges(True, {wid: "done"}), {wid: "block"})
        w.hosts[True][0][0]["archivedAt"] = when
        self.assertEqual(w.host_badges(True, {wid: "done"}), {wid: "done"})

    def test_busy_ignores_waiting_on(self):
        for status in ["idle", "closed", "initializing", "running"]:
            for waiting in [0, 1, 8]:
                self.assertEqual(
                    w.busy(dict(agent, status=status, waitingOn=waiting)),
                    status in ("running", "initializing"),
                )

    def test_collect_skips_local_children_not_cross_workspace_roots(self):
        root = dict(agent, labels={}, provider="test", waitingOn=1)
        child = dict(root, id="b" + aid[1:], labels={"paseo.parent-agent-id": aid}, status="running")
        second = dict(space, name="linked", workspaceId="wks_6789")
        linked = dict(child, id="c" + aid[1:], workspaceId=second["workspaceId"])
        helper = dict(root, id="d" + aid[1:], background=True)
        with patch.object(
            w, "read", side_effect=[[root, child, linked, helper], [dict(space, name="a"), second], [], []]
        ):
            _, active = w.collect()
        self.assertEqual(set(active), {aid, linked["id"]})

    def test_turn_ownership_and_new_hand(self):
        old = "2026-12-26T08:00:00.000Z"
        other = "b" + aid[1:]
        for has_user, user_at, expire in [
            (True, None, True),
            (False, when, True),
            (False, None, False),
            (False, old, False),
        ]:
            with self.subTest(has_user=has_user, user_at=user_at):
                hands = [w.card("hand", title, "请审批", old) for title in ["旧一", "旧二"]]
                keep = [w.card(k, k, "不变", old) for k in ["wait", "block", "far"]]
                keep[-1]["date"] = "2027-01-01"
                w.state = {aid: dict(w.fresh(agent, True), cards=hands + keep), other: {"cards": hands[:1]}}
                logs = [{"type": "user_message", "text": "本轮答复"}] if has_user else []
                logs.append(
                    {"type": "assistant_message", "text": "请决定新的方案。" + other, "messageId": "new"}
                )
                output = [("hand", "新问题", "请决定新的方案", "", -1)]
                with (
                    patch.object(w, "read", return_value={"agentId": aid, "items": logs}),
                    patch.object(w, "reconcile", return_value=(output, set(), False)) as classify,
                ):
                    w.refresh(aid, dict(agent, lastUserMessageAt=user_at), True, "示例")
                cards = w.state[aid]["cards"]
                self.assertEqual(cards[:-1], keep if expire else hands + keep)
                self.assertEqual(cards[-1]["title"], "新问题")
                self.assertIn((other, hands[0]), classify.call_args.args[2])
                self.assertEqual(w.state[other]["cards"], hands[:1])

    def test_failed_turn_keeps_hand_and_does_not_advance(self):
        old = w.card("hand", "旧问题", "请审批", when)
        w.state = {aid: dict(w.fresh(agent, True), version="", cards=[old])}
        entry = ({}, {aid: (dict(agent, waitingOn=1), True, "测试")})
        logs = {
            "agentId": aid,
            "items": [{"type": "user_message", "text": "确认"}, {"type": "assistant_message", "text": raw}],
        }
        with (
            patch.object(w, "collect", return_value=entry),
            patch.object(w, "read", return_value=logs),
            patch.object(w, "ask", return_value="bad"),
        ):
            w.refresh_round()
        self.assertEqual(w.state[aid]["cards"], [old])
        self.assertEqual(w.state[aid]["version"], "")

    def test_sync_all_roots_and_processed_schedule(self):
        second = scheduled_id
        later = "2026-12-26T08:37:12.123Z"
        w.active = {
            aid: (dict(agent, waitingOn=1), True, "root"),
            second: (dict(agent, id=second, updatedAt=later), True, "other"),
        }
        w.badge_sets = {True: {wid: "none", "wks_empty": "none"}}
        w.state = {aid: w.fresh(agent, True)}
        self.assertEqual(w.host_synced(True, {wid: 777}), {wid: 777, "wks_empty": 0})
        log = {"agentId": second, "items": [{"type": "assistant_message", "text": "雷达结果=完成"}]}
        with patch.object(w, "read", return_value=log):
            w.refresh(second, *w.active[second])
        self.assertEqual(w.host_synced(True, {})[wid], int(w.epoch(later).timestamp()) * 1000 + 123)
        w.state[aid]["version"] = ""
        self.assertEqual(w.host_synced(True, {wid: 777})[wid], 777)

    def test_identical_message_in_new_turn(self):
        rec = dict(w.fresh(agent, True), fp=w.digest("assistant_message" + raw), messageId="previous")
        w.state = {aid: rec}
        log = {
            "agentId": aid,
            "items": [
                {"type": "user_message", "text": "再次确认"},
                {"type": "assistant_message", "text": raw, "messageId": "new"},
            ],
        }
        with (
            patch.object(w, "read", return_value=log),
            patch.object(w, "reconcile", return_value=([], set(), False)) as classify,
        ):
            w.refresh(aid, agent, True, "示例")
            w.refresh(aid, agent, True, "示例")
            classify.assert_called_once()

    def test_config_discovery_and_local_guard(self):
        w.load_config()
        self.assertEqual(w.host_flags, [False])
        self.assertEqual(w.labels, {False: "本机", True: "远端"})
        default = self.home / ".wanda/radar-watch.json"
        default.parent.mkdir()
        default.write_text('{"local_server_id":"local","remote_ssh":null}')
        server_id = self.home / ".paseo/server-id"
        server_id.parent.mkdir()
        server_id.write_text("other")
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            w.load_config()
        server_id.write_text("local\n")
        w.load_config()
        self.assertEqual(w.host_flags, [False])
        example = json.loads((script.parent / "examples/radar-watch.example.json").read_text())
        override = self.home / "example.json"
        os.environ["WANDA_RADAR_CONFIG"] = str(override)
        for key, flags in [("单机", [False]), ("双机", [False, True])]:
            settings = example[key]
            if key == "双机":
                settings["remote_server_id"] = "remote"
            override.write_text(json.dumps(settings))
            w.load_config()
            self.assertEqual(w.host_flags, flags)
        command = w.ssh_command("true")
        self.assertEqual(command[-2], "remote-host")
        self.assertIn('test "$(cat ~/.paseo/server-id)" = remote', command[-1])
        w.configure({"remote_ssh": "remote-host"})
        self.assertNotIn("server-id", w.ssh_command("true")[-1])

    def test_schedule_changes_are_discovered_on_every_round(self):
        w.configure({"remote_ssh": "", "schedule_agents": ["manual"]})
        directory = self.home / ".paseo/schedules"
        directory.mkdir(parents=True)
        (directory / "bad.json").write_text("{")
        for name, status, kind in [
            ("included", "active", "agent"),
            ("paused", "paused", "agent"),
            ("other", "active", "workspace"),
        ]:
            (directory / (name + ".json")).write_text(
                json.dumps({"status": status, "target": {"type": kind, "agentId": name}})
            )
        with patch.object(w, "read", side_effect=AssertionError("Unexpected SSH")):
            self.assertEqual(w.discover_schedules(), {"manual", "included"})
            (directory / "included.json").unlink()
            self.assertEqual(w.discover_schedules(), {"manual"})

    def test_receipt_requires_assistant_message_and_verified_handoff(self):
        def receipt(text, kind="assistant_message"):
            return w.schedule_result(scheduled_id, False, {"text": text, "type": kind})

        self.assertIsNone(receipt("雷达结果=完成", "user_message"))
        self.assertEqual(receipt("雷达结果=完成\n补充说明")[0], "done")
        self.assertEqual(receipt("**雷达结果=完成**。\n")[0], "done")
        self.assertEqual(receipt("雷达结果=异常")[0], "block")
        for remote, title, status, expected in [
            (False, "⚠ 示例", "idle", "done"),
            (True, "⚠ 示例", "idle", "block"),
            (False, "普通会话", "idle", "block"),
            (False, "⚠ 示例", "error", "block"),
        ]:
            w.active = {aid: (dict(agent, status=status, updatedAt="2000-01-01T00:00:00Z"), remote, title)}
            self.assertEqual(receipt("雷达结果=已转交 " + wid)[0], expected)

    def test_receipt_reconciles_deadlines_and_keeps_them_on_invalid_output(self):
        old = w.card("far", "报告", "复查结果", when, "2027-01-05")
        target = dict(agent, id=scheduled_id)
        detail = "下次复查改到 2027-01-06"
        log = {
            "agentId": scheduled_id,
            "items": [{"type": "assistant_message", "text": detail + "\n雷达结果=完成"}],
        }
        changed = json.dumps(
            {"cards": [["F", "复查报告", "按新日期复查", detail, "2027-01-06", 0]], "closed": []}
        )
        for answer, day in [(changed, "2027-01-06"), ("invalid", "2027-01-05")]:
            w.state = {scheduled_id: dict(w.fresh(target, False), cards=[old])}
            with patch.object(w, "read", return_value=log), patch.object(w, "ask", return_value=answer):
                w.refresh(scheduled_id, target, False, "示例")
            dated, done = w.state[scheduled_id]["cards"]
            self.assertEqual(dated["date"], day)
            self.assertEqual(done["kind"], "done")

    def test_failure_is_local_and_changed_session_cannot_close_another_card(self):
        other = dict(agent, id=scheduled_id, workspaceId="wks_other")
        one = {aid: (agent, False, "示例"), scheduled_id: (other, False, "巡检")}
        log = {"agentId": scheduled_id, "items": [{"type": "assistant_message", "text": "雷达结果=完成"}]}
        w.state = {}
        with (
            patch.object(w, "collect", return_value=({}, one)),
            patch.object(w, "read", side_effect=[RuntimeError(), log]),
        ):
            w.refresh_round()
        self.assertNotIn(aid, w.state)
        self.assertEqual(w.state[scheduled_id]["version"], when)
        old = w.card("hand", "审核", "等确认", when)
        w.state[scheduled_id]["cards"] = [old]
        previous = dict(w.fresh(agent, False), version="")
        w.state[aid] = previous.copy()
        changed = dict(one)
        changed[aid] = (dict(agent, status="running"), False, "示例")
        with (
            patch.object(w, "collect", side_effect=[({}, one), ({}, changed)]),
            patch.object(w, "refresh", return_value=[(scheduled_id, old)]),
        ):
            w.refresh_round()
        self.assertEqual(w.state[scheduled_id]["cards"], [old])
        self.assertEqual(w.state[aid], previous)
        self.assertEqual(w.stats["skipped_changed"], 1)

    def test_literal_labels_and_host_specific_orphans(self):
        local = "桌面(1)+"
        remote = "远端.2"
        local_row = "- **示例**：复查 · 12-26 " + local + suffix + "\n"
        remote_row = local_row.replace(local, remote)
        content = "## Handed Off\n" + local_row + remote_row
        w.hosts = {False: ([], [dict(space, workspaceId="wks_other")])}
        for dest in ["", "remote-host"]:
            w.configure({"remote_ssh": dest, "local_label": local, "remote_label": remote})
            if dest:
                w.hosts[True] = ([], [space])
            self.assertEqual(w.prune_archived_base(content, "now"), "## Handed Off\n" + remote_row)
            self.assertEqual(w.prune_archived_base(local_row, "assistant-radar"), "")

    def test_opencode_defaults_and_override(self):
        settings = self.home / ".config/opencode/opencode.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"model":"provider/default"}')
        reply = json.dumps({"type": "text", "part": {"text": "{}"}})
        with (
            patch.object(w.shutil, "which", return_value="auto"),
            patch.object(w.sp, "run", return_value=subprocess.CompletedProcess([], 0, reply)) as run,
        ):
            self.assertEqual(w.ask("分类"), "{}")
            self.assertEqual(run.call_args.args[0][0], "auto")
            self.assertEqual(run.call_args.args[0][-1], "provider/default")
            self.assertEqual(run.call_args.kwargs["cwd"], script.parent / "classify")
            w.configure(
                {"model": "provider/custom", "opencode_bin": "custom", "classify_dir": str(settings.parent)}
            )
            w.ask("分类")
            self.assertEqual(run.call_args.args[0][0], "custom")
            self.assertEqual(run.call_args.args[0][-1], "provider/custom")
            self.assertEqual(run.call_args.kwargs["env"]["OPENCODE_CONFIG"], str(settings))
            w.configure({"model": "invalid"})
            with self.assertRaises(ValueError):
                w.ask("分类")

    def install_fake_host(self, home, target, workspace):
        # Exercise real CLI argument parsing, versioned writes and atomic file replacement
        # with both host directories and every command confined to this test fixture.
        tools = home / ".local/bin"
        tools.mkdir(parents=True)
        (home / ".paseo/schedules").mkdir(parents=True)
        (home / ".paseo/server-id").write_text(workspace)
        (home / ".paseo/schedules/job.json").write_text(
            json.dumps({"status": "active", "target": {"type": "agent", "agentId": target}})
        )
        # Completion rows expire after 24 hours. Keep the CLI fixture inside that window.
        self.cli_when = w.dt.datetime.now(w.dt.timezone.utc).isoformat(timespec="milliseconds")
        (home / "agent.json").write_text(
            json.dumps(
                dict(agent, id=target, workspaceId=workspace, labels={}, provider="test", updatedAt=self.cli_when)
            )
        )
        (home / "now").write_text(base.removesuffix(manual))
        (home / "assistant-radar").write_text(far)
        for command in ["paseo", "wanda"]:
            path = tools / command
            path.write_text("#!" + sys.executable + "\n" + FAKE_CLI)
            path.chmod(0o700)
        # An attempt to classify a valid scheduled receipt must fail this test.
        for command in ["ssh", "opencode"]:
            path = tools / command
            path.write_text('#!/bin/sh\ntouch "$HOME/unexpected"\nexit 1\n')
            path.chmod(0o700)

    def run_watcher(self, settings=None, success=True, mode="--apply"):
        path = self.home / "watch.json"
        if settings is not None:
            path.write_text(json.dumps(settings))
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "WANDA_RADAR_CONFIG": str(path)}
        result = subprocess.run(
            [sys.executable, str(script), mode],
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertFalse((self.home / "unexpected").exists())
        return result

    def test_preview_initializes_empty_cache_without_publishing(self):
        self.install_fake_host(self.home, aid, wid)
        (self.home / ".paseo/server-id").unlink()
        original = (self.home / "now").read_text()
        result = self.run_watcher(mode="--preview")
        self.assertIn("本机" + suffix, result.stdout)
        self.assertEqual(json.loads((w.root / "radar-tasks.json").read_text()), {"sessions": {}})
        self.assertEqual(original, (self.home / "now").read_text())
        self.assertFalse((w.root / "workspace-synced.json").exists())
        self.assertFalse((w.root / "workspace-badges.json").exists())

    def test_publish_never_advances_watermark_before_badges(self):
        w.root.mkdir(parents=True)
        w.apply = True
        w.badge_sets = {False: {wid: "done"}}
        w.synced_sets = {False: {wid: 123}}
        stamp = w.root / "workspace-synced.json"
        stamp.write_text(json.dumps({wid: 1}))
        original = Path.replace
        order = []

        def record(temp, dest):
            order.append(dest.name)
            self.assertEqual(json.loads(stamp.read_text()), {wid: 1})
            return original(temp, dest)

        with patch.object(Path, "replace", record):
            w.publish(False)
        self.assertEqual(order, ["workspace-badges.json", "workspace-synced.json"])
        self.assertEqual(json.loads(stamp.read_text()), {wid: 123})
        w.badge_sets[False][wid] = "wait"
        w.synced_sets[False][wid] = 456
        with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
            w.publish(False)
        self.assertEqual(json.loads(stamp.read_text()), {wid: 123})

    def test_classifier_receives_only_redacted_assistant_excerpts(self):
        w.state = {}
        log = {
            "agentId": aid,
            "items": [
                {"type": "user_message", "text": "用户原话请保留在本地"},
                {"type": "assistant_message", "text": "计划复核日期 2027-01-05\n密码 样本内容"},
            ],
        }
        with (
            patch.object(w, "read", return_value=log),
            patch.object(w, "ask", return_value='{"cards":[],"closed":[]}') as ask,
        ):
            w.refresh(aid, agent, False, "示例")
        prompt = ask.call_args.args[0]
        self.assertIn("2027-01-05", prompt)
        self.assertNotIn("用户原话", prompt)
        self.assertNotIn("样本内容", prompt)

    def test_single_machine_first_run_and_cache(self):
        self.install_fake_host(self.home, aid, wid)
        self.run_watcher()
        self.assertEqual(w.root.stat().st_mode & 0o777, 0o700)
        self.assertIn(aid, json.loads((w.root / "radar-tasks.json").read_text())["sessions"])
        self.assertIn("本机" + suffix, (self.home / "now").read_text())
        self.assertEqual(json.loads((w.root / "workspace-badges.json").read_text()), {wid: "done"})
        self.assertEqual(
            json.loads((w.root / "workspace-synced.json").read_text()),
            {wid: round(w.epoch(self.cli_when).timestamp() * 1000)},
        )
        self.assertIn("cached", self.run_watcher({"remote_ssh": ""}).stdout)
        self.assertEqual((self.home / "now").read_text().count(suffix), 1)
        self.assertFalse((w.root / "topics-base-content").exists())

    def install_fake_pair(self):
        remote = self.home / "remote"
        self.install_fake_host(self.home, aid, wid)
        self.install_fake_host(remote, scheduled_id, "wks_remote")
        # Execute only the guarded remote command in a second temporary HOME.
        ssh = self.home / ".local/bin/ssh"
        ssh.write_text("""#!/bin/sh
for cmd do :; done
export HOME="$HOME/remote"
exec /bin/sh -c "$cmd"
""")
        config = {
            "remote_ssh": "remote-host",
            "local_label": "桌面+",
            "remote_label": "移动(2)",
            "remote_server_id": "wks_remote",
            "local_server_id": wid,
        }
        return remote, config

    def test_cached_handoff_publishes_archive_to_both_hosts_in_one_pass(self):
        remote, config = self.install_fake_pair()
        target = dict(
            agent, id=str(UUID(int=3 << 96)), workspaceId="wks_target", provider="test", labels={},
            updatedAt=self.cli_when, status="running",
        )
        for kind, msg, section in [
            ("wait", "已转交后续会话，正在执行中", "## Running / Waiting"),
            ("done", "转交任务已处理完并归档", "## Just Completed"),
        ]:
            if kind == "done":
                target.update(status="closed", archivedAt=w.dt.datetime.now(w.dt.timezone.utc).isoformat())
            (remote / "target.json").write_text(json.dumps(target))
            self.run_watcher(config)
            rec = json.loads((w.root / "radar-tasks.json").read_text())["sessions"][scheduled_id]
            self.assertEqual(rec["handoff"], "wks_target")
            self.assertEqual(rec["version"], self.cli_when)
            self.assertEqual(rec["cards"][0]["kind"], kind)
            for home in [self.home, remote]:
                text = (home / "now").read_text()
                self.assertEqual(text.count("（wks_remote · "), 1)
                self.assertIn(msg, text.split(section)[1].split("## ")[0])
                badges = json.loads((home / ".wanda/state/workspace-badges.json").read_text())
                self.assertEqual(badges["wks_remote"], kind)
                self.assertFalse((home / "unexpected").exists())
        self.assertEqual(rec["cards"][0]["when"], target["archivedAt"])
        self.assertNotIn("wks_target", badges)
        self.assertEqual((remote / "log-reads").read_text(), "1")

    def test_dual_machine_preflight_publish_and_verification(self):
        remote, config = self.install_fake_pair()
        (remote / "assistant-radar").write_text(far + "\n")
        self.run_watcher(config, success=False)
        self.assertFalse((w.root / "workspace-synced.json").exists())
        self.assertNotIn(wid, (self.home / "now").read_text())
        sync = self.home / ".local/bin/wanda-brain-sync.py"
        sync.write_text(
            'from pathlib import Path\nhome=Path.home()\n(home/"remote/assistant-radar").write_text((home/"assistant-radar").read_text())\n'
        )
        self.assertIn("brain-sync preflight", self.run_watcher(config).stdout)
        text = (self.home / "now").read_text()
        self.assertIn("桌面+（" + wid, text)
        self.assertIn("移动(2)（wks_remote", text)
        self.assertEqual(text, (remote / "now").read_text())
        for file in ["workspace-synced.json", "workspace-badges.json"]:
            value = (w.root / file).read_bytes()
            self.assertEqual(value, (remote / ".wanda/state" / file).read_bytes())
            self.assertEqual(set(json.loads(value)), {wid, "wks_remote"})
        self.assertFalse((remote / "unexpected").exists())
        self.run_watcher(dict(config, remote_server_id="other"), success=False)

    def test_collect_ignores_archived_and_background_parents(self):
        for flags in [{"archivedAt": when}, {"background": True}]:
            with self.subTest(flags=flags):
                old = dict(agent, provider="test", labels={}, status="error", **flags)
                child = dict(agent, id="e" + aid[1:], provider="test", labels={"paseo.parent-agent-id": aid})
                replies = [[old, child], [dict(space, name="主会话")], [], []]
                with patch.object(w, "read", side_effect=replies) as read:
                    w.hosts, visible = w.collect()
                self.assertEqual(read.call_args_list[0].args, (False, "paseo", "ls", "--all", "--json"))
                self.assertEqual(set(visible), {child["id"]})
                self.assertIn(old, w.hosts[False][0])
                self.assertEqual(w.host_badges(False, {}), {wid: "none"})


class TestHandoff(unittest.TestCase):
    def setUp(self):
        self.source = dict(agent, id=scheduled_id, workspaceId="wks_source")
        self.target = dict(agent, updatedAt="2026-12-26T08:37:00Z")
        self.archived = dict(self.target, status="closed", archivedAt="2026-12-26T08:37:10Z")
        self.receipt = {"type": "assistant_message", "text": "雷达结果=已转交 " + wid}
        self.log = {"agentId": scheduled_id, "items": [self.receipt]}
        self.deadline = w.card("far", "复查", "保留原截止日", when, "2027-01-01", ["link"])
        for key, value in [
            ("SCHEDULE_AGENTS", {scheduled_id}),
            ("now", w.epoch("2026-12-26T08:37:20Z")),
            ("state", {aid: w.fresh(self.target, True)}),
        ]:
            mock = patch.object(w, key, value, create=True)
            mock.start()
            self.addCleanup(mock.stop)
        w.hosts, w.active = self.snapshot()

    def snapshot(self, targets=(), title=None):
        visible = {scheduled_id: (self.source, True, "巡检")}
        if title is not None:
            visible[aid] = (targets[0], True, title)
        return {True: ([self.source, *targets], [])}, visible

    def test_quoted_handoff_before_alert_confirmation(self):
        w.hosts, w.active = self.snapshot([self.target], "⚠ 告警")
        summary = (
            f"- **报告**：已发送，正文回读一致，末行“雷达结果=已转交 {wid}”；state 与 memory 已更新。\n"
            "- **已创建异常告警会话**。"
        )
        log = dict(self.log, items=[dict(self.receipt, text=summary)])
        stale = w.card("block", "巡检", "重复待办", when)
        w.state[scheduled_id] = dict(w.fresh(self.source, True), version="", cards=[stale])
        with patch.object(w, "read", return_value=log), patch.object(w, "ask") as ask:
            w.refresh(scheduled_id, *w.active[scheduled_id])
            ask.assert_not_called()
        rec = w.state[scheduled_id]
        self.assertEqual(rec["handoff"], wid)
        self.assertEqual([(c["kind"], c["msg"]) for c in rec["cards"]], [("done", w.ALERT_HANDOFF)])

    def test_receipt_tail_priority_and_nonempty_limit(self):
        for text, expected in [
            ("> - **雷达结果=完成**。\n" + "\n  \n说明\n" * 5, "done"),
            ("雷达结果=异常\n雷达结果=完成\n补充", "done"),
            ("- **雷达结果=异常**！\n上次为“雷达结果=完成”。", "block"),
            ("上次为“雷达结果=异常”。\n本轮为“雷达结果=完成”。", "done"),
            ("本轮“雷达结果=异常”，复核“雷达结果=异常”。", "block"),
            ("回执“雷达结果=完成”。\n示例：雷达结果=完成 或 雷达结果=异常", "done"),
            ("本轮“雷达结果=异常”。\n雷达结果=已转交 wks_xxx", "block"),
        ]:
            with self.subTest(text=text):
                result = w.schedule_result(scheduled_id, True, dict(self.receipt, text=text))
                self.assertEqual((result[0], result[2]), (expected, ""))

    def test_ignore_ambiguous_placeholder_and_invalid_receipts(self):
        for text in [
            "示例：雷达结果=完成、雷达结果=异常、雷达结果=已转交 wks_xxx",
            "雷达结果=已转交 wks_one 或 雷达结果=已转交 wks_two",
            "雷达结果=已转交 wks_xxx",
            "示例“雷达结果=已转交 wks_example”。",
            "雷达结果=已转交 wks_example",
            "雷达结果=已转交 wks_bad_id",
            "雷达结果=完成度",
            "雷达结果=完成" + "\n说明" * 6,
            "摘要“雷达结果=异常”" + "\n说明" * 6,
        ]:
            with self.subTest(text=text):
                self.assertIsNone(w.schedule_result(scheduled_id, True, dict(self.receipt, text=text)))
        self.assertIsNone(w.schedule_result(aid, True, self.receipt))
        self.assertIsNone(w.schedule_result(scheduled_id, True, dict(self.receipt, type="user_message")))

    def test_priority_includes_hidden_children_before_alert_and_archive(self):
        child = dict(self.target, id="child", status="initializing")
        error = dict(child, id="failed", status="error")
        old = dict(self.archived, id="old")
        for items, title, expected in [
            ([self.target, child, error, old], "⚠ 告警", ("block", "转交会话报错，请检查执行结果")),
            ([self.target, child, old], "⚠ 告警", ("wait", "已转交后续会话，正在执行中")),
            ([dict(self.target, status="running")], "自动处置", ("wait", "已转交后续会话，正在执行中")),
            ([child], None, ("wait", "已转交后续会话，正在执行中")),
            ([self.target, dict(error, background=True)], "⚠ 告警", ("done", "已转交独立告警会话")),
            ([self.archived], None, ("done", "转交任务已处理完并归档")),
        ]:
            with self.subTest(expected=expected, title=title):
                w.hosts, w.active = self.snapshot(items, title)
                self.assertEqual(w.schedule_result(scheduled_id, True, self.receipt), (*expected, wid))

    def test_grace_uses_latest_live_update_and_expires_at_45_seconds(self):
        old = dict(self.target, updatedAt="2026-12-26T08:00:00Z")
        recent = dict(self.target, id="child")
        w.hosts, w.active = self.snapshot([old, recent], "自动处置")
        for age in [0, 5, 44.999, 45, 60, -1]:
            with self.subTest(age=age):
                w.now = w.epoch(recent["updatedAt"]) + w.dt.timedelta(seconds=age)
                expected = (
                    ("wait", "转交会话刚结束，等待收口归档")
                    if 0 <= age < 45
                    else ("block", "转交会话未归档且未标⚠，请检查结果")
                )
                self.assertEqual(w.verify_handoff(scheduled_id, True, wid), expected)

    def test_archive_requires_latest_success_by_update_time(self):
        earlier = dict(self.archived, id="old", updatedAt=when, archivedAt="2026-12-26T08:37:15Z")
        for error in [False, True]:
            older = dict(earlier, status="closed" if error else "error")
            latest = dict(self.archived, status="error" if error else "closed")
            for order in [[older, latest], [latest, older]]:
                w.hosts, w.active = self.snapshot(order)
                expected = (
                    ("block", "未核实独立告警会话，请检查转交结果")
                    if error
                    else ("done", "转交任务已处理完并归档")
                )
                self.assertEqual(w.verify_handoff(scheduled_id, True, wid), expected)

    def test_missing_background_other_host_and_self_never_verify(self):
        unknown = ("block", "未核实独立告警会话，请检查转交结果")
        self.assertEqual(w.schedule_result(scheduled_id, True, self.receipt), (*unknown, wid))
        w.hosts[False] = ([self.archived], [])
        w.active[aid] = (self.target, False, "⚠ 异机")
        w.hosts[True][0].extend([dict(self.archived, background=True), dict(self.archived, id=scheduled_id)])
        self.assertEqual(w.verify_handoff(scheduled_id, True, wid), unknown)
        source_wid = self.source["workspaceId"]
        w.active[aid] = (dict(self.target, workspaceId=source_wid), True, "⚠ 同工作区")
        receipt = dict(self.receipt, text="雷达结果=已转交 " + source_wid)
        self.assertEqual(w.schedule_result(scheduled_id, True, receipt), (*unknown, ""))

    def test_cached_handoff_tracks_final_snapshot_without_logs_or_model(self):
        status = w.card("wait", "巡检", "已转交后续会话，正在执行中", when)
        rec = dict(w.fresh(self.source, True), scheduled=True, handoff=wid, cards=[self.deadline, status])
        w.state[scheduled_id] = rec
        previous = self.snapshot([dict(self.target, status="running")], "自动处置")
        for targets, title, kind, msg, stamp in [
            ([self.target], "自动处置", "wait", "转交会话刚结束，等待收口归档", self.target["updatedAt"]),
            ([self.target], "⚠ 告警", "done", "已转交独立告警会话", self.target["updatedAt"]),
            (
                [dict(self.target, status="error")], "⚠ 告警", "block",
                "转交会话报错，请检查执行结果", self.target["updatedAt"],
            ),
            ([self.archived], None, "done", "转交任务已处理完并归档", self.archived["archivedAt"]),
            ([self.target], "⚠ 告警", "done", "已转交独立告警会话", self.archived["archivedAt"]),
        ]:
            final = self.snapshot(targets, title)
            with self.subTest(msg=msg), patch.object(w, "collect", side_effect=[previous, final]):
                with patch.object(w, "read") as read, patch.object(w, "ask") as ask:
                    w.refresh_round()
                    read.assert_not_called()
                    ask.assert_not_called()
                self.assertIs(w.state[scheduled_id]["cards"][1], status)
                self.assertEqual(status, w.card(kind, "巡检", msg, stamp))
                self.assertEqual(
                    rec["cards"][0], w.card("far", "复查", "保留原截止日", when, "2027-01-01", ["link"])
                )
                self.assertEqual((rec["version"], rec["handoff"]), (when, wid))
            previous = final

    def test_legacy_receipts_read_once_then_follow_archive(self):
        for kind, msg in [("block", "未核实独立告警会话，请检查转交结果"), ("done", "已转交独立告警会话")]:
            old = w.card(kind, "巡检", msg, when)
            rec = dict(w.fresh(self.source, True), scheduled=True, cards=[self.deadline, old])
            w.state[scheduled_id] = rec
            running = self.snapshot([dict(self.target, status="running")], "自动处置")
            archived = self.snapshot([self.archived])
            with patch.object(w, "collect", side_effect=[running, archived, archived, archived]):
                with patch.object(w, "read", return_value=self.log) as read, patch.object(w, "ask") as ask:
                    w.refresh_round()
                    self.assertEqual(rec["handoff"], wid)
                    self.assertIs(rec["cards"][0], self.deadline)
                    self.assertEqual(
                        rec["cards"][1], w.card("done", "巡检", "转交任务已处理完并归档", self.archived["archivedAt"])
                    )
                    w.refresh_round()
                    read.assert_called_once_with(
                        True, "paseo", "agent", "logs", scheduled_id, "--tail", "100", "--json"
                    )
                    ask.assert_not_called()

    def test_new_receipt_or_user_message_clears_target(self):
        for line, kind in [("雷达结果=完成", "done"), ("雷达结果=异常", "block")]:
            message = dict(self.receipt, text=line)
            self.assertEqual(w.schedule_result(scheduled_id, True, message)[2], "")
            with patch.object(w, "read", side_effect=[self.log, dict(self.log, items=[message])]):
                w.refresh(scheduled_id, *w.active[scheduled_id])
                self.assertEqual(w.state[scheduled_id]["handoff"], wid)
                w.refresh(scheduled_id, *w.active[scheduled_id])
                self.assertEqual(w.state[scheduled_id]["handoff"], "")
                self.assertEqual(w.state[scheduled_id]["cards"][0]["kind"], kind)
        user = {"type": "user_message", "text": "继续"}
        with patch.object(w, "read", side_effect=[self.log, dict(self.log, items=[user])]):
            w.refresh(scheduled_id, *w.active[scheduled_id])
            w.refresh(scheduled_id, *w.active[scheduled_id])
        self.assertEqual(w.state[scheduled_id]["handoff"], "")


FAKE_CLI = """
import hashlib, json, sys
from pathlib import Path

home=Path.home()
args=sys.argv[1:]
if Path(sys.argv[0]).name=="paseo":
    agent=json.loads((home/"agent.json").read_text())
    path=home/"target.json"
    target=json.loads(path.read_text()) if path.exists() else None
    if args==["ls","--all","--json"]:
        result=[agent, target] if target else [agent]
    elif args==["workspace","ls","--json"]:
        result=[dict(workspaceId=agent["workspaceId"],name="示例",background=False)]
        if target and not target["archivedAt"]:
            result.append(dict(workspaceId=target["workspaceId"],name="下游",background=False))
    else:
        assert args[:3]==["agent","logs",agent["id"]]
        with (home/"log-reads").open("a") as f:
            f.write("1")
        receipt="雷达结果=已转交 "+target["workspaceId"] if target else "雷达结果=完成"
        result=dict(agentId=agent["id"],items=[dict(type="assistant_message",text=receipt)])
else:
    topic=args[args.index("--topic")+1]
    path=home/topic
    text=path.read_text()
    version=hashlib.sha256(text.encode()).hexdigest()
    if args[1]=="write":
        patch=json.loads(args[2])
        assert patch["expectedVersion"]==version and patch["oldText"]==text
        path.write_text(patch["text"])
        result={"kind":"ok"}
    else:
        result=dict(kind="ok",exists=True,truncated=False,topic=topic,version=version,text=text)
print(json.dumps(result))
"""

if __name__ == "__main__":
    unittest.main()
