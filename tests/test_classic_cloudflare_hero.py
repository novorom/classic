import base64, hashlib, json, logging
from datetime import datetime, timezone, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock,patch
import pytest
import requests
from PIL import Image,ImageDraw
from core.providers.cf_daily_lane import DailyLane
from core.providers.cloudflare_hero import CloudflareHero,approved,SIZE,private_safe_art_brief,for_episode
from core.engines.image_engine import ImageEngine

ACCOUNT='b'*32
WHEN=datetime(2026,12,25,18,0,tzinfo=timezone.utc)
def env(path,project='classic',**overrides):
    repo,branch,wf,_=DailyLane.JOBS[project]
    return dict({'CLASSIC_CF_HERO':'1','CLASSIC_CF_ACCOUNT_ID':ACCOUNT,'CLASSIC_CF_TOKEN':'fake-secret',
        'CLASSIC_CF_CONFIRMED_FREE_ACCOUNT':ACCOUNT,'CLASSIC_CF_FREE_CHECKED_UTC':'2026-12-25',
        'CF_BUDGET_ANCHOR_UTC':'2026-12-24','CF_PAIRED_BUDGET_PROTOCOL':'utc-lanes-v1',
        'CLASSIC_CF_RUN_ON_ANCHOR':'180','FOLKLORE_CF_RUN_ON_ANCHOR':'150','GITHUB_EVENT_NAME':'schedule',
        'GITHUB_JOB':'generate-and-upload','GITHUB_RUN_ATTEMPT':'1','GITHUB_RUN_NUMBER':'181' if project=='classic' else '151',
        'GITHUB_REPOSITORY':repo,'GITHUB_REF':'refs/heads/'+branch,'GITHUB_WORKFLOW_REF':repo+'/.github/workflows/'+wf+'@refs/heads/'+branch,'RUNNER_TEMP':str(path)},**overrides)
def mock_image(color='#384a56',size=SIZE):
    pic=Image.new('RGB',size,color);ImageDraw.Draw(pic).rectangle((size[0]//3,0,size[0]//2,size[1]),fill='#edc49a');return pic
def body(pic):
    b=BytesIO();pic.save(b,format='PNG');return json.dumps({'success':True,'result':{'image':base64.b64encode(b.getvalue()).decode()}}).encode()
class Resp:
    def __init__(self,status,raw):self.status_code=status;self.raw=raw
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def iter_content(self,n):yield self.raw
def opts(path,response=None,expected=''):
    p=Mock();p.is_safe_image.return_value=True;transport=Mock(return_value=response or Resp(200,body(mock_image())))
    lane=DailyLane(env(path),'classic',lambda:WHEN)
    return CloudflareHero(ACCOUNT,'SYNTHETIC_TOKEN',p,(192,336),logging.getLogger(),lane,transport,expected),transport
def test_off_and_no_live_configuration(tmp_path):
    e=env(tmp_path);assert approved(e,WHEN.date())
    for name,value in [('CLASSIC_CF_HERO','0'),('CLASSIC_CF_CONFIRMED_FREE_ACCOUNT','c'*32),
                ('CLASSIC_CF_FREE_CHECKED_UTC','2026-12-16'),('CLASSIC_CF_FREE_CHECKED_UTC','2027-01-02'),('CLASSIC_CF_TOKEN','')]:
        assert not approved(e|{name:value},WHEN.date())
    assert for_episode({},Mock(),(20,36),Mock()) is None
    with patch.object(CloudflareHero,'from_env') as f:
        assert for_episode(e,Mock(),(20,36),Mock(),external_story=True) is None
        assert for_episode(e,Mock(),(20,36),Mock(),explicit_topic=True) is None
        f.assert_not_called()
def test_normal_two_workflows_four_slots_each_utc_day(tmp_path):
    decisions=[]
    for project in ('classic','folklore'):
        e=env(tmp_path,project)
        for candidate in (int(e['GITHUB_RUN_NUMBER'])-1,int(e['GITHUB_RUN_NUMBER']),int(e['GITHUB_RUN_NUMBER'])+1):
            for _process in range(2):
                lane=DailyLane(e|{'GITHUB_RUN_NUMBER':str(candidate)},project,lambda:WHEN)
                decisions += [lane.claim(s) for s in DailyLane.JOBS[project][3]]
    assert sum(decisions)==4
@pytest.mark.parametrize('bad',[{'GITHUB_JOB':'other'},{'GITHUB_EVENT_NAME':'workflow_dispatch'},{'GITHUB_RUN_ATTEMPT':'2'},
    {'CF_PAIRED_BUDGET_PROTOCOL':''},{'GITHUB_REF':'refs/heads/another'},{'GITHUB_WORKFLOW_REF':'other'},
    {'CF_BUDGET_ANCHOR_UTC':'2026-12-17'},{'CF_BUDGET_ANCHOR_UTC':'2026-12-26'},{'CLASSIC_CF_RUN_ON_ANCHOR':'not-int'},{'RUNNER_TEMP':'relative'}])
def test_fail_closed_context(tmp_path,bad):
    assert not DailyLane(env(tmp_path)|bad,'classic',lambda:WHEN).claim('opening')
def test_midnight_and_next_day(tmp_path):
    for hour,minute in ((0,1),(23,58)):
        assert not DailyLane(env(tmp_path),'classic',lambda:WHEN.replace(hour=hour,minute=minute)).claim('opening')
    assert not DailyLane(env(tmp_path),'classic',lambda:WHEN+timedelta(days=1)).claim('opening')
    assert DailyLane(env(tmp_path,GITHUB_RUN_NUMBER='182'),'classic',lambda:WHEN+timedelta(days=1)).claim('opening')
def test_text_and_reference_private_by_default(tmp_path):
    h,t=opts(tmp_path)
    assert h.try_frame('opening','Alice PrivateName (reader@example.test), folded letter at a station').size==(192,336)
    assert h.try_frame('opening','letter') is None
    assert h.try_frame('turn','an empty station and an unopened letter').size==(192,336)
    assert h.try_frame('turn','another letter') is None and t.call_count==2
    for call in t.call_args_list:
        files=call.kwargs['files'];assert set(files)=={'prompt','width','height'}
        assert 'PrivateName' not in files['prompt'][1] and '@example' not in files['prompt'][1]
        assert files['width'][1]=='720' and files['height'][1]=='1280' and call.kwargs['allow_redirects'] is False
        assert call.args[0].endswith('/ai/run/@cf/black-forest-labs/flux-2-klein-4b')
def test_approved_current_reference_only_and_metadata_stripped(tmp_path):
    im=mock_image();im.thumbnail((270,480),Image.Resampling.LANCZOS)
    buf=BytesIO();im.save(buf,format='JPEG',quality=80,optimize=True)
    h,t=opts(tmp_path,expected=hashlib.sha256(buf.getvalue()).hexdigest())
    assert h.try_frame('opening','a crumpled letter') is not None
    assert h.try_frame('turn','the same unopened letter') is not None
    fname,data,mime=t.call_args.kwargs['files']['input_image_0']
    assert data==buf.getvalue() and mime=='image/jpeg'
    with Image.open(BytesIO(data)) as img:assert not img.getexif() and img.height<=480
def test_no_concept_no_billing_and_refusal_closes(tmp_path):
    h,t=opts(tmp_path,Resp(429,b'PRIVATE_ERROR'))
    assert h.try_frame('opening','Jane Doe private@example.test') is None and t.call_count==0
    assert h.try_frame('opening','letter') is None and h.try_frame('turn','notebook') is None and t.call_count==1
@pytest.mark.parametrize('r',[Resp(403,b'x'),Resp(503,b'x'),Resp(302,b'x'),Resp(200,b'bad JSON'),Resp(200,b'{"result":{}}'),
                    Resp(200,body(mock_image(size=(8,8))))])
def test_refusal_invalid_reply_no_retry(tmp_path,r):
    h,t=opts(tmp_path,r);assert h.try_frame('opening','letter') is None;assert h.try_frame('turn','train') is None;assert t.call_count==1
def test_screening_failure_before_reference_and_no_log_secrets(tmp_path,caplog):
    h,t=opts(tmp_path);h.local.is_safe_image.return_value=False
    assert h.try_frame('opening','window') is None and h._reference is None and h.try_frame('turn','key') is None
    assert t.call_count==1
    assert 'SYNTHETIC_TOKEN' not in caplog.text and ACCOUNT not in caplog.text
def test_uri_only_and_timeout_are_not_retried(tmp_path):
    h,t=opts(tmp_path);t.side_effect=requests.Timeout('SENSITIVE URL')
    assert h.try_frame('opening','letter') is None and h.try_frame('turn','ring') is None and t.call_count==1
def test_duplicate_hero_falls_back_to_local_and_cover_not_touched(tmp_path):
    e=ImageEngine.__new__(ImageEngine); e.config=Mock();e.config.video.size=(192,336);e.image_dir=tmp_path;e.logger=Mock()
    e.hero_provider=Mock();ref=mock_image(size=(192,336));e.hero_provider.try_frame.return_value=ref
    p=tmp_path/'opening.jpg';ref.save(p,format='JPEG',quality=95,optimize=True)
    e.provider=Mock();e.provider.generate_image.side_effect=lambda prompt,path: (mock_image('#505f99',(192,336)).save(path),path)[1]
    out=tmp_path/'turn.jpg';assert e._checked_hero_or_local('turn','letter','original local prompt',out,[p])==out
    e._require_distinct([p,out]);e.hero_provider.disable.assert_called_once();e.provider.generate_image.assert_called_once_with('original local prompt',out)
    e.hero_provider.reset_mock()
    assert e._checked_hero_or_local(None,'letter','interior',tmp_path/'inside.jpg',[])==tmp_path/'inside.jpg'
    e.hero_provider.try_frame.assert_not_called()

def test_actual_classic_scene_entry_chooses_hook_and_middle_not_book(tmp_path):
    from types import SimpleNamespace
    e=ImageEngine.__new__(ImageEngine); e.config=Mock();e.config.video.size=(192,336);e.image_dir=tmp_path;e.logger=Mock()
    e.hero_provider=Mock(); e.hero_provider.try_frame.return_value=None
    counter=[0]
    def local(prompt,path):
        counter[0]+=1
        mock_image((20+counter[0]*12,48,74),(192,336)).save(path)
        return path
    e.provider=Mock();e.provider.generate_image.side_effect=local
    story=SimpleNamespace(topic='A literary work',scenes=[SimpleNamespace(index=i,image_prompt=f'a letter inside a room {i}') for i in range(1,9)])
    out=e.generate_scene_images(story)
    assert len(out)==9 and counter[0]==9
    calls=e.hero_provider.try_frame.call_args_list
    assert [(c.args[0],c.args[1]) for c in calls]==[('opening',story.scenes[0].image_prompt),('turn',story.scenes[4].image_prompt)]
    e.hero_provider.reset_mock()
    story.book_credits=lambda: ('Libro','Autor')
    e._overlay_book_credits=lambda raw,output,work,author:raw
    assert e.generate_final_book_image(story).is_file();e.hero_provider.try_frame.assert_not_called()

def test_racing_process_claims_never_exceed_one_per_slot(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    e=env(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda i:DailyLane(e,'classic',lambda:WHEN).claim('opening'),range(24)))
    assert sum(results)==1
def test_invalid_reference_digest_never_transmitted(tmp_path):
    h,t=opts(tmp_path,expected='0'*64)
    assert h.try_frame('opening','paper') is not None and h._reference is None
    h.try_frame('turn','coin');assert 'input_image_0' not in t.call_args.kwargs['files']
