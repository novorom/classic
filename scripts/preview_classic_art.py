"""Static QA sheet from your EXISTING unlettered vertical artwork. No model/API/media encoder."""
import argparse,logging
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps
from core.config import ProjectConfig
from core.engines.subtitle_engine import SubtitleEngine, _grade_illustration
from core.art_direction import art_frame,caption_pages

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image",required=True,type=Path);parser.add_argument("--text",required=True)
    parser.add_argument("--speech-end",type=float,required=True);parser.add_argument("--duration",type=float,required=True)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--index",type=int,default=0);parser.add_argument("--last",type=int,default=9)
    args=parser.parse_args()
    if not 0<args.speech_end<=args.duration:parser.error("Use positive durations; speech cannot exceed the shot")
    if args.image.resolve()==args.output.resolve() or args.output.exists():parser.error("Choose a new output file")
    cfg=ProjectConfig.load("settings.yaml",load_env=False);cfg.video.width=360;cfg.video.height=640
    with Image.open(args.image) as image:source=ImageOps.fit(image.convert("RGB"),(360,640),method=Image.Resampling.LANCZOS)
    bg=source if args.index==args.last else _grade_illustration(source)
    pages=caption_pages(args.text,bg.size,SubtitleEngine(cfg,logging.getLogger("classic-art-preview"))._font)
    times=(0.0,0.55*args.speech_end,max(0.,args.speech_end-.03),max(0.,args.duration-.02))
    board=Image.new("RGB",(4*270,508),"#19202a");draw=ImageDraw.Draw(board)
    for i,t in enumerate(times):
        frame=art_frame(bg,pages,args.index,args.last,t,args.duration,args.speech_end)
        board.paste(frame.resize((270,480),Image.Resampling.LANCZOS),(270*i,0))
        draw.text((270*i+8,488),f"{t:.2f} s",fill="white")
    board.save(args.output);print("Saved a four-frame QA sheet. No audio, video, upload, or generation calls.")
if __name__=="__main__":main()
