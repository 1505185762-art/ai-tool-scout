"""Optional MCP stdio bridge. pip install mcp in the chosen environment first."""
import os, json, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from mcp.server.fastmcp import FastMCP
from video_pipeline import route, prepare, save, load, render, collect
from quick_scout import route_all, public_collect, merge_packs, compare, current_summary, history_read, remember, import_browser

root_env=os.environ.get("VIDEO_SCOUT_WORKDIR")
if not root_env:
    raise RuntimeError("Set VIDEO_SCOUT_WORKDIR to an authorized working directory")
ROOT=Path(root_env).resolve()
if not ROOT.is_dir():
    raise RuntimeError("VIDEO_SCOUT_WORKDIR must exist")
def scoped(name):
    p=(ROOT/name).resolve()
    if not p.is_relative_to(ROOT):
        raise ValueError("Path falls outside VIDEO_SCOUT_WORKDIR")
    return p
mcp=FastMCP("video-scout")
@mcp.tool()
def detect_video_platform(share_text: str)->list:
    """Recognize supported video links in share text. No network request."""
    return route_all(share_text)
@mcp.tool()
def prepare_video_evidence(source: str, comments: list[str], output: str, transcript: str="", description: str="", max_comments: int=18, visual_notes: str="", aliases: str="")->dict:
    """Process authorized local subtitle and comment files. Returns coverage and statistics; does not call AI."""
    answer=prepare(source,[scoped(x) for x in comments],scoped(transcript) if transcript else None,scoped(description) if description else None,max(0,min(200,max_comments)),visual_notes=scoped(visual_notes) if visual_notes else None,aliases=scoped(aliases) if aliases else None)
    target=scoped(output)
    save(target,answer)
    return {"file":str(target.relative_to(ROOT)),"coverage":answer["coverage"],"stats":answer["stats"]}
@mcp.tool()
def read_video_evidence(evidence: str, section: str, offset: int=0, limit: int=20)->dict:
    """Read a bounded section: transcript, selected_comments, resources, coverage, stats or source."""
    if section not in {"source","coverage","stats","transcript","selected_comments","resources","candidate_mentions"}:
        raise ValueError("Unsupported evidence section")
    v=load(scoped(evidence)).get(section,[])
    if isinstance(v,list):
        start=max(0,offset); n=min(100,max(1,limit)); return {"items":v[start:start+n],"total":len(v),"offset":start}
    return {"value":v}
@mcp.tool()
def render_video_report(evidence: str, outline: str, output: str)->dict:
    """Render agent-authored outline data and extracted resources into one offline HTML file."""
    p=scoped(output)
    p.write_text(render(load(scoped(evidence)),load(scoped(outline))),encoding="utf-8")
    return {"file":str(p.relative_to(ROOT))}
@mcp.tool()
def collect_public_metadata(share_text: str, output_dir: str, comments: bool=False)->dict:
    """Attempt one authorized public video with an already-installed yt-dlp, metadata/subtitles only; optionally comments. No login or media download."""
    return collect(share_text,scoped(output_dir),comments)
@mcp.tool()
def collect_light_public(share_text: str, output_dir: str, roots: int=25, replies: int=25)->dict:
    """Bounded public Bilibili metadata, subtitles, comment sample; other platforms return browser_required. No login, signatures or media."""
    return public_collect(share_text,scoped(output_dir),max_roots=roots,max_replies=replies)
@mcp.tool()
def import_visible_browser_data(input_file:str, output_dir:str)->dict:
    """Import data already observed in a normal authorized browser, without starting a browser or accessing credentials."""
    path=scoped(output_dir);e=import_browser(scoped(input_file),path);save(path/'evidence.json',e);return e['coverage']
@mcp.tool()
def merge_video_evidence(evidences:list[str], output:str)->dict:
    """Merge distinct authorized evidence packs, preserving source and comment identifiers."""
    e=merge_packs([load(scoped(x)) for x in evidences]);save(scoped(output),e);return {'sources':len(e['batch_sources']),'resources':len(e['resources'])}
@mcp.tool()
def compare_recent_videos(index:str, evidence:str, outline:str, remember_result:bool=False)->dict:
    """Compare explicit normalized concepts and canonical resources against a small scoped index. Save only if remember_result is true."""
    p=scoped(index);entry=current_summary(load(scoped(evidence)),load(scoped(outline)));result=compare(history_read(p),entry)
    if remember_result:remember(p,entry)
    return result
if __name__ == "__main__": mcp.run(transport="stdio")
