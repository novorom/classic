import importlib.util
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("classic_instagram_reel.py")
if not SCRIPT.is_file():  # In the repository this test lives in tests/.
    SCRIPT = Path(__file__).parents[1] / "scripts" / SCRIPT.name
spec = importlib.util.spec_from_file_location("classic_instagram_reel", SCRIPT)
reel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reel)

ACCOUNT = "0123456789abcdef01234567"
HANDLE = "classic_test"
MEDIA = "https://media.zernio.com/temp/example.mp4"
STORAGE = "https://media-test.r2.cloudflarestorage.com/temp/example.mp4?signature=test"
CAPTION = "Corazón de perro, de Mijaíl Bulgákov\n\n#Bulgakov #LiteraturaRusa"
RUN = {
    "id": 123, "path": reel.SOURCE, "head_branch": "main",
    "head_repository": {"full_name": reel.REPO}, "repository": {"full_name": reel.REPO},
    "event": "schedule", "status": "completed", "conclusion": "success", "run_attempt": 1,
}


class MockAPI:
    def __init__(self, *, account=None, posts=None, count=2, returned_account=ACCOUNT):
        self.calls = []
        self.account = account or {
            "_id": ACCOUNT, "platform": "instagram", "isActive": True, "username": HANDLE,
        }
        self.posts = posts or []
        self.count = count
        self.returned_account = returned_account

    def request(self, method, path, body=None, headers=None):
        self.calls.append((method, path, body, headers))
        if path.startswith("/accounts?search="):
            return {"accounts": [self.account]}
        if path.startswith("/posts?externalId="):
            return {"posts": self.posts}
        if path == "/media/presign":
            return {"uploadUrl": STORAGE, "publicUrl": MEDIA}
        if path == "/posts":
            return {"post": {"platforms": [{
                "platform": "instagram", "accountId": {"_id": self.returned_account},
                "status": "published", "platformPostUrl": "https://www.instagram.com/reel/TEST_ID/",
            }]}}
        raise AssertionError(f"Unexpected path: {path}")

    def put(self, url, video):
        self.calls.append(("PUT", url, video, None))


class ReelTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video = self.root / "video.mp4"
        self.video.write_bytes(b"fixture original MP4 bytes")
        (self.root / "instagram.txt").write_text(CAPTION + "\n", encoding="utf-8")

    def test_waits_for_delayed_permalink_using_only_reads(self):
        post_id = "1" * 24
        pending = {"platform": "instagram", "accountId": ACCOUNT, "status": "publishing"}
        released = pending | {"status": "published", "platformPostUrl": "https://www.instagram.com/reel/Ab12_/"}
        started = {"post": {"_id": post_id, "status": "publishing", "platforms": [pending]}}
        live = {"post": {"_id": post_id, "status": "published", "platforms": [released]}}
        calls = []
        def read(path):
            calls.append(path)
            return live if len(calls) == 2 else started
        with patch.object(reel.time, "sleep"):
            self.assertEqual(reel.confirm_reel(read, started, ACCOUNT), released["platformPostUrl"])
        self.assertEqual(calls, ["/posts/" + post_id] * 2)

    def test_bounded_wait_and_wrong_post_id(self):
        post_id = "1" * 24
        pending = {"post": {"_id": post_id, "status": "publishing",
                            "platforms": [{"platform": "instagram", "accountId": ACCOUNT, "status": "publishing"}]}}
        with patch.object(reel.time, "sleep") as sleep:
            with self.assertRaisesRegex(ValueError, "still unconfirmed"):
                reel.confirm_reel(lambda _: pending, pending, ACCOUNT)
            self.assertEqual(sleep.call_count, 5)
            with self.assertRaisesRegex(ValueError, "post ID did not match"):
                reel.confirm_reel(lambda _: {"post": pending["post"] | {"_id": "2" * 24}}, pending, ACCOUNT)

    def test_terminal_failure_does_not_poll(self):
        response = {"post": {"_id": "1" * 24, "status": "failed",
                             "platforms": [{"platform": "instagram", "accountId": ACCOUNT, "status": "failed"}]}}
        def never_read(_):
            self.fail("A terminal failure must not poll")
        with self.assertRaisesRegex(ValueError, "publication failed"):
            reel.confirm_reel(never_read, response, ACCOUNT)

    def test_validate_only_exact_successful_first_scheduled_run(self):
        reel.validate_run(RUN, "123")
        for overrides in (
            {"run_attempt": 2}, {"conclusion": "failure"}, {"event": "workflow_dispatch"},
            {"head_branch": "other"}, {"path": "different.yml"}, {"id": 321},
            {"head_repository": {"full_name": "fork/classic"}},
        ):
            with self.subTest(**overrides), self.assertRaises(ValueError):
                reel.validate_run(RUN | overrides, "123")

    def test_extra_run_requires_explicit_opt_in_title_and_first_attempt(self):
        extra = RUN | {
            "event": "workflow_dispatch",
            "display_title": "Classic extra episode (YouTube, TikTok, Instagram)",
        }
        reel.validate_run(extra, "123")
        for overrides in ({"run_attempt": 2}, {"head_branch": "experiment"},
                          {"display_title": "Daily Russian Classics Reel"},
                          {"event": "push"}, {"conclusion": "cancelled"}):
            with self.subTest(**overrides), self.assertRaises(ValueError):
                reel.validate_run(extra | overrides, "123")

    def test_manual_dry_run_reads_original_files_never_creates_client(self):
        with patch.object(reel, "ffprobe") as probe, patch.object(reel, "Zernio") as api:
            with patch("sys.argv", ["reel", "--run-id", "123", "--artifact", str(self.root)]):
                reel.main()
            probe.assert_called_once_with(self.video)
            api.assert_not_called()

    def test_one_reel_uses_original_unchanged_video_caption_and_exact_account(self):
        api = MockAPI()
        result = reel.publish(api, self.video, CAPTION, "123", ACCOUNT, "@" + HANDLE.upper())
        self.assertIn("Published Reel", result)
        self.assertEqual([x[0] for x in api.calls], ["GET", "GET", "POST", "PUT", "POST"])
        self.assertEqual(api.calls[2][2]["size"], self.video.stat().st_size)
        self.assertEqual(api.calls[3][2].read_bytes(), self.video.read_bytes())
        payload, headers = api.calls[-1][2:]
        self.assertEqual(payload["platforms"], [{"platform": "instagram", "accountId": ACCOUNT, "platformSpecificData": {"isAiGenerated": True}}])
        self.assertEqual(payload["content"], CAPTION)
        self.assertEqual(payload["mediaItems"], [{"url": MEDIA, "type": "video"}])
        self.assertTrue(payload["publishNow"])
        self.assertEqual(payload["externalId"], f"{reel.REPO}:instagram:123:{ACCOUNT}")
        self.assertRegex(headers["Idempotency-Key"], r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")

    def test_deduplication_blocks_second_mutation(self):
        api = MockAPI(posts=[{"_id": "existing"}])
        self.assertIn("No retry", reel.publish(api, self.video, CAPTION, "123", ACCOUNT, HANDLE))
        self.assertTrue(all(call[0] == "GET" for call in api.calls))

    def test_wrong_identity_blocks_even_upload(self):
        for api in (
            MockAPI(account={"_id": ACCOUNT, "platform": "instagram", "username": "different", "isActive": True}),
            MockAPI(account={"_id": ACCOUNT, "platform": "tiktok", "username": HANDLE, "isActive": True}),
        ):
            with self.subTest(account=api.account, count=api.count), self.assertRaises(ValueError):
                reel.publish(api, self.video, CAPTION, "123", ACCOUNT, HANDLE)
            self.assertTrue(all(call[0] == "GET" for call in api.calls))

    def test_wrong_confirmation_does_not_retry(self):
        api = MockAPI(returned_account="deadbeef")
        with self.assertRaisesRegex(ValueError, "do not retry"):
            reel.publish(api, self.video, CAPTION, "123", ACCOUNT, HANDLE)
        self.assertEqual(sum(call[:2] == ("POST", "/posts") for call in api.calls), 1)

    def test_put_never_sends_bearer_token_to_storage(self):
        api = reel.Zernio("not-a-real-secret")
        with patch.object(api.opener, "open") as opener:
            opener.return_value.__enter__.return_value.status = 200
            api.put(STORAGE, self.video)
            request = opener.call_args.args[0]
            self.assertEqual(request.method, "PUT")
            self.assertFalse(request.has_header("Authorization"))
            self.assertEqual(request.get_header("Content-type"), "video/mp4")
            with self.assertRaises(ValueError):
                api.put("https://r2.cloudflarestorage.com.evil.example/a.mp4", self.video)
            self.assertEqual(opener.call_count, 1)

    def test_missing_caption_fails_without_preview_or_network(self):
        (self.root / "instagram.txt").unlink()
        with patch.object(reel, "Zernio") as api:
            with patch("sys.argv", ["reel", "--run-id", "123", "--artifact", str(self.root)]):
                with self.assertRaises(ValueError):
                    reel.main()
            api.assert_not_called()

    def test_seo_caption_required_before_preview_or_network(self):
        for caption, error in (
            ("Corazón de perro, de Mijaíl Bulgákov", "one to five hashtags"),
            ("Corazón de perro #Uno #Dos #Tres #Cuatro #Cinco #Seis", "one to five hashtags"),
            ("#Bulgakov #LiteraturaRusa", "include a description"),
            ("... 🎬 #Bulgakov", "include a description"),
        ):
            with self.subTest(caption=caption), patch.object(reel, "ffprobe") as probe, patch.object(reel, "Zernio") as api:
                (self.root / "instagram.txt").write_text(caption, encoding="utf-8")
                with patch("sys.argv", ["reel", "--run-id", "123", "--artifact", str(self.root), "--publish"]):
                    with self.assertRaisesRegex(ValueError, error):
                        reel.main()
                probe.assert_not_called()
                api.assert_not_called()

    def test_caption_with_five_unicode_hashtags_preserves_descriptive_text(self):
        caption = "Corazón de perro, de Mijaíl Bulgákov.\n\n#Bulgákov #LiteraturaRusa #MicroReseña #Cuentos #Clásicos"
        (self.root / "instagram.txt").write_text(caption, encoding="utf-8")
        with patch.object(reel, "ffprobe"):
            self.assertEqual(reel.inspect(self.root), (self.video, caption))

    def test_live_cli_checks_trusted_event_before_creating_client(self):
        event = self.root / "event.json"
        event.write_text(json.dumps({"workflow_run": RUN | {"event": "workflow_dispatch"}}), encoding="utf-8")
        env = {
            "CLASSIC_INSTAGRAM_PUBLISH_ENABLED": "true", "GITHUB_REPOSITORY": reel.REPO,
            "GITHUB_EVENT_NAME": "workflow_run", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_EVENT_PATH": str(event), "CLASSIC_ZERNIO_API_KEY": "mock",
        }
        with patch.dict(os.environ, env), patch.object(reel, "ffprobe"), patch.object(reel, "Zernio") as api:
            with patch("sys.argv", ["reel", "--run-id", "123", "--artifact", str(self.root), "--publish"]):
                with self.assertRaises(ValueError):
                    reel.main()
            api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
