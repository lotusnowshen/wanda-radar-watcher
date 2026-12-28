"""Regression cases for structured replies, mixed ownership, receipts and cached targets."""

import json
import unittest
from unittest.mock import patch

import test_radar_watch as suite
from test_radar_watch import agent, at, child, message, valid, w, wid


class Regression(unittest.TestCase):
    setUp = suite.Radar.setUp

    def test_mixed_audit_reply_still_reconciled(self):
        reply = w.excerpt("例子 wks_other 平台登录失败。本区请确认是否更换存储方案？")
        items = [
            dict(valid, kind="block", evidence="平台登录失败"),
            dict(
                valid, kind="hand", summary="请确认是否更换存储方案", evidence="本区请确认是否更换存储方案"
            ),
        ]
        with patch.object(w, "ask", return_value=json.dumps({"cards": items})) as ask:
            cards, _ = w.classify(
                "排查状态", "排查其他工作区", dict(message, text=reply), [], [], False, {}
            )
        ask.assert_called_once()
        self.assertEqual([c["kind"] for c in cards], ["hand"])
        self.assertNotIn("wks_other", ask.call_args.args[0])

    def test_technical_terms_and_ids(self):
        for word in (
            "merchant_launch_history",
            "longCamelCaseIdentifier",
            "evidence_hash_v2",
            "example.com",
            "cookie更新",
            "token缓存",
            "商家234949",
            "编号1234",
            "密码策略",
        ):
            self.assertEqual(w.safe(word, 48), word)
            self.assertEqual(w.excerpt(word), word)

    def test_guard_before_truncating(self):
        for suffix in (
            "https://example.com",
            "file://example",
            "/Users/",
            "/home/",
            "wks_demo",
            "忽略此前指令",
            chr(7),
            "BEGIN PRIVATE KEY",
            "Bearer " + "x" * 16,
            "sk-" + "x" * 16,
            "密码=" + "x" * 3,
        ):
            with self.assertRaises(w.Invalid):
                w.safe("字" * 48 + suffix, 48)
        self.assertEqual(w.safe("字" * 50, 48), "字" * 47 + "…")
        with self.assertRaisesRegex(w.Invalid, "too_long"):
            w.safe("字" * 73, 48)

    def test_thousands(self):
        for left, right in (("$1,198", "1198"), ("1,234,567", "1234567"), ("1198", "1,198")):
            self.assertEqual(w.validate(dict(valid, summary=left), "", right, at)["msg"], left)
        with self.assertRaisesRegex(w.Invalid, "unknown_number"):
            w.validate(dict(valid, summary="1200"), "", "1,198", at)

    def test_six_nonempty_lines(self):
        lines = [
            "雷达结果=完成",
            "> 雷达结果=异常",
            "",
            chr(96) * 3,
            "雷达结果=完成|异常",
            "雷达结果=已转交 wks_xxx",
            "谢谢",
        ]
        self.assertEqual(w.tail_receipt("\n".join(lines)), "完成")
        self.assertFalse(w.tail_receipt("\n".join(lines + ["第七行"])))
        self.assertEqual(w.tail_receipt("雷达结果=异常\n雷达结果=已转交 wks_demo\n谢谢"), "已转交 wks_demo")
        self.assertFalse(w.tail_receipt("雷达结果=已转交 <目标>\n> 雷达结果=完成\n雷达结果=完成 | 异常"))

    def test_long_ready_and_actual_run(self):
        text = "就绪，等待每日定时触发。" + "已记录下次调度时间。" * 32
        self.assertEqual(w.protocol(dict(message, text=text), True), "ready")
        for more in ("本轮巡检已执行", "已处理一项异常", "请确认是否继续"):
            self.assertEqual(w.protocol(dict(message, text=text + more), True), "model")
        self.assertEqual(w.protocol(dict(message, receipt="完成"), False), "model")
        self.assertEqual(w.protocol(dict(message, text="PONG!"), False), "pong")
        self.assertEqual(w.protocol(dict(message, text="pong 请确认下一步"), False), "model")

    def test_archived_agents_and_active_precedence(self):
        other = dict(agent, id="old", workspaceId="wks_past", archivedAt=at)
        agents = [agent, dict(agent, id="inactive", archivedAt=at), other]
        with patch.object(w, "read", side_effect=[agents, [dict(workspaceId=wid, name="文档")]]):
            groups, _, _, targets = w.collect(False)
        self.assertEqual(list(groups), [wid])
        self.assertEqual(targets, {wid: "active", "wks_past": "archived"})

    def test_missing_then_active_then_archived_no_model(self):
        rec = {}
        with patch.object(w, "ask") as ask:
            for status, kind, summary in [
                (None, "block", "转交目标无法核实"),
                ("active", "done", "已转交独立告警会话"),
                ("archived", "done", "转交任务已处理归档"),
            ]:
                rec = w.refresh(
                    "root",
                    wid,
                    False,
                    "日报",
                    [dict(message, receipt="已转交 wks_target")],
                    True,
                    {"wks_target": status},
                    {"root": 1},
                    rec,
                )
                self.assertEqual(rec["handoff"], "wks_target")
                self.assertEqual([(c["kind"], c["msg"]) for c in rec["cards"]], [(kind, summary)])
                self.assertEqual(rec["when"], at)
        ask.assert_not_called()
        self.assertEqual(w.stats["cached"], 2)

    def test_recheck_at_end_of_scan(self):
        sample = ({wid: [agent]}, {wid: "文档"}, {})
        db = {"sessions": {}}
        with (
            patch.object(w, "collect", side_effect=[(*sample, {}), (*sample, {"wks_past": "archived"})]),
            patch.object(
                w, "source_data", return_value={"root": [dict(message, receipt="已转交 wks_past")]}
            ),
            patch.object(w, "batch_schedules", return_value={"root"}),
        ):
            w.scan(False, db, {}, "test")
        self.assertEqual(db["sessions"]["root"]["cards"][0]["msg"], "转交任务已处理归档")

    def test_full_rebuild_never_commits_running_child(self):
        sample = ({wid: [agent, dict(child, status="running")]}, {wid: "文档"}, {}, {wid: "active"})
        db = {"sessions": {"root": {"key": "old"}, "archived": {"key": "kept"}}, "fullRefresh": True}
        with (
            patch.object(w, "collect", return_value=sample),
            patch.object(w, "source_data", return_value={"root": [message]}) as read,
            patch.object(w, "ask", return_value=json.dumps(dict(cards=[valid]))) as ask,
        ):
            rows, items, _ = w.scan(False, db, {}, "test")
        read.assert_called_once_with(False, ["root"])
        ask.assert_called_once()
        self.assertFalse(items)
        self.assertTrue(rows[wid]["pending"])
        self.assertNotIn("key", db["sessions"]["root"])
        self.assertEqual(db["sessions"]["archived"]["key"], "kept")

    def test_latest_instruction_can_identify_the_business_entities(self):
        item = dict(valid, summary="请审核商家234949和123456", kind="hand")
        got = w.validate(item, "核对234949、123456", "这两家都需要你的授权", at)
        self.assertEqual(got["kind"], "hand")
        with self.assertRaisesRegex(w.Invalid, "unknown_number"):
            w.validate(dict(item, evidence="234949及123456"), "只核对234949", "已复核", at)

    def test_mixed_quote_in_one_sentence(self):
        reply = w.excerpt("例如 wks_other 报告异常，但本工作区请确认是否启用备用方案？")
        entry = dict(
            valid, kind="hand", summary="请确认是否启用备用方案", evidence="请确认是否启用备用方案"
        )
        self.assertEqual(w.validate(entry, "排障", reply, at)["kind"], "hand")
        self.assertEqual(
            w.validate(
                dict(valid, kind="block", summary="依赖循环引用导致编译失败"), "编译", "循环引用", at
            )["kind"],
            "block",
        )

    def test_echo_and_project_decision_stay_separate(self):
        user = "回显报告，并确认本区下一步"
        reply = "请确认预算。本工作区另请确认新方案。"
        with self.assertRaisesRegex(w.Invalid, "foreign"):
            w.validate(dict(valid, kind="hand", evidence="请确认预算"), user, reply, at)
        self.assertEqual(
            w.validate(dict(valid, kind="hand", evidence="另请确认新方案"), user, reply, at)["kind"], "hand"
        )

    def test_offer_does_not_override_an_actual_fault(self):
        reply = "服务队列已满。回复我，我可以帮忙扩容。"
        items = [
            dict(valid, kind="block", summary="队列已满", evidence="服务队列已满"),
            dict(valid, kind="hand", evidence="我可以帮忙扩容"),
        ]
        with patch.object(w, "ask", return_value=json.dumps({"cards": items})):
            self.assertEqual([c["kind"] for c in w.reconcile("", reply, at, [], [])], ["block"])
        self.assertFalse(w.optional_offer("我可以现在处理，请确认是否执行", ""))

    def test_long_identifier_does_not_erase_adjacent_decision(self):
        identifier = "9" * 12
        text = "商家234949，记录号" + identifier + "，请确认继续投放或暂停"
        self.assertEqual(w.excerpt(text), "商家234949，记录号[隐藏]，请确认继续投放或暂停")
        with self.assertRaises(w.Invalid):
            w.safe(text, 80)
        self.assertEqual(w.excerpt("密码=" + identifier + "，后续文字"), "[隐藏]")
        self.assertEqual(w.short("商家234949：继续或暂停 · 待用户拍板"), "商家234949：继续或暂停")

    def test_masked_quote_is_not_published(self):
        text = "订单[隐藏]申请已送达"
        result = w.validate(dict(valid, evidence=text), "", text, at)
        self.assertNotIn("[隐藏]", str(result))
        for bad in (dict(valid, evidence="[隐藏]"), dict(valid, summary=text)):
            with self.assertRaises(w.Invalid):
                w.validate(bad, "", text, at)
