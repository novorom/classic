"""Offline packaging preview: python -m scripts.preview_classic_copy path/to/authorized-story.json"""
import argparse,json
from pathlib import Path
from core.engines.publishing_engine import _discovery_caption,_youtube_metadata
from core.creative_trial import prepare_trial,TrialReview
from core.models.story import Story

def preview(story):
    try:
        prepare_trial(story.model_copy(deep=True))
        gate="pass"
    except TrialReview as exc:
        gate="review: "+str(exc)
    return {"editorial_gate_for_new_script":gate, "youtube":_youtube_metadata(story),
            "instagram":_discovery_caption(story,tiktok=False),"tiktok":_discovery_caption(story,tiktok=True)}
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("story",type=Path)
    args=parser.parse_args()
    if args.story.stat().st_size>100_000:parser.error("Use a single story JSON, at most 100 KB")
    story=Story.model_validate_json(args.story.read_text(encoding="utf-8"))
    print(json.dumps(preview(story),ensure_ascii=False,indent=2))
if __name__=="__main__":main()
