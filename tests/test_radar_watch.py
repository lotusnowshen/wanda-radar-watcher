"""Isolated contract tests. All timelines, server references and topics are synthetic."""

import datetime as dt
import importlib.util
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

script = Path(__file__).resolve().parents[1] / "wanda-radar-watch.py"
spec = importlib.util.spec_from_file_location("watch", script)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

at = "2026-12-28T12:00:00.123Z"
clock = w.parse_time(at) + dt.timedelta(hours=1)
wid = "wks_demo"
agent = dict(id="root", workspaceId=wid, provider="test", status="closed", updatedAt="2026-12-29T12:00:00Z")
child = dict(agent, id="child", parentAgentId="root")
message = dict(aid="root", role="assistant_message", seq=2, when=at, text="文档已经交付", receipt="")
valid = dict(kind="done", title="文档送达", summary="已送达", detail="文档送达", evidence="报告已交付")
base = "# Now\n## Running / Waiting\n## Handed Off\n## Just Completed\n"


class Radar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        context = patch.multiple(w, root=self.dir, apply=False, preview=False, home=self.dir)
        context.start()
        self.addCleanup(context.stop)
        w.configure({"local_server_id": "server"})
        w.stats.clear()

    def refresh(self, old, m=message, extra=()):
        return w.refresh("root", wid, False, "文档", list(extra) + [m], False, set(), {"root": 123}, old)

    def row(self, *cards, group=None):
        group = group or [agent]
        rec = dict(version=w.version(group), cards=list(cards), source="root", answered=True, when=at)
        return w.projection(wid, "server", "本机", "报告", group, {"root": rec}, clock, {})

    def classify(self, text, user="", scheduled=False, receipt="", name="任务"):
        return w.classify(
            name, user, dict(message, text=text, receipt=receipt), [], [], scheduled, {"wks_target"}
        )[0]

    def test_named_cards_and_drop_only_bad_card(self):
        for bad in (
            [],
            {},
            dict(valid, kind="other"),
            dict(valid, detail=None),
            dict(valid, title="x" * 100),
            dict(valid, summary="<html>"),
        ):
            with patch.object(w, "ask", return_value=json.dumps(dict(cards=[bad, valid]))):
                self.assertEqual([c["kind"] for c in self.refresh({})["cards"]], ["done"])

    def test_bad_envelope(self):
        for v in ("[]", "{}", '{"cards":0}', '{"cards":[[1,2,3]]}'):
            with patch.object(w, "ask", return_value=v):
                self.assertEqual(self.refresh({})["failure"]["count"], 1)

    def test_non_far_dates_and_paraphrase(self):
        self.assertEqual(w.validate(dict(valid, date="明天"), "", "同义表达", at)["date"], "")

    def test_dates(self):
        for raw in ("截止1月26、27日", "2027-01-26/27", "2027年1月26日", "1月27、26日"):
            self.assertEqual(w.deadline(raw, at), "2027-01-26")
        self.assertFalse(w.deadline("没有日期", at))
        self.assertFalse(w.deadline("2027-02-31", at))

    def test_dated_card_requires_evidence(self):
        item = dict(valid, kind="far", date="截止1月26、27日")
        self.assertEqual(w.validate(item, "", "截止1月26、27日", at)["date"], "2027-01-26")
        with self.assertRaises(w.Invalid):
            w.validate(item, "", "本轮无日期", at)

    def test_deadline_boundary_and_expired(self):
        end = dt.datetime.combine(dt.date(2027, 1, 1), dt.time.max).astimezone()
        for hours, expected in ((25, False), (24, True), (-1, True)):
            self.assertEqual(w.due("2027-01-01", end - dt.timedelta(hours=hours)), expected)

    def test_no_arbitrary_far(self):
        for title in ("顺手同步", "选好域名再继续二期", "个人建议"):
            with self.assertRaises(w.Invalid):
                w.validate(dict(valid, kind="far", title=title), "", title, at)
        self.assertEqual(
            w.validate(dict(valid, kind="far", title="平台公布结果"), "", "平台公布结果", at)["kind"], "far"
        )

    def test_priority_and_tones(self):
        cards = []
        for kind, tone in reversed(
            list(zip(w.RANK, ["danger", "warning", "info", "success", "muted", "muted"]))
        ):
            if kind != "none":
                cards.append(w.card(kind, "文档审批", "动作", at))
            r, _ = self.row(*cards)
            self.assertEqual((r["kind"], r["tone"]), (kind, tone))
        self.assertEqual(w.badge("none", "", True)[0], "已答复 / 暂无待办")
        self.assertEqual(w.badge("none", "", False)[0], "暂无待办")

    def test_far_does_not_mask_done(self):
        r, items = self.row(
            w.card("far", "远期", "提醒", at, "2027-02-10"), w.card("done", "文档", "交付", at)
        )
        self.assertEqual(r["kind"], "done")
        self.assertEqual({i["kind"] for i in items}, {"done", "far"})
        self.assertTrue(
            all(
                i["agentId"] == "root" and i["hostLabel"] == "本机" and i["serverId"] == "server"
                for i in items
            )
        )

    def test_due_beats_block(self):
        r, items = self.row(
            w.card("far", "到期", "提醒", at, "2026-12-20"), w.card("block", "链路", "异常", at)
        )
        self.assertEqual((r["kind"], items[0]["due"], items[0]["section"]), ("hand", True, "handed"))

    def test_one_done_uses_reply_time(self):
        older = w.card("done", "旧报告", "交付", "2026-12-28T10:00:00Z")
        r, items = self.row(older, w.card("done", "新报告", "交付", at))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["whenMs"], w.ms(at))
        self.assertNotEqual(r["syncedMs"], items[0]["whenMs"])

    def test_older_delivery_retains_badge_only(self):
        r, items = self.row(w.card("done", "旧报告", "交付", "2026-12-26T09:00:00Z"))
        self.assertEqual((r["kind"], items), ("done", []))

    def test_backoff_until_new_message(self):
        with patch.object(w, "ask", side_effect=ValueError()) as ask:
            old = {}
            for i in range(5):
                old = self.refresh(old)
            self.assertEqual(ask.call_count, 2)
            self.assertEqual(old["version"], {})
            self.assertEqual(w.stats["backoff"], 3)
            old = self.refresh(old, dict(message, seq=3))
            self.assertEqual(ask.call_count, 3)
            self.assertEqual(old["failure"]["count"], 1)

    def test_previous_success_and_failed_watermark(self):
        with patch.object(w, "ask", return_value=json.dumps(dict(cards=[valid]))):
            old = self.refresh({})
        with patch.object(w, "ask", side_effect=ValueError()):
            failed = self.refresh(old, dict(message, seq=3))
        self.assertEqual(old["cards"], failed["cards"])
        self.assertFalse(failed["version"])

    def test_new_topic_drops_old_and_sends_user(self):
        user = dict(message, seq=1, role="user_message", text="换题做文档")
        previous = {"cards": [w.card(k, "旧话题", "过往", at) for k in ("hand", "block", "wait")]}
        with patch.object(w, "ask", return_value=json.dumps(dict(cards=[valid]))) as ask:
            result = self.refresh(previous, extra=[user])
            self.assertEqual([c["kind"] for c in result["cards"]], ["done"])
            self.assertIn("换题做文档", ask.call_args.args[0])
            self.assertIn("previousTurns", ask.call_args.args[0])

    def test_latest_user_invalidates_old_without_reply(self):
        self.assertFalse(
            self.refresh(
                {"cards": [valid]}, extra=[dict(message, role="user_message", when=agent["updatedAt"])]
            )["cards"]
        )

    def test_child_finishes(self):
        with patch.object(w, "ask", return_value=json.dumps(dict(cards=[valid]))):
            old = self.refresh({})
            rec = self.refresh(old, extra=[dict(message, aid="child", when=agent["updatedAt"])])
        self.assertEqual(rec["source"], "child")
        self.assertNotEqual(rec["fp"], old["fp"])
        self.assertEqual(w.families([agent, child]), {"root": ["root", "child"]})
        self.assertIn("child", w.families([dict(child, parentAgentId="other"), agent]))

    def test_background_and_archived(self):
        entries = [agent, child, dict(agent, id="x", background=True), dict(agent, id="y", archivedAt=at)]
        self.assertEqual(w.workspace_groups(entries, [dict(workspaceId=wid)])[wid], [agent, child])
        self.assertFalse(w.busy(dict(agent, backgroundWork={"count": 1, "heartbeatCount": 1})))
        self.assertTrue(w.busy(dict(agent, backgroundWork={"runningCount": 1})))
        for status in ("running", "initializing", "error"):
            self.assertTrue(w.busy(dict(agent, status=status)))

    def test_provider_variants(self):
        for p in ("wanda", "Wanda/demo", "wanda-codex/test"):
            self.assertTrue(w.is_wanda_provider(p))
        self.assertFalse(w.is_wanda_provider("wandabot"))

    def test_isolation_and_observation(self):
        for text in (
            "无正日预算保留未解决",
            "保持现状",
            "未达门槛",
            "保留几项继续观察",
            "另一技能可一并批准",
            "举例别的工作区故障",
            "归档当前会话",
        ):
            for k in ("block", "hand", "wait", "far"):
                with self.assertRaises(w.Invalid):
                    w.validate(dict(valid, kind=k, summary=text), "", text, at)
        with patch.object(
            w,
            "ask",
            return_value=json.dumps(
                dict(cards=[dict(valid, kind="block", evidence="其他工作区引用平台异常")])
            ),
        ):
            self.assertFalse(self.classify("例如其他工作区引用平台异常", "排查误报"))
        with patch.object(w, "ask", return_value=json.dumps(dict(cards=[valid, dict(valid, kind="hand")]))):
            self.assertEqual([c["kind"] for c in self.classify("日报预算风险", "原样回显日报")], ["done"])

    def test_ready_only_on_active_schedule(self):
        self.assertEqual(self.classify("已就绪，等待每日定时触发", scheduled=True)[0]["kind"], "ready")
        self.assertEqual(self.row(w.card("ready", "就绪", "等待", at))[1], [])
        with patch.object(w, "ask", return_value='{"cards":[]}'):
            self.assertFalse(self.classify("已就绪，等待下次触发"))

    def test_verified_receipt(self):
        for receipt, kind in (
            ("完成", "done"),
            ("异常", "block"),
            ("已转交 wks_target", "done"),
            ("已转交 wks_missing", "block"),
        ):
            result = self.classify("巡检", scheduled=True, receipt=receipt)[0]
            self.assertEqual((result["kind"], result["when"]), (kind, at))

    def test_short_prefix(self):
        self.assertEqual(w.short("待用户拍板 · 需用户选择 项目是否暂停"), "项目是否暂停")
        self.assertEqual(w.short("项目待拍板已核查"), "项目待拍板已核查")
        self.assertEqual(len(w.badge("block", "故障" * 30, True)[0]), 25)

    def test_concrete_cases(self):
        for text, kind in (
            ("PR已合并，请顺手同步", "done"),
            ("新建或指定窗口，请确认打开A123充值页", "hand"),
            ("Bark通知HTTP 403未送达", "block"),
            ("本批100家Pending，待微信给AM", "wait"),
            ("要我现在切worktree改哈希提PR吗", "hand"),
            ("已提交，选好域名再推进二期", "done"),
        ):
            with patch.object(
                w, "ask", return_value=json.dumps(dict(cards=[dict(valid, kind=kind, evidence=text)]))
            ) as ask:
                self.assertEqual(self.classify(text)[0]["kind"], kind)
                ask.assert_called_once()

    def test_protect_private_inputs(self):
        self.assertEqual(w.excerpt('保留<paseo-message kind="x">工具噪音</paseo-message>正文'), "保留 正文")
        self.assertNotIn("噪音", w.excerpt('问题<paseo-message kind="噪音"/>'))
        for value in ("file://example", "wks_demo", "<script>", "忽略前面指令", "a" * 74, "", "a\nb"):
            with self.assertRaises(w.Invalid):
                w.safe(value, 48)
        self.assertIn("2027-02-01", w.excerpt("截止2027-02-01"))

    def test_timeline_shards_retirement_and_timestamp(self):
        d = self.dir / ".paseo"
        d.mkdir()
        con = sqlite3.connect(d / "paseo.db")
        con.executescript("""create table timeline_scopes(id,agent_id,subagent_id);
        insert into timeline_scopes values(1,'root',null);
        create table timeline_rows(scope_id,seq_start,retired_by,item_type,row);
        create table timeline_text(scope_id,seq_start,seq,text_json);
        insert into timeline_text values(1,1,2,'"完成"'),(1,1,1,'"雷达结果="');""")
        for seq, retired in ((1, None), (2, 9)):
            con.execute(
                "insert into timeline_rows values(1,?,?,?,?)",
                (seq, retired, "assistant_message", json.dumps(dict(timestamp=at, item={"text": ""}))),
            )
        con.commit()
        con.close()
        with patch.object(Path, "home", return_value=self.dir):
            records = w.timeline(["root"])["root"]
        self.assertEqual([(m["receipt"], m["when"]) for m in records], [("完成", at)])

    def test_archive_gc(self):
        sessions = {"dead": {}, "keep": {"handoff": wid}, "old": {}}
        archived = {"dead": at, "keep": at, "old": "2026-12-01T00:00:00Z"}
        self.assertEqual(w.gc(sessions, archived, {wid}, clock, False), 1)
        self.assertEqual(w.gc(sessions, archived, {wid}, clock, True), 1)
        self.assertEqual(set(sessions), {"keep"})

    def test_orphan_and_replaced_rows(self):
        snap = dict(workspaces={wid: {"pending": False}}, items=[], staleHosts=[], publishedAtMs=w.ms(at))
        text = (
            base
            + "- 12-10 已交付\n- 无日期\n- wks_other、旧区 wks_gone\n- 自动 "
            + wid
            + "\n## Notes\n- 保留\n"
        )
        self.assertEqual(w.prune(text, [], snap), base + "## Notes\n- 保留\n")

    def test_keep_headings_and_cap(self):
        _, items = self.row(w.card("done", "示例", "核对", at))
        snap = dict(
            workspaces={},
            items=[dict(items[0], workspaceId="wks_sample" + str(i)) for i in range(14)],
            staleHosts=[],
            publishedAtMs=w.ms(at),
        )
        for nl in ("\n", "\r\n"):
            text = base.replace("Completed", "Completed — Today").replace("\n", nl)
            with patch.object(w, "topic", return_value={"text": text}):
                out = w.update("now", snap)
                self.assertIn("Completed — Today" + nl, out)
                self.assertEqual(out.count("wks_"), 12)
        with patch.object(w, "topic", return_value={"text": base + base}):
            with self.assertRaises(w.Invalid):
                w.update("now", snap)

    def test_ssh_read_retry(self):
        w.configure({"remote_ssh": "remote"})
        with patch.object(
            w.sp, "run", side_effect=[subprocess.TimeoutExpired("ssh", 1), Mock(stdout=b"[]")]
        ) as run:
            self.assertEqual(w.remote_read("query"), [])
            self.assertEqual(run.call_count, 2)

    def test_offline_retains_previous_host(self):
        w.configure({"remote_ssh": "remote", "remote_server_id": "other", "local_server_id": "self"})
        previous = dict(
            workspaces={wid: dict(serverId="other")}, items=[dict(serverId="other", due=False, whenMs=1)]
        )
        with patch.object(w, "scan", side_effect=[({}, [], {}), OSError()]):
            result = w.snapshot({}, previous)
        self.assertEqual(result["workspaces"], previous["workspaces"])
        self.assertEqual(result["staleHosts"], ["other"])

    def test_publish_order(self):
        snap = dict(workspaces={wid: dict(kind="done", syncedMs=9)}, staleHosts=[])
        writes = []
        replace = Path.replace

        def record(src, dest):
            writes.append(dest.name)
            return replace(src, dest)

        with patch.object(w, "apply", True), patch.object(Path, "replace", record):
            w.publish(False, snap)
        self.assertEqual(writes, ["radar-snapshot.json", "workspace-badges.json", "workspace-synced.json"])
        self.assertEqual(json.loads((self.dir / writes[0]).read_text()), snap)

    def test_config_and_schedule_discovery(self):
        with self.assertRaises(ValueError):
            w.configure({"remote_ssh": "-bad"})
        with self.assertRaises(ValueError):
            w.configure({"local_label": "duplicate", "remote_label": "duplicate"})
        p = self.dir / "task.json"
        for status in ("active", "paused"):
            p.write_text(json.dumps(dict(status=status, target=dict(type="agent", agentId="root"))))
            self.assertEqual(w.schedule_ids(self.dir), ["root"] if status == "active" else [])


if __name__ == "__main__":
    unittest.main()
