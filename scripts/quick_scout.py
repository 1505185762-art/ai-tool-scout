"""Light, optional collection + cross-video reuse. Python 3.10+, stdlib only."""
import argparse, base64, json, re, sys, time, unittest, tempfile, shutil, subprocess
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parent))
from video_pipeline import route, prepare, save, load, render, resource_key, flatten, HINT, valid

LIMIT=3_000_000
def identity(url):
    p=urlsplit(url); host=(p.hostname or '').lower(); query=dict(parse_qsl(p.query))
    if host.endswith('bilibili.com'):
        m=re.search(r'/video/(BV[0-9A-Za-z]+|av\d+)',p.path,re.I)
        if m: return 'bili:'+(m[1] if m[1].lower().startswith('bv') else m[1].lower())+':p'+str(query.get('p','1'))
    if host.endswith('douyin.com'):
        m=re.search(r'/(?:note|video)/(\d+)',p.path)
        if m: return 'douyin:'+m[1]
    if host.endswith(('xiaohongshu.com','rednote.com')):
        m=re.search(r'/(?:explore|discovery/item)/([0-9a-fA-F]+)',p.path)
        if m: return 'xhs:'+m[1].lower()
    if host.endswith('youtube.com') and query.get('v'): return 'youtube:'+query['v']
    if host=='youtu.be': return 'youtube:'+p.path.lstrip('/')
    return host+p.path.rstrip('/')

def source_url(url):
    """Safe saved reference; omit tracking/auth query data except video part/id."""
    p=urlsplit(url); q=dict(parse_qsl(p.query)); host=(p.hostname or '').lower()
    keep={k:q[k] for k in ('p','v') if k in q and (host.endswith('bilibili.com') or host.endswith('youtube.com'))}
    # Share links remain usable; a full signed XHS URL is not persisted in the lightweight history.
    return urlunsplit((p.scheme,p.netloc,p.path,urlencode(keep),''))

def route_all(text):
    out=[];seen=set()
    for item in route(text):
        k=identity(item['url'])
        if k not in seen: out.append(dict(item,id=k));seen.add(k)
    return out

def kind(title,body=''):
    text=(title+' '+body[:300]).lower()
    if re.search(r'p图|修图|旅行照|配色|生图|海报|摄影|绘图|画风|创意照片',text): return 'creative'
    if re.search(r'期末|教材|论文|考试|数学|复习',text): return 'study'
    if re.search(r'工具|开源|skill|mcp|github|安装|插件|软件|部署|评测',text): return 'tool'
    if re.search(r'课程|讲解|学习|概念|提示词',text): return 'study'
    return 'general'

class BiliRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        host=urlsplit(newurl).hostname or ''
        if urlsplit(newurl).scheme!='https' or not any(host==d or host.endswith('.'+d) for d in ('bilibili.com','b23.tv','hdslb.com')):
            raise ValueError('Unexpected redirect; stop.')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

class NoFollow(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def request_data(url,referer='',json_only=True):
    host=urlsplit(url).hostname or ''
    if urlsplit(url).scheme!='https' or not any(host==d or host.endswith('.'+d) for d in ('bilibili.com','b23.tv','hdslb.com')):
        raise ValueError('Unsupported public host')
    headers={'User-Agent':'ai-tool-scout/3.0','Accept':'application/json' if json_only else 'text/html'}
    if referer: headers['Referer']=referer
    # The Windows embeddable Python may lack a working TLS trust bundle. Use its
    # standard OS curl with normal certificate validation, no cookies/redirect bypass.
    curl=shutil.which('curl.exe') if sys.platform=='win32' else None
    if curl:
        args=[curl,'--silent','--show-error','--max-time','12','--max-filesize',str(LIMIT),'--fail-with-body']
        for k,v in headers.items():args+=['-H',k+': '+v]
        if not json_only:args+=['--head']
        proc=subprocess.run(args+['--',url],capture_output=True,timeout=16)
        if proc.returncode!=0:raise RuntimeError('Public request failed: '+proc.stderr.decode('utf-8','replace')[:160])
        if not json_only:
            header=proc.stdout.decode('latin-1','replace')
            locations=re.findall(r'^location:\s*(.*?)\r?$',header,re.I|re.M)
            if not locations:return url
            location=urljoin(url,locations[-1].strip()); h=urlsplit(location).hostname or ''
            if urlsplit(location).scheme!='https' or not (h=='bilibili.com' or h.endswith('.bilibili.com')):
                raise ValueError('Short link did not point to a supported public video')
            return location
        if len(proc.stdout)>LIMIT:raise ValueError('Public response exceeds size limit')
        v=json.loads(proc.stdout.decode('utf-8-sig'))
        if not isinstance(v,dict):raise ValueError('Unexpected API response')
        return v
    req=Request(url,headers=headers,method='GET' if json_only else 'HEAD')
    if not json_only:
        try:
            with build_opener(NoFollow()).open(req,timeout=12) as r:return r.geturl()
        except HTTPError as exc:
            if exc.code not in (301,302,303,307,308):raise
            location=urljoin(url,exc.headers.get('Location',''))
            h=urlsplit(location).hostname or ''
            if urlsplit(location).scheme!='https' or not (h=='bilibili.com' or h.endswith('.bilibili.com')):
                raise ValueError('Short link did not point to a supported public video')
            return location
    with build_opener(BiliRedirect()).open(req,timeout=12) as r:
        data=r.read(LIMIT+1)
        if len(data)>LIMIT:raise ValueError('Public response exceeds size limit')
        v=json.loads(data.decode('utf-8-sig'))
        if not isinstance(v,dict):raise ValueError('Unexpected API response')
        return v

def public_collect(share,out,request=request_data,max_roots=25,max_replies=25):
    """Bilibili public, bounded sample, no signatures/cookies/media. Browser handoff for other platforms."""
    hits=route_all(share)
    if len(hits)!=1: return {'status':'needs_selection','routes':hits}
    x=hits[0]; started=time.perf_counter(); original=x['url']; out=Path(out);out.mkdir(parents=True,exist_ok=True)
    if x['platform']!='bilibili':
        return {'status':'browser_required','platform':x['platform'],'source':original,'note':'使用已授权普通浏览器的公开正文/字幕/可见评论；登录墙停止，不调用签名。'}
    if max_roots>60 or max_replies>60 or min(max_roots,max_replies)<0: raise ValueError('Light collection budget is 0–60 per level')
    raw=[];covered=[];warnings=[]; metadata={}; transcript=None; resolved=original
    def query(path,params):
        data=request('https://api.bilibili.com/'+path+'?'+urlencode(params),resolved)
        if data.get('code',0)!=0:
            raise RuntimeError('API code '+str(data.get('code'))+'; '+str(data.get('message',''))[:120])
        return data.get('data',{})
    try:
        if (urlsplit(resolved).hostname or '')=='b23.tv':
            resolved=request(resolved,'',False)
        p=urlsplit(resolved);m=re.search(r'/video/(BV[0-9A-Za-z]+|av\d+)',p.path,re.I)
        if not m: return {'status':'browser_required','source':original,'note':'短链未解析到视频。'}
        bid=m[1];part=max(1,int(dict(parse_qsl(p.query)).get('p','1')))
        resolved='https://www.bilibili.com/video/'+bid+('?p='+str(part) if part>1 else '')
        params={'bvid':bid} if bid.lower().startswith('bv') else {'aid':bid[2:]}
        meta=query('x/web-interface/view',params); aid=meta['aid']; pages=meta.get('pages') or []
        if pages and part>len(pages): raise ValueError('Requested video part is unavailable')
        cid=pages[part-1]['cid'] if pages else meta['cid']
        metadata={'source':resolved,'provided_source':source_url(original),'title':meta.get('title',''),'part':part,'cid':cid,'aid':aid,
                  'reported_comments':meta.get('stat',{}).get('reply'),'duration':pages[part-1].get('duration') if pages else meta.get('duration'),'description':meta.get('desc','')}
        (out/'description.txt').write_text(metadata['description'],encoding='utf-8')
        sub=query('x/player/v2',{'aid':aid,'cid':cid}).get('subtitle',{}).get('subtitles',[])
        if sub:
            choice=next((a for a in sub if 'zh' in a.get('lan','').lower()),sub[0]);u=choice.get('subtitle_url','')
            if u.startswith('//'):u='https:'+u
            if valid(u):
                transcript=request(u,resolved);save(out/'subtitle.json',transcript)
        else: warnings.append('公开字幕未返回，不猜测原话。')
        seen=set()
        # One hot page, at most one latest page; no endless pagination or automatic reattempts.
        for sorting in (2,0):
            if len(raw)>=max_roots:break
            d=query('x/v2/reply',{'type':1,'oid':aid,'pn':1,'ps':min(20,max_roots),'sort':sorting})
            roots=list(d.get('replies') or [])+list(d.get('top_replies') or [])
            top=d.get('top') or {}
            if isinstance(top,dict) and isinstance(top.get('upper'),dict): roots.append(top['upper'])
            add=0
            for row in roots:
                if not isinstance(row,dict):continue
                rid=str(row.get('rpid_str') or row.get('rpid') or '')
                if rid and rid not in seen and len(raw)<max_roots:
                    raw.append(row);seen.add(rid);add+=1
            covered.append({'scope':'roots','sort':sorting,'count':add})
            if not add:break
        # Prefer useful roots, stop after a small number of reply requests.
        def rank(row):
            content=row.get('content') or {};text=content.get('message','') if isinstance(content,dict) else str(content)
            return (bool(HINT.search(text)),min(int(row.get('like') or 0),1000))
        rest=max_replies
        for row in sorted(raw,key=rank,reverse=True)[:3]:
            if rest<=0:break
            if int(row.get('rcount') or 0)<=0:continue
            rid=str(row.get('rpid_str') or row.get('rpid'));reply=query('x/v2/reply/reply',{'type':1,'oid':aid,'root':rid,'pn':1,'ps':min(20,rest)})
            entries=list(reply.get('replies') or [])[:rest];rest-=len(entries)
            row['replies']=entries;covered.append({'scope':'replies','root':rid,'count':len(entries)})
        status='ok'
    except (HTTPError,RuntimeError,TimeoutError,ValueError,OSError,KeyError) as exc:
        warnings.append(str(exc)[:220]+'；停止当前采集，不自动重试或绕过。');status='partial' if metadata else 'browser_required'
    save(out/'comments.json',raw)
    metadata.update({'queries':covered,'warnings':warnings,'status':status,'elapsed_ms':round((time.perf_counter()-started)*1000),'mode':'bounded_public_sample'})
    save(out/'collection.json',metadata)
    rows=flatten(raw);unique={r['id']:r for r in rows};evidence_path=None
    if metadata.get('source'):
        # Reuse the existing extraction pipeline on what actually arrived, no new requests.
        e=prepare(resolved,[out/'comments.json'],out/'subtitle.json' if transcript else None,out/'description.txt',18,metadata.get('reported_comments'),
                  '轻量公开评论样本；'+('；'.join(warnings) if warnings else '不追求全量。'))
        e['source']['title']=metadata.get('title','');e['coverage']['mode']='bounded_public_sample';e['stats']['collection_ms']=metadata['elapsed_ms']
        evidence_path=out/'evidence.json';save(evidence_path,e)
    return {'status':status,'source':resolved,'title':metadata.get('title',''),'roots':sum(not r['parent_id'] for r in unique.values()),'replies':sum(bool(r['parent_id']) for r in unique.values()),
            'reported':metadata.get('reported_comments'),'has_subtitle':bool(transcript),'elapsed_ms':metadata['elapsed_ms'],'warnings':warnings,'out':str(out),'evidence':str(evidence_path) if evidence_path else None}

def import_browser(path,out):
    """Convert expressly observed public/authorized page data into an evidence pack."""
    o=load(path);u=o.get('source','')
    if len(route_all(u))!=1:raise ValueError('Expected one verified page source')
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    save(out/'browser_comments.json',o.get('comments') or [])
    (out/'browser_description.txt').write_text(str(o.get('description','')),encoding='utf-8')
    (out/'browser_visual.txt').write_text(str(o.get('visual_notes','')),encoding='utf-8')
    t=o.get('transcript')
    if t:save(out/'browser_transcript.json',t)
    e=prepare(u,[out/'browser_comments.json'],out/'browser_transcript.json' if t else None,out/'browser_description.txt',18,o.get('reported_comments'),o.get('coverage_note','仅浏览器可见样本'),out/'browser_visual.txt')
    e['source']['title']=o.get('title','');e['collection_mode']='authorized_browser_visible'
    return e

def merge_packs(packs):
    """One report across distinct sources. Prefix local comment ids; preserve provenance."""
    sources=[];groups={};candidates={};comments=[];transcript=[];seen=set();excluded=[]
    stats={'subtitle_chars':0,'selected_comment_chars':0,'selected_comment_count':0,'resource_count':0,'raw_comment_chars':0}
    for e in packs:
        u=e.get('source',{}).get('url','');key=identity(u)
        if not u or key in seen:continue
        seen.add(key);label='V'+str(len(sources)+1);src=dict(e.get('source',{}),label=label,coverage=e.get('coverage',{}))
        sources.append(src)
        def tagged(r,field):
            q=dict(r);q[field]=label+'/'+str(r.get(field,''));q['source_label']=label;q['source_url']=r.get('source_url') or u;return q
        excluded.extend(label+'/'+str(i) for i in e.get('excluded_comment_ids',[]))
        comments.extend(tagged(r,'id') for r in e.get('selected_comments',[]))
        transcript.extend(dict(r,source_label=label,source_url=u) for r in e.get('transcript',[]))
        for k,rs in e.get('candidate_mentions',{}).items():candidates.setdefault(k,[]).extend(tagged(r,'comment_id') for r in rs)
        for r in e.get('resources',[]):
            k=resource_key(r['url']);g=groups.setdefault(k,{**r,'sources':[],'urls':[],'extraction_codes':[]})
            for a in r.get('urls',[r['url']]):
                if a not in g['urls']:g['urls'].append(a)
            for a in r.get('extraction_codes',[]):
                if a not in g['extraction_codes']:g['extraction_codes'].append(a)
            g['sources'].extend(tagged(x,'comment_id') for x in r.get('sources',[]))
        for k in ('subtitle_chars','raw_comment_chars'):stats[k]+=e.get('stats',{}).get(k,0)
    if not sources:raise ValueError('No unique sources')
    stats.update(resource_count=len(groups),selected_comment_count=len(comments),selected_comment_chars=sum(len(r.get('text','')) for r in comments))
    return {'source':sources[0],'batch_sources':sources,'coverage':{'mode':'multiple_sources','root_comments':sum(x['coverage'].get('root_comments',0) for x in sources),'replies':sum(x['coverage'].get('replies',0) for x in sources),'note':'各作品覆盖范围见来源列表；不把平台计数混为全量。'},
            'resources':list(groups.values()),'candidate_mentions':candidates,'excluded_comment_ids':excluded,'selected_comments':comments,'transcript':transcript,'stats':stats}

def history_read(path):
    p=Path(path)
    if not p.exists(): return {'entries':[]}
    return load(p)
def concept_keys(outline):
    vals=outline.get('concepts',[])
    return list(dict.fromkeys(k for v in vals if (k:=str(v.get('key','') if isinstance(v,dict) else v).strip().casefold())))
def tool_keys(e,o):
    return list(dict.fromkeys(resource_key(x['url']) for x in [*e.get('resources',[]),*o.get('tool_reviews',[]),*o.get('resource_reviews',[]),*o.get('extra_resources',[])] if valid(x.get('url',''))))
def current_summary(e,o):
    src=e.get('batch_sources') or [e.get('source',{})]
    return {'ids':[identity(x['url']) for x in src if valid(x.get('url',''))],'urls':[source_url(x['url']) for x in src if valid(x.get('url',''))],
            'title':o.get('title','')[:100],'summary':o.get('summary','')[:160],'concepts':concept_keys(o),'tools':tool_keys(e,o),'kind':o.get('content_type') or kind(o.get('title',''))}
def compare(history,entry):
    result=[]
    for old in history.get('entries',[]):
        ids=set(entry['ids'])&set(old.get('ids',[])); concepts=set(entry['concepts'])&set(old.get('concepts',[])); tools=set(entry['tools'])&set(old.get('tools',[]))
        if ids or concepts or tools:result.append({'title':old.get('title'),'urls':old.get('urls',[]),'same_source':bool(ids),'concepts':sorted(concepts),'tools':sorted(tools)})
    repeat_c={x for r in result for x in r['concepts']};repeat_t={x for r in result for x in r['tools']}
    return {'overlaps':result[-8:],'new_concepts':[x for x in entry['concepts'] if x not in repeat_c],'new_tools':[x for x in entry['tools'] if x not in repeat_t]}
def remember(path,entry):
    h=history_read(path);existing=h.get('entries',[])
    # replace exactly the same source set, not distinct works with overlapping contents.
    ids=set(entry['ids']);existing=[x for x in existing if set(x.get('ids',[]))!=ids]
    h['entries']=(existing+[entry])[-200:];save(path,h)
    return len(h['entries'])
def attach_frames(outline,manifest_path):
    """Only embed small explicitly supplied frames from the manifest directory; no remote reads."""
    p=Path(manifest_path).resolve();manifest=load(p);frames={}
    for f in manifest[:6]:
        item=(p.parent/f['file']).resolve()
        if not item.is_relative_to(p.parent):raise ValueError('Frame outside manifest directory')
        if item.stat().st_size>350_000:continue
        b=item.read_bytes()
        mime='image/png' if b.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if b.startswith(b'\xff\xd8\xff') else ''
        if mime:frames[str(f['id'])]={'data':'data:'+mime+';base64,'+base64.b64encode(b).decode('ascii'),'caption':str(f.get('caption',''))[:100]}
    outline['embedded_frames']=frames

def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True)
    q=s.add_parser('route');q.add_argument('share')
    q=s.add_parser('collect');q.add_argument('share');q.add_argument('--out',required=True);q.add_argument('--roots',type=int,default=25);q.add_argument('--replies',type=int,default=25)
    q=s.add_parser('import-browser');q.add_argument('--input',required=True);q.add_argument('--out',required=True)
    q=s.add_parser('merge');q.add_argument('evidences',nargs='+');q.add_argument('--out',required=True)
    q=s.add_parser('history');q.add_argument('--index',required=True);q.add_argument('--evidence');q.add_argument('--outline')
    q=s.add_parser('report');q.add_argument('--evidence',required=True);q.add_argument('--outline',required=True);q.add_argument('--out',required=True);q.add_argument('--index');q.add_argument('--remember',action='store_true');q.add_argument('--frames')
    s.add_parser('self-test')
    a=p.parse_args()
    if a.cmd=='route':result=route_all(a.share)
    elif a.cmd=='collect':result=public_collect(a.share,a.out,max_roots=a.roots,max_replies=a.replies)
    elif a.cmd=='import-browser':
        e=import_browser(a.input,a.out);save(Path(a.out)/'evidence.json',e);result=e['coverage']
    elif a.cmd=='merge':
        e=merge_packs([load(x) for x in a.evidences]);save(a.out,e);result={'sources':len(e['batch_sources']),'resources':len(e['resources']),'duplicate_resources':[{'url':r['url'],'sources':sorted({x.get('source_label','') for x in r['sources']})} for r in e['resources'] if len({x.get('source_label','') for x in r['sources']})>1]}
    elif a.cmd=='history':
        h=history_read(a.index)
        result=compare(h,current_summary(load(a.evidence),load(a.outline))) if a.evidence and a.outline else {'entries':h['entries'][-20:]}
    elif a.cmd=='report':
        e=load(a.evidence);o=load(a.outline);o.setdefault('content_type',kind(o.get('title',''),e.get('description','')))
        entry=current_summary(e,o)
        if a.index:
            c=compare(history_read(a.index),entry);o['history_overlap']=c
        if a.frames:attach_frames(o,a.frames)
        start=time.perf_counter()
        Path(a.out).write_text(render(e,o),encoding='utf-8')
        if a.remember:
            if not a.index:raise ValueError('--remember requires --index')
            remember(a.index,entry)
        result={'file':a.out,'render_ms':round((time.perf_counter()-start)*1000),'overlap':o.get('history_overlap',{})}
    else:
        return 0 if unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    print(json.dumps(result,ensure_ascii=False));return 0
class Tests(unittest.TestCase):
    def test_routes(self):
        x=route_all('https://www.bilibili.com/video/BV1abc?p=1 https://www.bilibili.com/video/BV1abc?share=1 https://www.bilibili.com/video/BV1abc?p=2 https://v.douyin.com/a/')
        self.assertEqual(len(x),3);self.assertEqual(identity('https://rednote.com/discovery/item/abcdef?xsec_token=a'),'xhs:abcdef')
    def test_merge_history(self):
        a={'source':{'url':'https://b23.tv/a'},'resources':[{'url':'https://github.com/me/tool','urls':['https://github.com/me/tool'],'sources':[{'comment_id':'1'}]}],'coverage':{}}
        b={'source':{'url':'https://v.douyin.com/b/'},'resources':[{'url':'https://github.com/me/tool/releases','urls':['https://github.com/me/tool/releases'],'sources':[{'comment_id':'1'}]}],'coverage':{}}
        e=merge_packs([a,b,a]);self.assertEqual(len(e['resources']),1);self.assertEqual(len(e['batch_sources']),2);self.assertEqual([r['comment_id'] for r in e['resources'][0]['sources']],['V1/1','V2/1'])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'index.json'; remember(p,current_summary(a,{'title':'A','concepts':['需求对齐']}));r=compare(history_read(p),current_summary(b,{'title':'B','concepts':['需求对齐','新方法']}))
            self.assertEqual(r['new_concepts'],['新方法']);self.assertEqual(r['overlaps'][0]['tools'],['github:me/tool'])
    def test_collection(self):
        calls=[]
        def mock(url,referer='',json_only=True):
            calls.append(url)
            if 'interface/view?' in url:return {'code':0,'data':{'aid':1,'cid':2,'title':'test','stat':{'reply':70}}}
            if 'player/v2?' in url:return {'code':0,'data':{'subtitle':{'subtitles':[]}}}
            if 'x/v2/reply?' in url:return {'code':0,'data':{'replies':[{'rpid':11,'content':{'message':'实测很好'},'like':2,'rcount':1}]}}
            if 'x/v2/reply/reply?' in url:return {'code':0,'data':{'replies':[{'rpid':22,'content':{'message':'有缺点'}}]}}
            raise AssertionError(url)
        with tempfile.TemporaryDirectory() as d:
            r=public_collect('https://www.bilibili.com/video/BV1abc',d,request=mock);self.assertEqual((r['roots'],r['replies']),(1,1));self.assertLessEqual(len(calls),5);self.assertTrue(Path(r['evidence']).is_file())
            def deny(url,referer='',json_only=True):
                if 'reply?' in url:return {'code':-352,'message':'restricted'}
                return mock(url,referer,json_only)
            r=public_collect('https://www.bilibili.com/video/BV1abc',d,request=deny);self.assertEqual(r['status'],'partial')
            self.assertEqual(public_collect('https://v.douyin.com/abc/',d,request=mock)['status'],'browser_required')
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as exc:print(json.dumps({'error':str(exc)},ensure_ascii=False),file=sys.stderr);sys.exit(1)
