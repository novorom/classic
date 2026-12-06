# Classic Instagram Reels pilot

This workflow does not modify the existing YouTube or TikTok production path. It reads the **original** `video.mp4` and UTF-8 `instagram.txt` from the exact successful scheduled Classic run's `russian-classics-reel` artifact. It keeps original audio and uses the existing per-episode caption and hashtags. No download from YouTube, rerender, format conversion, caption generation, Stories, or added spend.

### Before activation

1. Deploy the independent artifact change that includes both files, then wait for a successful regular Classic scheduled run. The older artifacts may be missing `instagram.txt`; this pilot stops instead of making up text.
2. Connect only the approved professional (Creator or Business) Instagram accounts in the Zernio workspace, with **no card** and at most **two connected accounts total**, including any accounts on other platforms. An Instagram Login can authorize the profile directly without a Facebook Page. Do not convert an account or add billing as part of this pilot.
3. Set repository variables `CLASSIC_ZERNIO_INSTAGRAM_ACCOUNT_ID` (Zernio's 24-character ID) and `CLASSIC_INSTAGRAM_EXPECTED_HANDLE` (the separately verified Instagram handle, not the TikTok handle). Set repository secret `CLASSIC_ZERNIO_API_KEY` securely (never commit or send a key in chat). Do not enable until all values and workspace allowance are verified.
4. Trigger **Classic Instagram Reels pilot** manually from main with the successful scheduled run ID. It only inspects the downloaded files and has no access to the Zernio secret. It never uploads or posts.
5. Only when the account owner wants new scheduled videos to go live, explicitly set `CLASSIC_INSTAGRAM_PUBLISH_ENABLED` to `true`. With it unset or false the automatic job skips. Scheduled posts start with the next qualifying upstream run; old runs are not backfilled.

For live execution the publisher uses read-only /usage and /accounts checks before any upload, validates the exact ID plus independently configured username, and rejects a missing, mismatched, inactive, or unverifiably free target. Official Zernio API flow: request a presigned URL, PUT the original MP4 without the API key, then create one Instagram video post. One video is a Reel by default. The immediate result must confirm the same account and a public Instagram URL; ambiguous states require human inspection and never cause automatic retries.

To avoid duplicates the workflow serializes executions, refuses reruns of either workflow, searches Zernio for its stable external ID before transfer, and also sends a deterministic idempotency key. A previous post record (including pending or failed) blocks a second submission. Do not rerun a failed attempt to "see if it worked"; first inspect both Zernio and the intended Instagram profile.
Review any HTTP 402, 409, or unknown result; never add a card, activate a paid plan, reconnect another account or replace an existing post automatically.

### Bounds and sources

- [Official Instagram platform limits](https://docs.zernio.com/platforms/instagram): one video, caption up to 2,200 characters, MP4/MOV up to 300 MB, Reels up to 15 minutes. This pilot expects the project's portrait H.264/AAC MP4 with sound, 3 seconds to 15 minutes; it does not trim a source to fit.
- [Official Reel behavior](https://docs.zernio.com/platforms/instagram/posts): a single video becomes a Reel without setting Stories or adding catalog audio.
- [Official media transfer](https://docs.zernio.com/guides/media-uploads), [create post](https://docs.zernio.com/posts/create-post), [lookup by external ID](https://docs.zernio.com/posts/list-posts), [connected accounts](https://docs.zernio.com/accounts/list-accounts), [usage](https://docs.zernio.com/usage/get-usage), [social pricing](https://docs.zernio.com/pricing/social).

Run unit tests from repository root with `python -m unittest discover -s tests -p test_classic_instagram_reel.py`. Nothing outside GitHub or the documented posting API is used.
