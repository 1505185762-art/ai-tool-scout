#!/usr/bin/env python3
"""Portable evidence processor. No LLM calls, downloads only on explicit collect command."""
import argparse, csv, html, json, re, shutil, subprocess, sys, tempfile, unittest, math, time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from collections import Counter

URL_RE = re.compile(r'https?://[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+|www\.[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+', re.I)
CODE_RE = re.compile(r'(?:提取码|访问码|密码)\s*[:：]?\s*([A-Za-z0-9]{4})(?![A-Za-z0-9])')
FIELDS = ('text','message','content','comment_text','comment','textOriginal','textDisplay','note','评论内容','内容')
HINT = re.compile(r'资源|链接|下载|网盘|提取码|github|开源|官网|仓库|教程|文档|地址|论文|项目|工具|替代|纠错|错误|不对|实测|配置|踩坑|解决|失败|更新|版本|not work|source|download|github',re.I)
PLATFORMS = {'bilibili':('bilibili.com','b23.tv'),'douyin':('douyin.com','iesdouyin.com'),'xiaohongshu':('xiaohongshu.com','xhslink.com','rednote.com','xhs.com'),'youtube':('youtube.com','youtu.be')}

def urls(text):
    text = str(text or '').replace(r'https\://','https://').replace(r'http\://','http://')
    found=[]
    for m in URL_RE.finditer(text):
        s=m.group().rstrip('.,;!')
        while s.endswith(')') and s.count(')') > s.count('('): s=s[:-1]
        if s.startswith('www.'): s='https://'+s
        if valid(s) and s not in found: found.append(s)
    return found

def valid(u):
    try:
        p=urlsplit(u)
        return p.scheme.lower() in ('https','http') and bool(p.hostname) and not p.username and not p.password
    except (ValueError,TypeError): return False

def route(text):
    results=[]
    for u in urls(text):
        host=urlsplit(u).hostname.lower()
        for name, domains in PLATFORMS.items():
            if any(host==d or host.endswith('.'+d) for d in domains):
                results.append({'platform':name,'url':u}); break
    return results

def first(d,keys,default=''):
    for k in keys:
        v=d.get(k)
        if v is not None and v!='': return v
    return default

def load(path):
    p=Path(path)
    if p.suffix.lower()=='.csv':
        with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
    t=p.read_text(encoding='utf-8-sig')
    if p.suffix.lower()=='.jsonl': return [json.loads(x) for x in t.splitlines() if x.strip()]
    return json.loads(t)

def flatten(obj, parent='', out=None):
    if out is None: out=[]
    if isinstance(obj,list):
        for row in obj: flatten(row,parent,out)
    elif isinstance(obj,dict):
        raw=first(obj,FIELDS)
        if isinstance(raw,dict): raw=first(raw,FIELDS)
        if isinstance(raw,str) and raw.strip():
            cid=str(first(obj,('id','comment_id','commentId','cid','rpid','rpid_str','评论ID'),f'row-{len(out)+1}'))
            pid=str(first(obj,('parent_id','parent','root','root_id','root_comment_id','parentCommentId','reply_to_comment_id'),parent))
            if pid in ('0','None','null','root'): pid=''
            if pid==cid: pid=parent
            src=first(obj,('source_url','comment_url','permalink','评论链接'))
            link_items=obj.get('links') or []
            if isinstance(link_items,dict): link_items=list(link_items.values())
            links=[]
            if isinstance(link_items,list):
                for x in link_items:
                    if isinstance(x,str): links.extend({'url':u,'title':''} for u in urls(x))
                    elif isinstance(x,dict):
                        for u in urls(first(x,('url','link','uri'))):
                            links.append({'url':u,'title':str(first(x,('title','name','text')))[:120]})
            try: likes=max(0,int(first(obj,('likes','like','like_count','digg_count','点赞数'),0)))
            except (ValueError,TypeError): likes=0
            out.append({'id':cid,'parent_id':pid,'text':raw.strip(),'likes':likes,
                        'source_url':src if isinstance(src,str) and valid(src) else '', 'links':links})
            for k in ('children','replies','sub_comments','sub_comment_list','reply_list','comments'):
                if isinstance(obj.get(k),(list,dict)): flatten(obj[k],cid,out)
        else:
            # Traverse only known container keys; do not scan unrelated metadata or user profiles.
            for k in ('items','comments','rows','data','list','results','replies','sub_comments','children','comment_list','records'):
                if isinstance(obj.get(k),(list,dict)): flatten(obj[k],parent,out)
    return out

def read_transcript(path):
    if not path: return []
    p=Path(path)
    rows=[]
    if p.suffix.lower() in ('.json','.jsonl'):
        obj=load(p)
        if isinstance(obj,dict): obj=first(obj,('segments','body','subtitles','items'),[])
        if isinstance(obj,list):
            for x in obj:
                if isinstance(x,dict):
                    text=first(x,('text','content','sentence','message'))
                    if isinstance(text,str) and text.strip():
                        rows.append({'start':first(x,('start','from','start_time'),None),'end':first(x,('end','to','end_time'),None),'text':text.strip()})
    else:
        t=p.read_text(encoding='utf-8-sig')
        if p.suffix.lower() in ('.srt','.vtt'):
            for block in re.split(r'\n\s*\n',t.replace('\r\n','\n')):
                lines=block.strip().splitlines()
                for i,l in enumerate(lines):
                    if '-->' in l:
                        a,b=l.split('-->',1)
                        text=' '.join(lines[i+1:]).strip()
                        if text: rows.append({'start':a.strip(),'end':b.strip().split()[0],'text':text}); break
        else: rows=[{'start':None,'end':None,'text':l.strip()} for l in t.splitlines() if l.strip()]
    # Consecutive exact duplicates from auto captions; leave other context intact.
    dedup=[]
    for row in rows:
        if dedup and dedup[-1]['text']==row['text']: dedup[-1]['end']=row['end']
        else: dedup.append(row)
    return dedup

def repo_key(url):
    try:
        p=urlsplit(url)
        if (p.hostname or '').lower() not in ('github.com','www.github.com'): return ''
        parts=[v for v in p.path.split('/') if v]
        if len(parts)<2 or parts[0].lower() in {'topics','orgs','users','search','marketplace','settings','features','sponsors','collections'}: return ''
        owner,repo=parts[0],parts[1].removesuffix('.git')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+',owner) or not re.fullmatch(r'[A-Za-z0-9_.-]+',repo): return ''
        return (owner+'/'+repo).lower()
    except (TypeError,ValueError): return ''

def resource_key(url):
    repo=repo_key(url)
    if repo: return 'github:'+repo
    if not valid(url): return url
    p=urlsplit(url)
    q=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not (k.lower().startswith('utm_') or k.lower() in ('gclid','fbclid'))]
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip('/') or '/',urlencode(q),p.fragment))

def extract(rows, intro='', transcript=None, visual_notes=''):
    groups={}
    scan=[dict(row,kind='comment') for row in rows]
    if intro: scan.append({'id':'简介','text':intro,'parent_id':'','source_url':'','links':[],'kind':'description'})
    for i,seg in enumerate(transcript or []):
        scan.append({'id':f'字幕-{i+1}','text':seg['text'],'parent_id':'','source_url':'','links':[],'kind':'video-transcript','timestamp':seg.get('start')})
    if visual_notes:
        scan.append({'id':'画面/OCR','text':visual_notes,'parent_id':'','source_url':'','links':[],'kind':'video-visual'})
    for row in scan:
        text=row['text']
        codes=list(dict.fromkeys(CODE_RE.findall(text)))
        direct=[{'url':u,'title':''} for u in urls(text)]+row.get('links',[])
        for link in direct:
            u=link['url']
            if not valid(u): continue
            key=resource_key(u)
            g=groups.setdefault(key,{'url':u,'urls':[],'repo':repo_key(u),'name':link.get('title',''),'sources':[],'extraction_codes':[],'status':'原文提取，未核验'})
            if u not in g['urls']: g['urls'].append(u)
            if not g['name'] and link.get('title'): g['name']=link['title']
            # Do not assign shared extraction codes to unrelated links.
            if any(d in (urlsplit(u).hostname or '').lower() for d in ('pan.baidu.com','quark.cn','aliyundrive.com','alipan.com','lanzou','123pan.com','189.cn','115.com','weiyun.com')):
                for c in codes:
                    if c not in g['extraction_codes']: g['extraction_codes'].append(c)
            snippet=text[:220]
            if u in text:
                pos=text.index(u); snippet=text[max(0,pos-80):pos+len(u)+100]
            origin={'comment_id':row['id'],'parent_id':row.get('parent_id',''),'source_url':row.get('source_url',''),'context':snippet,'kind':row.get('kind','comment'),'timestamp':row.get('timestamp'),'original_url':u,'likes':row.get('likes',0)}
            if origin not in g['sources']: g['sources'].append(origin)
    return list(groups.values())

def scan_aliases(rows, candidates):
    result={}
    for c in candidates or []:
        if not isinstance(c,dict): continue
        name=str(c.get('name','')).strip(); u=c.get('url','')
        key=resource_key(u) if valid(u) else name.casefold()
        if not key: continue
        aliases=[name]+[str(x).strip() for x in c.get('aliases',[]) if isinstance(x,str)]
        patterns=[]
        for a in dict.fromkeys(aliases):
            if not a: continue
            if a.isascii() and len(a)<3: continue
            pattern=re.escape(a)
            if a.isascii(): pattern=r'(?<![A-Za-z0-9_])'+pattern+r'(?![A-Za-z0-9_])'
            patterns.append(re.compile(pattern,re.I))
        hits=result.setdefault(key,{})
        for r in rows:
            matched=next((m for pat in patterns if (m:=pat.search(r['text']))),None)
            if not matched: continue
            ident=r['id']; h={'comment_id':ident,'likes':r['likes'],'source_url':r.get('source_url',''),'context':r['text'][max(0,matched.start()-75):matched.end()+125]}
            if ident not in hits or h['likes']>hits[ident]['likes']: hits[ident]=h
    return {k:list(v.values()) for k,v in result.items()}

# First pass is conservative and deterministic, not a bot-authorship classifier.
LOW_VALUE = re.compile(r'^(?:感谢|谢谢|多谢|收藏|已收藏|码住|打卡|来了|第一|前排|围观|签到|催更|三连|已三连|点赞|支持|厉害|好厉害|好棒|太棒了|牛|牛逼|牛批|好耶|哈哈|哈哈哈|笑死|绝了|同感|顶|路过|666|233|nice|lol|wow|up|up主|大佬)+$',re.I)
BOT_SELF = re.compile(r'(?:我(?:就是|是)(?:你说的)?(?:那个|一个)?机器人(?:之一)?[。！，,！\s]|(?:作为|身为)(?:一个|一名)?(?:AI语言模型|人工智能助手|AI助手)[，,:：])',re.I)
BOT_CHAT = re.compile(r'^(?:\s*@(?:点点|MilkyAi|豆包)\s*)+(?:帮我|请|总结|提取)|私信总结已送达|已经发到你的私信',re.I)
SUBSTANCE = re.compile(r'因为|所以|但是|不过|实际上|实测|测试|复现|试过|亲测|问题|错误|不支持|兼容|限制|缺点|优点|区别|对比|建议|替代|如何|为什么|步骤|失败|版本|风险|需要|应该|前提|如果|重复|定制|验证|in practice|because|tested|bug|issue|however|instead',re.I)

def comment_text_key(text):
    text=re.sub(r'^\s*回复\s*@[^:：]+[:：]\s*','',str(text or ''))
    text=re.sub(r'\[[^\]\n]{1,24}\]','',text)
    return ''.join(c.casefold() for c in text if c.isalnum())

def prefilter_comments(rows, named_ids=()):
    excluded={}; candidates=[]; seen_text=set()
    for r in sorted(rows,key=lambda x:x['likes'],reverse=True):
        text=r['text']; cid=r['id']; key=comment_text_key(text)
        has_resource=bool(urls(text) or r.get('links') or CODE_RE.search(text))
        has_substance=bool(HINT.search(text) or SUBSTANCE.search(text) or cid in named_ids)
        # Preserve terse corrections and valid resource pointers, even at zero likes.
        if BOT_SELF.search(text) or BOT_CHAT.search(text): excluded[cid]='bot_request_or_template'; continue
        if not has_resource and (not key or LOW_VALUE.fullmatch(key) or (len(key)<7 and not has_substance)):
            excluded[cid]='low_information'; continue
        # Exact repeated content is not independent support. Do not claim its authors are bots.
        if key and key in seen_text: excluded[cid]='repeated_text'; continue
        if key: seen_text.add(key)
        score=(7 if has_resource else 0)+(4 if has_substance else 0)+(2 if HINT.search(text) else 0)
        score+=min(len(key),120)/60+min(3,math.log10(1+r['likes']))*0.65
        candidates.append((score,r))
    return [r for _,r in sorted(candidates,key=lambda x:x[0],reverse=True)],excluded

def prepare(source, comments, transcript=None, description=None, limit=50, reported=None, coverage_note='', visual_notes=None, aliases=None):
    started=time.perf_counter()
    parsed=route(source); canonical=parsed[0] if len(parsed)==1 else None
    rows=[]; by_id={}; files=[]
    for file in comments:
        obj=load(file); found=flatten(obj)
        if isinstance(obj,dict):
            v=first(obj,('wbi_main_all_count','total_reported','comment_count','total_count'),None)
            if reported is None and isinstance(v,int): reported=v
        files.append({'file':Path(file).name,'recognized_rows':len(found)})
        for row in found:
            if row['id'].startswith('row-'): row['id']=Path(file).name+'#'+row['id']
            # One platform comment ID is one observation; preserve all links from duplicate snapshots.
            prior=by_id.get(row['id'])
            if prior is None: by_id[row['id']]=row; rows.append(row)
            else:
                prior['likes']=max(prior['likes'],row['likes'])
                for link in row.get('links',[]):
                    if link not in prior['links']: prior['links'].append(link)
                if not prior['source_url']: prior['source_url']=row['source_url']
    intro=Path(description).read_text(encoding='utf-8-sig') if description else ''
    segments=read_transcript(transcript)
    visual=Path(visual_notes).read_text(encoding='utf-8-sig') if visual_notes else ''
    # Always scan all fetched comments for raw links; filtering only changes review evidence and presentation.
    resources=extract(rows,intro,segments,visual)
    raw_candidates=scan_aliases(rows,load(aliases) if aliases else [])
    named_ids={o['comment_id'] for hits in raw_candidates.values() for o in hits}
    ranked,excluded=prefilter_comments(rows,named_ids)
    candidates={k:[o for o in hits if o['comment_id'] not in excluded] for k,hits in raw_candidates.items()}
    selected=[{'id':r['id'],'parent_id':r['parent_id'],'text':r['text'][:400],'likes':r['likes'],'source_url':r['source_url']} for r in ranked[:limit]]
    return {'source':canonical or {'platform':'unknown','url':source},
            'coverage':{'root_comments':sum(not r['parent_id'] for r in rows),'replies':sum(bool(r['parent_id']) for r in rows),
                        'total_scanned':len(rows),'platform_reported':reported,'mode':'provided_records_only','files':files,
                        'note':coverage_note or '仅扫描已提供的评论，未证明平台全量。'},
            'transcript':segments,'description':intro,'visual_notes':visual,'selected_comments':selected,'resources':resources,'candidate_mentions':candidates,'excluded_comment_ids':list(excluded),'comment_filter':dict(Counter(excluded.values())),
            'stats':{'subtitle_chars':sum(len(s['text']) for s in segments),'selected_comment_chars':sum(len(s['text']) for s in selected),'raw_comment_chars':sum(len(r['text']) for r in rows),'prepare_ms':round((time.perf_counter()-started)*1000),
                     'resource_count':len(resources),'selected_comment_count':len(selected),'excluded_comment_count':len(excluded)}}

def save(path,obj):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def esc(v): return html.escape(str(v or ''),quote=True)
def anchor(url,label=''):
    return '<a rel="noopener noreferrer" target="_blank" href="'+esc(url)+'">'+esc(label or url)+'</a>' if valid(url) else esc(label or url)
def seconds(value):
    t=str(value or '').strip()
    if re.fullmatch(r'\d+(?::[0-5]\d){1,2}',t):
        total=0
        for bit in t.split(':'):total=total*60+int(bit)
        return total
    if t.isdigit():return int(t)
    return None
def timestamp_link(source,value,confirmed=False):
    """Only build links for verified time evidence and known canonical seek URL patterns."""
    sec=seconds(value)
    if not confirmed or sec is None or not valid(source):return ''
    p=urlsplit(source);h=(p.hostname or '').lower()
    if h in ('www.bilibili.com','bilibili.com') and re.fullmatch(r'/video/(?:BV[0-9A-Za-z]+|av\d+)/?',p.path,re.I):
        q=[(k,v) for k,v in parse_qsl(p.query) if k=='p'];q.append(('t',str(sec)))
        return urlunsplit(('https',h,p.path,urlencode(q),''))
    if h in ('www.youtube.com','youtube.com','youtu.be') and (p.path=='/watch' or h=='youtu.be'):
        q=[(k,v) for k,v in parse_qsl(p.query) if k in ('v','list','index')];q.append(('t',str(sec)+'s'))
        return urlunsplit(('https',h,p.path,urlencode(q),''))
    return ''
def frame_html(n,frames):
    f=frames.get(str(n.get('frame_id','')),{});data=f.get('data','')
    if not re.fullmatch(r'data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=]+',data) or len(data)>470_000:return ''
    return '<figure><img loading="lazy" src="'+esc(data)+'" alt="'+esc(f.get('caption','关键画面'))+'"><figcaption>'+esc(f.get('caption','关键画面'))+'</figcaption></figure>'
def tree(nodes,depth=0,source='',frames=None):
    if not isinstance(nodes,list) or depth>6: return ''
    out=[];frames=frames or {}
    for n in nodes:
        if not isinstance(n,dict): continue
        label=esc(n.get('label','')); note=esc(n.get('note','')); t=str(n.get('timestamp') or '');u=str(n.get('source_url') or source)
        link=timestamp_link(u,t,n.get('timestamp_confirmed') is True)
        t_html='<small>'+((anchor(link,t)+'（定位）') if link else esc(t))+'</small>' if t else ''
        if n.get('source_label'):t_html+='<small>'+esc(n['source_label'])+'</small>'
        child=tree(n.get('children',[]),depth+1,u,frames)
        out.append('<li><details open><summary><b>'+label+'</b> '+t_html+'</summary>'+('<p>'+note+'</p>' if note else '')+frame_html(n,frames)+child+'</details></li>')
    return '<ul>'+''.join(out)+'</ul>' if out else ''
WEIGHTS={'website':50,'video':30,'comments':20}
def numeric_score(value):
    return float(value) if isinstance(value,(float,int)) and not isinstance(value,bool) and math.isfinite(value) and 0<=value<=100 else None
def review_key(x):
    u=x.get('url','')
    return resource_key(u) if valid(u) else str(x.get('name','')).casefold().strip()
def evidence_mentions(evidence,key):
    result={}
    excluded=set(evidence.get('excluded_comment_ids',[]))
    for r in evidence.get('resources',[]):
        if resource_key(r['url'])!=key: continue
        for o in r.get('sources',[]):
            if o.get('kind')!='comment': continue
            cid=str(o.get('comment_id',''))
            if cid and cid not in excluded: result[cid]=max(result.get(cid,0),int(o.get('likes',0) or 0))
    for o in evidence.get('candidate_mentions',{}).get(key,[]):
        cid=str(o.get('comment_id',''))
        if cid and cid not in excluded: result[cid]=max(result.get(cid,0),int(o.get('likes',0) or 0))
    return result
def recommendation(evidence,review):
    key=review_key(review)
    mentions=evidence_mentions(evidence,key)
    # Agent may tag a named mention in the selected evidence; derive engagement from raw data, not its guesses.
    selected={str(o.get('id','')):o for o in evidence.get('selected_comments',[])}
    judgments={}
    for j in review.get('comment_judgments',[]):
        if not isinstance(j,dict): continue
        cid=str(j.get('id','')); stance=j.get('stance')
        if stance not in ('positive','neutral','negative') or not cid: continue
        if cid not in mentions:
            if cid not in selected or not j.get('evidence'): continue
            mentions[cid]=max(0,int(selected[cid].get('likes',0) or 0))
        if cid in judgments and judgments[cid]!=stance: judgments[cid]='neutral'
        else: judgments[cid]=stance
    cw=0.0; signed=0.0
    for cid,stance in judgments.items():
        weight=1+min(3,math.log10(1+max(0,mentions[cid])))
        cw+=weight; signed+=weight*({'positive':1,'neutral':0,'negative':-1}[stance])
    cs=50+50*(signed/cw)*min(1,cw/10) if cw else None
    website=numeric_score(review.get('website_score')) if valid(review.get('website_source','')) and review.get('website_evidence') else None
    video=numeric_score(review.get('video_score')) if review.get('video_evidence') else None
    values={'website':website,'video':video,'comments':cs}
    coverage=sum(WEIGHTS[k] for k,v in values.items() if v is not None)
    baseline=sum(WEIGHTS[k]*v for k,v in values.items() if v is not None)/coverage if coverage else None
    adjustment=review.get('ai_adjustment',0)
    if not isinstance(adjustment,(int,float)) or isinstance(adjustment,bool) or not math.isfinite(adjustment) or not review.get('reason'): adjustment=0
    adjustment=max(-10,min(10,adjustment))
    final=max(0,min(100,baseline+adjustment)) if baseline is not None else None
    veto=bool(review.get('disqualifier'))
    return {'score':round(final,1) if final is not None else None,'baseline':round(baseline,1) if baseline is not None else None,
            'stars':round(final/20,1) if final is not None else None,'coverage':coverage,'provisional':website is None or coverage<100,
            'comment_mentions':len(mentions),'comment_likes':sum(mentions.values()),'comments_judged':len(judgments),
            'channels':{k:round(v,1) if v is not None else None for k,v in values.items()},'ai_adjustment':adjustment,
            'reason':review.get('reason',''),'disqualifier':review.get('disqualifier',''),'blocked':veto}
def rank_text(score):
    if score is None or score.get('stars') is None: return '待核验'
    if score.get('blocked'): return '不推荐（风险否决）'
    if score.get('provisional'):
        v=score['score'];label='值得试用' if v>=80 else ('按需尝试' if v>=60 else '暂不推荐')
        return f"暂评 · {label}（依据覆盖 {score['coverage']}%）"
    return f"{score['stars']:.1f}/5 ★（依据覆盖 {score['coverage']}%）"
def counts_text(score):
    if not score: return ''
    return f"评论提及 {score['comment_mentions']} 条 · 已知点赞 {score['comment_likes']} · 已判断 {score['comments_judged']} 条"
def render(evidence,outline):
    title=esc(outline.get('title','视频研究'))
    rows=[]; seen=set()
    reviews=outline.get('tool_reviews',[])
    resource_reviews=outline.get('resource_reviews',[])
    combined={}
    for r in [*resource_reviews,*reviews]:
        if not isinstance(r,dict) or not review_key(r):continue
        k=review_key(r)
        if k not in combined:combined[k]=dict(r);continue
        first=combined[k]
        for f in ('sources','video_evidence','website_evidence'):
            a=str(first.get(f,'')).strip();b=str(r.get(f,'')).strip()
            if b and b not in a:first[f]='；'.join(x for x in (a,b) if x)
        first['comment_judgments']=[*first.get('comment_judgments',[]),*r.get('comment_judgments',[])]
        # When duplicates arrive separately, keep the strongest verified video evidence, never add scores.
        if numeric_score(r.get('video_score')) is not None and (numeric_score(first.get('video_score')) is None or r['video_score']>first['video_score']):
            first['video_score']=r['video_score']
        for f in ('website_score','website_source','reason','maintenance','disqualifier'):
            if not first.get(f) and r.get(f):first[f]=r[f]
        if isinstance(r.get('stars'),int) and str(r.get('checked_at',''))>=str(first.get('checked_at','')):
            first.update(stars=r['stars'],checked_at=r.get('checked_at'),github_source=r.get('github_source'))
    ratings={k:recommendation(evidence,v) for k,v in combined.items()}
    stars={repo_key(x.get('url','')):x for x in combined.values() if isinstance(x,dict) and repo_key(x.get('url','')) and isinstance(x.get('stars'),int) and x.get('checked_at') and valid(x.get('github_source',''))}
    excluded=set(evidence.get('excluded_comment_ids',[]))
    extras={}
    for x in outline.get('extra_resources',[]):
        if not isinstance(x,dict):continue
        u=x.get('url','');k=resource_key(u) if valid(u) else ('name:'+str(x.get('name','')).casefold().strip())
        if k not in extras:extras[k]={**x,'urls':[],'origins':[],'statuses':[]}
        g=extras[k]
        for val,field in ((u,'urls'),(x.get('source','仅提及名称'),'origins'),(x.get('status','待核验'),'statuses')):
            if val and val not in g[field]:g[field].append(val)
    for r in evidence.get('resources',[]):
        u=r['url']
        eligible=[o for o in r.get('sources',[]) if o.get('kind')!='comment' or str(o.get('comment_id','')) not in excluded]
        if r.get('sources') and not eligible: continue  # keep raw link internally; require independent verification to show
        seen.add(resource_key(u))
        origins=[]
        for s in eligible:
            kind=s.get('kind','description' if s['comment_id']=='简介' else 'comment')
            name={'description':'视频简介','video-transcript':'视频字幕 '+str(s.get('timestamp') or s['comment_id']),'video-visual':'视频画面/OCR'}.get(kind,'评论 '+str(s['comment_id']))
            if s.get('source_label'):name=s['source_label']+' '+name
            origins.append(anchor(s.get('source_url',''),name)+'：'+esc(s.get('context','')))
        meta=stars.get(repo_key(u),{});supp=extras.get(resource_key(u),{})
        resource_title=supp.get('name') or r.get('name') or r.get('repo') or '原文链接'
        popularity=(' · ★ '+str(meta['stars'])) if meta else (' · ★ 待核验' if repo_key(u) else '')
        all_urls=list(dict.fromkeys([*r.get('urls',[u]),*supp.get('urls',[])]));origins.extend(esc(x) for x in supp.get('origins',[]))
        status='；'.join(list(dict.fromkeys([r['status'],*supp.get('statuses',[])])))
        rating=ratings.get(resource_key(u))
        rows.append('<tr><td>'+esc(resource_title+popularity)+'</td><td>'+'<br>'.join(anchor(v) for v in all_urls)+'<br>'+esc('可能关联提取码：'+','.join(r.get('extraction_codes',[])) if r.get('extraction_codes') else '')+'</td><td>'+'<br>'.join(origins)+'</td><td>'+esc(status)+('<br>'+esc(rank_text(rating))+'<br>'+esc(counts_text(rating)) if rating else '')+'</td></tr>')
    for k,r in extras.items():
        if k in seen:continue
        rows.append('<tr><td>'+esc(r.get('name',''))+'</td><td>'+'<br>'.join(anchor(u) for u in r['urls'])+'</td><td>'+'<br>'.join(esc(x) for x in r['origins'])+'</td><td>'+'；'.join(esc(x) for x in r['statuses'])+'</td></tr>')
    review_rows=[]
    keys=sorted(combined, key=lambda k:(ratings[k]['blocked'],ratings[k]['provisional'], ratings[k]['score'] is None,-(ratings[k]['score'] or 0)))
    for key in keys:
        x=combined[key]; u=x.get('url',''); meta=stars.get(repo_key(u),{}); score=ratings[key]
        channels=score['channels']
        breakdown='网页 '+str(channels['website'] if channels['website'] is not None else '未知')+' / 视频 '+str(channels['video'] if channels['video'] is not None else '未知')+' / 评论 '+str(channels['comments'] if channels['comments'] is not None else '未知')
        breakdown+='；AI '+f"{score['ai_adjustment']:+g}分"
        if score['disqualifier']: breakdown+='；风险：'+str(score['disqualifier'])
        star_text=(str(meta['stars'])+'（'+str(meta['checked_at'])+'）') if meta else ('未核验' if repo_key(u) else '不适用')
        star_html=anchor(meta.get('github_source',''),star_text)
        review_rows.append('<tr><td>'+anchor(u,x.get('name') or u)+'</td><td>'+esc(rank_text(score))+'<details class="source"><summary>各项分数</summary>'+esc(breakdown)+'</details></td><td>'+star_html+'<details class="source"><summary>评论统计</summary>'+esc(counts_text(score))+'</details></td><td><details class="source"><summary>查看依据</summary>'+anchor(x.get('website_source',''),'网页依据' if x.get('website_source') else '')+'<p>'+esc(x.get('sources',''))+'</p><p>'+esc(x.get('maintenance',''))+'</p></details></td><td>'+esc(x.get('reason') or x.get('verdict','待核验'))+'</td></tr>')
    review_html=('<section><h2>资源与工具推荐 · 视频和评论候选合并</h2><p>网页评价 50% / 视频推荐 30% / 评论区 20%；AI 按适用性最多 ±10 分。缺少依据为暂评，不同完整度不混排。GitHub Stars 是独立热度统计，不是推荐星级。</p><div class="table"><table><thead><tr><th>资源 / 工具</th><th>推荐星级 / 分项</th><th>GitHub Stars / 评论参与</th><th>出处</th><th>简明推荐理由</th></tr></thead><tbody>'+''.join(review_rows)+'</tbody></table></div></section>') if review_rows else ''
    notes=''.join('<li class="comment-card"><b>'+esc(r.get('note',''))+'</b>'+('<details class="source"><summary>来源</summary><small>'+esc(r.get('comment_id',''))+'</small></details>' if r.get('comment_id') else '')+'</li>' for r in outline.get('comment_notes',[]) if isinstance(r,dict) and r.get('note'))
    if not notes:
        cov=evidence.get('coverage',{});total=cov.get('total_scanned',cov.get('root_comments',0)+cov.get('replies',0))
        if total==0 and cov.get('platform_reported')!=0:notes='<li>没有取得可分析的评论，无法判断评论补充。</li>'
        elif total==0:notes='<li>平台显示暂无评论。</li>'
        else:notes='<li>在已取得的评论中，未发现值得补充的观点。</li>'
    if not rows: rows.append('<tr><td colspan="4">未发现值得列出的资源链接（仅限已取得材料）。</td></tr>')
    ai_notes=''.join('<li>'+esc(v)+'</li>' for v in outline.get('ai_notes',[]) if isinstance(v,str) and v.strip())
    ai_html=('<section><h2>AI 建议</h2><ul>'+ai_notes+'</ul></section>') if ai_notes else ''
    c=evidence.get('coverage',{}); src=evidence.get('source',{}).get('url','')
    batch=evidence.get('batch_sources',[])
    source_html=anchor(src,'原内容')
    if batch:source_html=' · '.join(anchor(x.get('url',''),x.get('label','')+' '+str(x.get('title') or '原内容')+'（'+str(x.get('coverage',{}).get('total_scanned','未知'))+'条评论样本）') for x in batch)
    lead=outline.get('lead',{});lead_html=''
    if isinstance(lead,dict):
        triplet=[('值得看吗',lead.get('worth_watch')),('值得用吗',lead.get('worth_use')),('下一步',lead.get('next'))]
        lead_html='<div class="lead">'+''.join('<div><b>'+esc(k)+'</b><p>'+esc(v)+'</p></div>' for k,v in triplet if v)+'</div>' if any(v for _,v in triplet) else ''
    overlap=outline.get('history_overlap',{});matches=overlap.get('overlaps',[]) if isinstance(overlap,dict) else []
    overlap_html=''
    if matches:
        desc=[]
        for m in matches[-3:]:
            facts=['同一作品'] if m.get('same_source') else []
            if m.get('concepts'):facts.append('共同知识：'+', '.join(m['concepts'][:4]))
            if m.get('tools'):facts.append('重复资源：'+', '.join(t.removeprefix('github:') for t in m['tools'][:3]))
            desc.append('<li>'+anchor((m.get('urls') or [''])[0],m.get('title','旧记录'))+'：'+esc('；'.join(facts))+'</li>')
        keywords=list(dict.fromkeys(x for m in matches for x in [*m.get('concepts',[]),*[v.removeprefix('github:') for v in m.get('tools',[])]]))
        title_list='、'.join(str(m.get('title','')) for m in matches[-2:])
        brief=('和 '+title_list+' 重复：'+('、'.join(keywords[:4]) or '同一作品')+'。')
        overlap_html='<section><h2>与过去收藏重复</h2><p>'+esc(brief)+'</p><details class="source"><summary>查看重复来源（'+str(len(matches))+' 项）</summary><ul>'+''.join(desc)+'</ul></details></section>'
    new_notes=''.join('<li>'+esc(x)+'</li>' for x in outline.get('new_takeaways',[]) if isinstance(x,str) and x.strip())
    if new_notes:overlap_html+='<section><h2>本次新增</h2><ul>'+new_notes+'</ul></section>'
    heading={'creative':'可复制的提示词','study':'知识地图与练习','tool':'功能与使用地图','general':'知识地图'}.get(outline.get('content_type'),'知识地图')
    frames=outline.get('embedded_frames',{}) if isinstance(outline.get('embedded_frames'),dict) else {}
    coverage=('多作品合并；各条来源的实际评论样本见上方。' if batch else f"评论样本 {c.get('total_scanned',c.get('root_comments',0)+c.get('replies',0))} 条 / 平台显示 {c.get('platform_reported') if c.get('platform_reported') is not None else '未知'} 条（未确认全量）")
    lim=('<li>'+esc(c.get('note'))+'</li>' if c.get('note') else '')+''.join('<li>'+esc(x)+'</li>' for x in outline.get('limitations',[]))
    st=evidence.get('stats',{});raw=st.get('raw_comment_chars',0);selected=st.get('selected_comment_chars',0)
    if raw:lim+='<li>程序扫描 '+str(raw)+' 评论字符，精选 '+str(selected)+' 字符（非模型 token 计量）。</li>'
    if 'prepare_ms' in st:lim+='<li>本地证据压缩耗时 '+str(st['prepare_ms'])+' ms（不是总处理时间）。</li>'
    if 'collection_ms' in st:lim+='<li>公开采集耗时 '+str(st['collection_ms'])+' ms。</li>'
    metrics=outline.get('metrics',{})
    if isinstance(metrics,dict) and metrics.get('usage_source') and isinstance(metrics.get('input_tokens'),int) and metrics['input_tokens']>=0:
        lim+='<li>实际模型输入 '+str(metrics['input_tokens'])+' tokens；来源 '+esc(metrics['usage_source'])+'。</li>'
    else:lim+='<li>模型实际 Token 使用量未取得；不推算节省百分比。</li>'
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'''+title+'''</title><style>
.lead{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:12px 0}.lead div{padding:10px;border-radius:8px;background:#eaf5f7}.map>ul{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;padding:0;align-items:start}.map>ul>li{min-width:0}.map>ul>li>details{margin:0;border-left:4px solid #4292aa}.map figure{margin:8px 0}.map img{max-width:100%;height:auto;border-radius:8px}.map figcaption{font-size:12px;color:#526579}@media(max-width:600px){.lead{grid-template-columns:1fr}.map>ul{grid-template-columns:1fr}}body{font:16px/1.6 system-ui,sans-serif;background:#f6f8fb;color:#172638;margin:0;padding:24px}main{max-width:1080px;margin:auto}header,section{background:#fff;padding:22px;border:1px solid #dce3ed;border-radius:16px;margin-bottom:16px}h1{margin:0;color:#164a76;font-size:30px}h2{font-size:20px;margin-top:0}ul{list-style:none;padding-left:22px;position:relative}details{border-left:3px solid #4292aa;padding:5px 12px;margin:8px 0;border-radius:4px;background:#eff7fa}summary{cursor:pointer;color:#184d68}small{background:#dbe9ed;border-radius:4px;padding:3px 6px;color:#395868}p{margin:7px 0}.comment-card{padding:10px 0;border-bottom:1px solid #e4eaf1}.source{background:transparent;border:0;padding:0;margin:3px 0}.source summary{font-size:13px;color:#607181}.source small{display:block;background:transparent}table{border-collapse:collapse;width:100%;table-layout:fixed}td,th{border-bottom:1px solid #dce3ed;vertical-align:top;padding:10px;overflow-wrap:anywhere;text-align:left}th{background:#e9f2f7}a{color:#065b9d} .table{overflow-x:auto}td:first-child{width:18%}@media(max-width:600px){body{padding:8px}header,section{padding:12px}table{min-width:620px}h1{font-size:22px}}</style><main><header><h1>'''+title+'</h1><p>'+esc(outline.get('summary',''))+'</p><p>'+source_html+'</p>'+lead_html+'<small>'+esc(coverage)+'</small></header>'+overlap_html+'<section class="map"><h2>'+esc(heading)+' · 点击节点折叠</h2>'+tree(outline.get('nodes',[]),source=src,frames=frames)+'</section><section><h2>重要评论</h2><ul>'+notes+'</ul></section>'+ai_html+'<section><h2>资源清单</h2><p>原文链接不代表安全或可下载；仅手动核验后开启。</p><div class="table"><table><thead><tr><th>名称</th><th>链接 / 提取码</th><th>依据</th><th>状态</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></section>'+review_html+'<section><details class="source"><summary>采集范围与评分依据（点击查看）</summary><ul>'+lim+'</ul></details></section></main></html>'
def collect(source,out,comments=False):
    r=route(source)
    if len(r)!=1: raise ValueError('需要且只允许一个受支持的视频 URL')
    exe=shutil.which('yt-dlp')
    if not exe:
        try: import yt_dlp
        except ImportError: raise RuntimeError('yt-dlp 未安装。请使用已有平台采集器或正常网页导入；本工具不会自行安装。')
        cmd=[sys.executable,'-m','yt_dlp']
    else: cmd=[exe]
    p=Path(out); p.mkdir(parents=True,exist_ok=True)
    cmd+=['--ignore-config','--no-playlist','--skip-download','--write-info-json','--write-subs','--write-auto-subs','--sub-langs','zh.*,en.*','--paths',str(p.resolve()),'-o','%(id)s.%(ext)s']
    if comments: cmd+=['--write-comments']
    cmd+=['--',r[0]['url']]
    proc=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180)
    return {'platform':r[0]['platform'],'returncode':proc.returncode,'files':[x.name for x in p.iterdir() if x.is_file()],
            'warning':'平台可能不支持字幕/评论；检查实际文件和覆盖。未执行媒体下载。','error':proc.stderr[-1000:] if proc.returncode else ''}
def cli():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    r=sub.add_parser('route'); r.add_argument('share')
    c=sub.add_parser('collect'); c.add_argument('share'); c.add_argument('--out',required=True); c.add_argument('--comments',action='store_true')
    q=sub.add_parser('prepare'); q.add_argument('--source',required=True); q.add_argument('--comments',action='append',default=[]); q.add_argument('--transcript'); q.add_argument('--description'); q.add_argument('--visual-notes'); q.add_argument('--aliases'); q.add_argument('--out',required=True); q.add_argument('--max-comments',type=int,default=18); q.add_argument('--reported',type=int); q.add_argument('--coverage-note',default='')
    h=sub.add_parser('render'); h.add_argument('--evidence',required=True); h.add_argument('--outline',required=True); h.add_argument('--out',required=True)
    z=sub.add_parser('read'); z.add_argument('--evidence',required=True); z.add_argument('--section',choices=['source','coverage','stats','transcript','selected_comments','resources','description','candidate_mentions'],required=True); z.add_argument('--offset',type=int,default=0); z.add_argument('--limit',type=int,default=20)
    sub.add_parser('self-test')
    a=p.parse_args()
    if a.cmd=='route': result=route(a.share)
    elif a.cmd=='collect': result=collect(a.share,a.out,a.comments)
    elif a.cmd=='prepare':
        result=prepare(a.source,a.comments,a.transcript,a.description,max(0,a.max_comments),a.reported,a.coverage_note,a.visual_notes,a.aliases)
        save(a.out,result); result={'file':a.out,'coverage':result['coverage'],'stats':result['stats']}
    elif a.cmd=='read':
        value=load(a.evidence).get(a.section,[])
        start=max(0,a.offset); n=max(1,min(100,a.limit))
        result={'items':value[start:start+n],'total':len(value),'offset':start} if isinstance(value,list) else {'value':value}
    elif a.cmd=='render':
        text=render(load(a.evidence),load(a.outline)); Path(a.out).write_text(text,encoding='utf-8'); result={'file':a.out}
    else:
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests); run=unittest.TextTestRunner().run(suite); return 0 if run.wasSuccessful() else 1
    print(json.dumps(result,ensure_ascii=False)); return 0
class Tests(unittest.TestCase):
    def test_routes(self):
        for s,p in [('https://b23.tv/abc','bilibili'),(r'https\://v.douyin.com/abc/','douyin'),('https://xhslink.com/a/a1','xiaohongshu'),('https://www.xiaohongshu.com/explore/123?xsec_token=a','xiaohongshu'),('https://www.youtube.com/watch?v=a','youtube')]:
            self.assertEqual(route('复制 '+s+' 看视频！')[0]['platform'],p)
        self.assertEqual(route('https://bilibili.com.evil.example/a'),[])
    def test_cross_source(self):
        rows=[{'id':'c1','text':'https://github.com/EXAMPLE/tool/releases/latest','parent_id':'','links':[],'source_url':''}]
        res=extract(rows,'https://github.com/example/tool.git',[{'start':'00:02','text':'https://github.com/example/tool https://docs.example.com/help'}],'https://github.com/example/tool/blob/main/README.md')
        self.assertEqual(len(res),2); self.assertEqual(len(res[0]['urls']),4)
        self.assertEqual({x['kind'] for x in res[0]['sources']},{'comment','description','video-transcript','video-visual'})
        self.assertEqual(repo_key('https://github.com/Other/tool'),'other/tool')
        outline={'title':'样例','tool_reviews':[{'url':'https://github.com/example/tool','name':'工具','stars':123,'checked_at':'2026-12-28','github_source':'https://github.com/example/tool','sources':'字幕、评论 c1','maintenance':'活跃','verdict':'试用'}]}
        h=render({'resources':res},outline); self.assertIn('123',h); self.assertIn('视频字幕',h); self.assertIn('资源与工具推荐',h)
    def test_weighted_recommendation(self):
        rows=[{'id':'a','text':'ToolX https://github.com/example/tool','likes':80,'parent_id':'','source_url':'','links':[]},{'id':'b','text':'ToolX 不推荐','likes':20,'parent_id':'','source_url':'','links':[]}]
        e={'resources':extract(rows),'candidate_mentions':scan_aliases(rows,[{'name':'ToolX','url':'https://github.com/example/tool'}])}
        r={'url':'https://github.com/example/tool','website_score':80,'website_source':'https://example.org/review','website_evidence':'已核对独立评价','video_score':60,'video_evidence':'展示了工具结果','comment_judgments':[{'id':'a','stance':'negative'},{'id':'b','stance':'positive'}],'ai_adjustment':5,'reason':'适合现有流程'}
        score=recommendation(e,r)
        self.assertEqual(score['comment_mentions'],2); self.assertEqual(score['comment_likes'],100); self.assertEqual(score['coverage'],100)
        self.assertLess(score['channels']['comments'],50)
        self.assertAlmostEqual(score['score'],round(0.5*80+0.3*60+0.2*score['channels']['comments']+5,1),delta=0.1)
        self.assertFalse(score['provisional'])
        r.pop('website_score'); self.assertTrue(recommendation(e,r)['provisional'])
        r['disqualifier']='安全风险'; self.assertTrue(recommendation(e,r)['blocked'])
    def test_extra_merge_and_empty(self):
        h=render({'coverage':{'total_scanned':0,'platform_reported':69}}, {'extra_resources':[{'name':'T','url':'https://github.com/me/tool','source':'V1'},{'name':'T','url':'https://github.com/me/tool/releases','source':'V2'}]})
        self.assertIn('V1<br>V2',h);self.assertIn('https://github.com/me/tool/releases',h)
        self.assertIn('没有取得可分析的评论',h);self.assertEqual(h.count('<tr><td>T</td>'),1)
    def test_timestamp_and_provisional(self):
        self.assertEqual(timestamp_link('https://www.bilibili.com/video/BV1abc','01:05',True),'https://www.bilibili.com/video/BV1abc?t=65')
        self.assertEqual(timestamp_link('https://www.bilibili.com/video/BV1abc?p=2&from=share','00:08',True),'https://www.bilibili.com/video/BV1abc?p=2&t=8')
        self.assertEqual(timestamp_link('https://www.douyin.com/note/123','00:08',True),'')
        self.assertEqual(timestamp_link('https://www.bilibili.com/video/BV1abc','00:08',False),'')
        self.assertEqual(resource_key('https://example.org/a?utm_source=x&v=4'),resource_key('https://example.org/a?v=4'))
        self.assertIn('值得试用',rank_text({'stars':4.4,'score':88,'coverage':30,'provisional':True}))
        self.assertNotIn('4.4',rank_text({'stars':4.4,'score':88,'coverage':30,'provisional':True}))
    def test_comment_filter(self):
        with tempfile.TemporaryDirectory() as d:
            pp=Path(d)
            save(pp/'c.json',[{'id':'water','text':'哈哈哈哈[doge]','likes':9999},
                {'id':'bot','text':'我就是你说的机器人之一。 ToolX https://example.com/raw','likes':1000},
                {'id':'real','text':'实测 ToolX 不支持 Windows，安装失败','likes':0},
                {'id':'copy','text':'实测 ToolX 不支持 Windows，安装失败','likes':1},
                {'id':'link','text':'https://example.com/guide','likes':0},
                {'id':'emoji','text':'🤤','likes':9000}])
            save(pp/'a.json',[{'name':'ToolX','url':'https://example.com/tool'}])
            e=prepare('https://b23.tv/abc',[pp/'c.json'],aliases=pp/'a.json',limit=20)
            self.assertEqual(e['coverage']['total_scanned'],6)
            self.assertEqual({c['id'] for c in e['selected_comments']},{'copy','link'})
            self.assertEqual(e['stats']['excluded_comment_count'],4)
            self.assertEqual(len(e['resources']),2)  # raw link scan never loses data
            c=recommendation(e,{'url':'https://example.com/tool','comment_judgments':[{'id':'bot','stance':'positive'},{'id':'copy','stance':'negative'}]})
            self.assertEqual(c['comment_mentions'],1)
            self.assertEqual(c['comments_judged'],1)
            self.assertNotIn('https://example.com/raw',render(e,{'title':'test'}))
            self.assertIn('未发现值得列出的资源链接',render({'resources':[]},{}))
    def test_prepare_render(self):
        with tempfile.TemporaryDirectory() as d:
            pp=Path(d)
            save(pp/'b.json',{'items':[{'rpid':'1','message':'资源 https://github.com/example/repo','children':[{'rpid':'2','message':'https://pan.baidu.com/s/test 提取码 ab12','links':[{'url':'https://example.org/docs','title':'官方文档'}]},{'rpid':'3','message':'https://github.com/example/repo'}]}]})
            save(pp/'d.json',{'comments':[{'comment_id':'4','content':'http://example.org/other','like':100}]})
            (pp/'x.csv').write_text('id,text,parent_id\n5,https://example.org/low,4\n',encoding='utf-8')
            (pp/'t.srt').write_text('1\n00:00:01,000 --> 00:00:02,000\n你好\n\n2\n00:00:02,000 --> 00:00:03,000\n你好\n',encoding='utf-8')
            e=prepare('https://b23.tv/abc',[pp/'b.json',pp/'d.json',pp/'x.csv'],pp/'t.srt',limit=1)
            self.assertEqual(e['coverage']['root_comments'],2); self.assertEqual(e['coverage']['replies'],3)
            self.assertEqual(len(e['resources']),5); self.assertEqual(len(e['selected_comments']),1)
            self.assertEqual(len(e['transcript']),1); self.assertEqual(e['resources'][1]['extraction_codes'],['ab12'])
            self.assertEqual(len(e['resources'][0]['sources']),2)
            h=render(e,{'title':'<script>bad</script>','nodes':[{'label':'例'}],'extra_resources':[{'name':'bad','url':'javascript:alert(1)'}]})
            self.assertNotIn('<script>',h); self.assertNotIn('href="javascript:',h); self.assertIn('https://example.org/low',h)
if __name__=='__main__':
    try: sys.exit(cli())
    except Exception as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False),file=sys.stderr); sys.exit(1)
