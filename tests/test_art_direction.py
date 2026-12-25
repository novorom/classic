from PIL import Image,ImageFont,ImageChops
from core.art_direction import caption_pages,active_page,art_frame,shot_move

def font(size):
    return ImageFont.truetype("DejaVuSans-Bold.ttf",size)

def test_fixed_plate_and_safe_region():
    size=(360,640);text="La carta sigue en su bolsillo y nadie sabe por qué la guarda."
    pages=caption_pages(text,size,font)
    assert ' '.join(s for p in pages for s in p.lines)==text
    for p in pages:
        x,y=p.xy;w,h=p.plate.size
        assert len(p.lines)<=2 and x>=size[0]*.08 and x+w<=size[0]*.88 and y+h<=size[1]*.79
    bg=Image.new("RGB",size,"#243c48")
    a=art_frame(bg,pages,0,9,.01,4,3);b=art_frame(bg,pages,0,9,.02,4,3)
    assert ImageChops.difference(a,b).getbbox() is None
    end=art_frame(bg,pages,0,9,3.8,4,3)
    assert ImageChops.difference(b,end).getbbox() is not None
    assert active_page(pages,3,3) is None and active_page(pages,.001,3) is pages[0]
    assert active_page(pages,2.999,3) is pages[-1]
def test_book_lock_and_no_loss():
    im=Image.new('RGB',(90,160),'#777a34')
    assert shot_move(9,9)[:2]==(1.,1.)
    assert art_frame(im,[],9,9,8,10,5).tobytes()==im.tobytes()
    text="pneumonoultramicroscopicsilicovolcanoconiosis"
    pages=caption_pages(text,(120,210),font)
    assert ''.join(s.replace(' ','') for p in pages for s in p.lines)==text
def test_new_frame_path_uses_unlettered_source_and_no_media_render(tmp_path,monkeypatch):
    from core.engines.video_engine import VideoEngine
    from core.engines.camera_engine import CameraEngine
    from core.config import ProjectConfig
    from types import SimpleNamespace
    import sys,logging,numpy as np
    cfg=ProjectConfig(root=tmp_path);cfg.video.width=180;cfg.video.height=320
    p=tmp_path/'raw.png';Image.new('RGB',(180,320),'#294656').save(p)
    class Clip:
        def __init__(self,frame_function,duration):self.f=frame_function;self.d=duration
        def with_fps(self,fps):return self
    monkeypatch.setitem(sys.modules,'moviepy',SimpleNamespace(VideoClip=Clip))
    eng=VideoEngine(cfg,CameraEngine(),logging.getLogger('test'))
    asset=SimpleNamespace(index=9,image_path=p,subtitle_image_path=tmp_path/'missing-burned.png',text='Una carta cambia de manos.')
    clip=eng._directed_clip(asset,9,2,4)
    assert clip.d==4 and not np.array_equal(clip.f(.3),clip.f(3))
