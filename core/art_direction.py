"""Read-only editorial frame compositor: fixed captions over a deliberately moving still."""
from dataclasses import dataclass
from PIL import Image, ImageDraw


@dataclass
class Page:
    # Render only the small caption plate, not a second full-frame RGBA surface.
    plate: Image.Image
    xy: tuple
    lines: tuple
    weight: int


def shot_move(index,last):
    # Start tight, orient, hold on a discovery, release; don't animate the final book typography.
    if index==last: return 1.,1.,.5,.5
    if index==0: return 1.09,1.02,.50,.40
    if index==1: return 1.025,1.015,.48,.42
    if index==last-1: return 1.025,1.025,.50,.46
    return ((1.025,1.065,.46,.43),(1.055,1.02,.54,.42),(1.018,1.018,.50,.46))[(index-2)%3]


def caption_pages(text,size,font_for_size):
    w,h=size;words=text.split()
    if not words:return []
    max_w=max(36,round(w*.73));font_size=max(14,round(w*.057))
    # Preserve all words, including long names, without spilling into platform chrome.
    while font_size>10:
        font=font_for_size(font_size)
        if all(font.getlength(token)<=max_w for token in words):break
        font_size-=1
    font=font_for_size(font_size)
    # Exceptional single long token: break on glyph boundaries rather than cut it.
    tokens=[]
    for word in words:
        line=""
        for char in word:
            if line and font.getlength(line+char)>max_w:tokens.append(line);line=""
            line+=char
        if line:tokens.append(line)
    def wrap(seq):
        lines=[];line=""
        for token in seq:
            nxt=(line+" "+token).strip()
            if line and font.getlength(nxt)>max_w:lines.append(line);line=token
            else:line=nxt
        if line:lines.append(line)
        return tuple(lines)
    pages=[];pad_x=max(3,round(w*.017));pad_y=max(3,round(h*.005));line_h=round(font_size*1.25)
    # Keep a preposition/article and its complement on the same caption page.
    sticky={"a","al","ante","como","con","contra","de","del","desde","durante","el","en","entre","hacia","hasta","la","las","los","o","para","por","que","sin","sobre","su","sus","tras","un","una","unos","unas","y"}
    while tokens:
        count=1
        while count<len(tokens) and len(wrap(tokens[:count+1]))<=2:count+=1
        if count<len(tokens):
            while count>1 and tokens[count-1].casefold().strip("¿¡") in sticky:count-=1
            for cut in range(count,max(1,int(.65*count)),-1):
                if tokens[cut-1].endswith((".",",",";",":","!","?")):count=cut;break
        chunk=wrap(tokens[:count]);tokens=tokens[count:]
        pw=round(max(font.getlength(s) for s in chunk))+2*pad_x+4
        ph=line_h*len(chunk)+2*pad_y+2;xy=(round(w*.085),round(h*.785)-ph)
        plate=Image.new("RGBA",(pw,ph),(0,0,0,0));draw=ImageDraw.Draw(plate)
        draw.rounded_rectangle((0,0,pw-1,ph-1),radius=max(3,round(w*.012)),fill=(12,15,20,190))
        for i,s in enumerate(chunk):
            draw.text((pad_x,pad_y+line_h*(i+.50)),s,font=font,anchor="lm",fill=(254,250,242,255),
                      stroke_width=max(1,round(w/800)),stroke_fill=(25,25,25,255))
        pages.append(Page(plate,xy,chunk,max(1,sum(len(s) for s in chunk))))
    return pages


def active_page(pages,t,voice_end):
    if not pages or not 0<=t<voice_end:return None
    pos=t/voice_end*sum(p.weight for p in pages);c=0
    for p in pages:
        c+=p.weight
        if pos<c:return p
    return pages[-1]


def art_frame(image,pages,index,last,t,duration,voice_end):
    w,h=image.size;start,end,cx,cy=shot_move(index,last)
    u=min(1.,max(0.,t/max(.001,duration)));ease=u*u*(3-2*u);z=start+(end-start)*ease
    sw,sh=w/z,h/z;left=(w-sw)*cx;top=(h-sh)*cy
    # Inverse crop: one resample; captions are pasted afterwards and never drift with the shot.
    frame=image.copy() if abs(z-1.)<1e-8 else image.transform((w,h),Image.Transform.EXTENT,
                         (left,top,left+sw,top+sh),resample=Image.Resampling.BICUBIC)
    page=active_page(pages,t,voice_end)
    if page is not None:frame.paste(page.plate,page.xy,page.plate)
    return frame
