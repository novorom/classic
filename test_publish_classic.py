import copy
from unittest.mock import Mock
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import publish_classic as p

NOW = datetime(2026, 12, 14, 20, tzinfo=timezone.utc)
CUT = NOW - timedelta(hours=5)
EVENT = {"action":"completed", "workflow_run":{
    "event":"schedule", "run_attempt":1, "conclusion":"success", "head_sha":"a"*40, "id":123,
    "head_repository":{"full_name":p.REPO}, "head_branch":"main", "path":p.WORKFLOW,
    "created_at":(NOW-timedelta(hours=1)).isoformat()}}
GOOD = [{"is_bot":True,"username":p.BOT,"id":2},
        {"id":p.CHAT,"type":"supergroup","username":p.CHAT_NAME,"permissions":{"can_send_videos":True}},
        {"status":"member","user":{"id":2}}]


class Tests(unittest.TestCase):
    def test_source_pinned_valid(self):
        self.assertEqual(p.source(EVENT, "main", CUT, NOW)["id"], 123)

    def test_refuse_wrong_manual_old_or_rerun_source(self):
        for key, value in [("event","workflow_dispatch"), ("run_attempt",2),
                           ("head_branch","different"), ("path","else.yml"),
                           ("created_at",(CUT-timedelta(seconds=1)).isoformat()),
                           ("head_repository",{"full_name":"another/repo"}),
                           ("conclusion","failure")]:
            with self.subTest(key=key):
                event = copy.deepcopy(EVENT)
                event["workflow_run"][key] = value
                with self.assertRaises(p.Stopped):
                    p.source(event, "main", CUT, NOW)

    def test_nonposting_auth_gate(self):
        for wrong in ("identity", "chat", "permission"):
            with self.subTest(wrong=wrong):
                response = copy.deepcopy(GOOD)
                if wrong == "identity":
                    response[0]["username"] = "stranger_bot"
                if wrong == "chat":
                    response[1]["id"] = 42
                if wrong == "permission":
                    response[1]["permissions"]["can_send_videos"] = False
                with patch.object(p,"telegram",side_effect=response) as api:
                    with self.assertRaises(p.Stopped):
                        p.preflight("1:dummy")
                    self.assertNotIn("sendVideo",[i.args[1] for i in api.call_args_list])

    def test_persistent_marker_and_no_retry_on_uncertain_send(self):
        vid = Mock()
        vid.is_file.return_value = True
        vid.is_symlink.return_value = False
        vid.stat.return_value.st_size = 28
        vid.read_bytes.return_value = b"0000ftyp" + b"0"*20
        seen={}
        def ledger(gh, key, sha):
            if key in seen:
                return False
            seen[key] = sha
            return True
        with patch.object(p,"preflight"), patch.object(p,"claim",side_effect=ledger), \
             patch.object(p,"send",side_effect=p.Stopped("unknown outcome")) as send:
            run = EVENT["workflow_run"]
            with self.assertRaises(p.Stopped):
                p.deliver(run,"2:dummy","dummy",vid,"llJbiq5Jxy8")
            self.assertIn("already claimed",p.deliver(run,"2:dummy","dummy",vid,"llJbiq5Jxy8"))
            self.assertIn("already claimed",p.deliver(dict(run,id=456),"2:dummy","dummy",vid,"llJbiq5Jxy8"))
            self.assertEqual(send.call_count,1)

    def test_ledger_unavailable_blocks_post(self):
        vid = Mock()
        vid.is_file.return_value = True
        vid.is_symlink.return_value = False
        vid.stat.return_value.st_size = 28
        vid.read_bytes.return_value = b"0000ftyp" + b"0"*20
        with patch.object(p,"preflight"), patch.object(p,"claim",side_effect=p.Stopped("ledger")), \
             patch.object(p,"send") as send:
            with self.assertRaises(p.Stopped):
                p.deliver(EVENT["workflow_run"],"2:dummy","dummy",vid,"llJbiq5Jxy8")
            send.assert_not_called()

    def test_expected_telegram_receipt_only(self):
        with patch.object(p,"telegram",return_value={"chat":{"id":p.CHAT},"video":{"file_id":"x"},"message_id":37}) as api:
            self.assertEqual(p.send("2:dummy",b"x","caption"),"https://t.me/klassika_roman/37")
            self.assertIn(str(p.CHAT).encode(),api.call_args.kwargs["body"])
        with patch.object(p,"telegram",return_value={"chat":{"id":2},"video":{"file_id":"x"},"message_id":37}):
            with self.assertRaises(p.Stopped):
                p.send("2:dummy",b"x","caption")

if __name__ == "__main__":
    unittest.main()
