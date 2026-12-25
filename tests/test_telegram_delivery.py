import contextlib, io, os, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
import requests
import telegram_notifier as n

TOKEN="1234:NOT_A_REAL_SECRET"; CHAT="-999888777"; BODY="do-not-print-this-response"

def response(status=200,ok=True,mid=101,desc=""):
    r=Mock(status_code=status)
    r.json.return_value={"ok":ok,"result":{"message_id":mid},"description":desc}
    return r

class DeliveryTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{n.TOKEN_ENV:TOKEN,n.CHAT_ENV:CHAT,"GITHUB_RUN_ATTEMPT":"1"},clear=True)
        env.start(); self.addCleanup(env.stop)
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.video=self.root/"video.mp4"; self.video.write_bytes(b"fixture, not a video")
        p=patch("telegram_notifier.requests.post");self.post=p.start();self.addCleanup(p.stop)
        self.post.return_value=response()
        # Guard independent of the requests mock: no live transport in this test suite.
        s=patch("socket.socket.connect",side_effect=AssertionError("network forbidden"));s.start();self.addCleanup(s.stop)
    def invoke(self,caption,parts):
        out=io.StringIO()
        with contextlib.redirect_stdout(out): ok=n.deliver(self.video,caption,parts)
        log=out.getvalue()
        for bad in (TOKEN,CHAT,BODY,"https://api.telegram.org"):self.assertNotIn(bad,log)
        for call in self.post.call_args_list:
            self.assertEqual(call.kwargs["allow_redirects"],False)
            self.assertEqual(call.kwargs["timeout"],n.TIMEOUT)
            for attr in ("json","data"):
                self.assertNotIn("parse_mode",call.kwargs.get(attr,{}))
        return ok,log
    def methods(self):
        return [call.args[0].rsplit("/",1)[1] for call in self.post.call_args_list]
    def test_short_plaintext(self):
        caption,parts=n.plan('A&B','<b>literal</b>','"<img>"','#пример');self.assertFalse(parts)
        self.assertIn('<b>literal</b>',caption)
        ok,_=self.invoke(caption,parts);self.assertTrue(ok)
        self.assertEqual(self.methods(),["sendVideo"])
        self.assertEqual(self.post.call_args.kwargs["data"]["caption"],caption)
    def test_boundary_caption_1024(self):
        base=n.plan("","","","")[0];fill="x"*(1024-n.utf16_units(base))
        caption,parts=n.plan("",fill,"","");self.assertEqual(n.utf16_units(caption),1024);self.assertFalse(parts)
        self.assertTrue(n.plan("",fill+"a","","")[1])
    def test_long_emoji_full_delivery(self):
        tik="⭐✨"+"🧑‍🎨"*1800; ig="& <literal> 😁 "*1000
        cap,parts=n.plan("á",tik,ig,"#dos");self.assertGreater(len(parts),2)
        self.assertLessEqual(n.utf16_units(cap),1024)
        reconstructed="".join(p.removeprefix(n.FOLLOWUP_HEADER) for p in parts)
        self.assertIn(tik,reconstructed);self.assertIn(ig,reconstructed)
        for p in parts:
            self.assertLessEqual(n.utf16_units(p),4096);p.encode("utf-16-le")
            self.assertFalse(p.endswith("\u200d"));self.assertFalse(p.removeprefix(n.FOLLOWUP_HEADER).startswith("\u200d"))
        ok,_=self.invoke(cap,parts);self.assertTrue(ok)
        self.assertEqual(self.methods(),["sendVideo"]+["sendMessage"]*len(parts))
        self.assertEqual([x.kwargs["json"]["text"] for x in self.post.call_args_list[1:]],parts)
    def test_403_no_followup(self):
        self.post.return_value=response(403,False,desc="Forbidden: bot was blocked by the user "+BODY+TOKEN)
        ok,log=self.invoke("caption",["one","two"]);self.assertFalse(ok);self.assertIn("403",log);self.assertIn("blocked",log)
        self.assertEqual(self.methods(),["sendVideo"])
    def test_timeout_unknown_do_not_retry(self):
        self.post.side_effect=requests.exceptions.Timeout("https://api.telegram.org/bot"+TOKEN+"/sendVideo")
        ok,log=self.invoke("caption",["one"]);self.assertFalse(ok);self.assertIn("unknown",log);self.assertEqual(self.methods(),["sendVideo"])
    def test_connection_error_redaction(self):
        self.post.side_effect=requests.exceptions.ConnectionError(BODY+TOKEN)
        ok,log=self.invoke("caption",["one"]);self.assertFalse(ok);self.assertIn("transport failure",log);self.assertEqual(len(self.methods()),1)
    def test_no_receipt_no_followup(self):
        self.post.return_value=response(mid=0);ok,log=self.invoke("caption",["one"]);self.assertFalse(ok)
        self.assertIn("no usable receipt",log);self.assertEqual(len(self.methods()),1)
    def test_partial_never_resends_video(self):
        self.post.side_effect=[response(),response(mid=102),requests.exceptions.Timeout(BODY+TOKEN)]
        ok,log=self.invoke("caption",["one","two","three"]);self.assertFalse(ok);self.assertIn("PARTIAL",log);self.assertIn("1/3",log)
        self.assertEqual(self.methods(),["sendVideo","sendMessage","sendMessage"])
    def test_main_path_and_rerun(self):
        (self.root/"tiktok.txt").write_text("🐦"*700)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(n.main(self.root),0)
            os.environ["GITHUB_RUN_ATTEMPT"]="2";self.assertEqual(n.main(self.root),1)
        self.assertEqual(self.methods(),["sendVideo","sendMessage"])
    def test_429_and_redirect(self):
        for status in (429,302,500):
            with self.subTest(status=status):
                self.post.reset_mock();self.post.return_value=response(status,False,desc=BODY+CHAT)
                ok,log=self.invoke("caption",["one"]);self.assertFalse(ok);self.assertIn(str(status),log)
                self.assertEqual(self.methods(),["sendVideo"])
    def test_missing_secret(self):
        os.environ.pop(n.TOKEN_ENV)
        ok,_=self.invoke("caption",["one"]);self.assertFalse(ok);self.post.assert_not_called()
    def test_whitespace_and_non_bmp_roundtrip(self):
        for data in ("🍀"*8000," "*6000+"end","🌊\n"*4096):
            parts=list(n.split_text(data,4020));self.assertEqual("".join(parts),data)
            self.assertTrue(all(0<n.utf16_units(t)<=4020 for t in parts))
if __name__=="__main__":unittest.main()
