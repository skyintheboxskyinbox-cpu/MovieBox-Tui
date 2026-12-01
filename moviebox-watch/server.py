from contextlib import suppress
import http.server, os, json, re, urllib.request, urllib.parse, mimetypes, time, shutil, threading, subprocess
ROOT=os.path.dirname(os.path.abspath(__file__)); MEDIA=os.path.join(ROOT,'media'); os.makedirs(MEDIA,exist_ok=True); SESSION_FILE=os.path.join(ROOT,"playback-session.json")
CACHEF=os.path.join(ROOT,'meta_cache.json')
try: CACHE=json.load(open(CACHEF))
except Exception: CACHE={}
def save_cache():
  try: json.dump(CACHE,open(CACHEF,'w'))
  except Exception: pass
def fetch(url):
  req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
  with urllib.request.urlopen(req,timeout=12) as r: return json.loads(r.read().decode('utf-8','ignore'))
def strip_html(s): return re.sub('<[^>]+>','',s or '').strip()
def clean_title(fn):
  name=os.path.splitext(fn)[0]; year=None
  m=re.search(r'(19|20)\d{2}',name)
  if m: year=m.group(0)
  name=re.sub(r'[_.-]+',' ',name); name=re.sub(r'\b(19|20)\d{2}\b','',name)
  name=re.sub(r'\b(480p|720p|1080p|2160p|4k|bluray|brrip|webrip|web|hdrip|x264|x265|hevc|aac|dts|proper|repack|extended|uncut|hindi|english|dubbed|subbed|esub|yify|yts|rarbg|galaxy|rg|ettv|evol|pahe|psa)\b','',name,flags=re.I)
  name=re.sub(r'\s+f\d+$','',name,flags=re.I)
  name=re.sub(r'\s+temp$','',name,flags=re.I);name=re.sub(r'[Ss][0-9]+[Ee][0-9]+.*$','',name);name=re.sub(r'[0-9]+[xX][0-9]+.*$','',name)
  name=re.sub(r'\(\s*\)','',name)
  name=re.sub(r'\[\s*\]','',name)
  return re.sub(r'\s+',' ',name).strip(), year
def norm_tv(items):
  out=[]
  for it in items or []:
    sh=it.get('show',it) if isinstance(it,dict) else {}
    img=sh.get('image') or {}
    out.append({'title':sh.get('name'),'year':(sh.get('premiered') or '')[:4] or None,'rating':(sh.get('rating') or {}).get('average'),'poster':img.get('medium') or img.get('original'),'backdrop':img.get('original') or img.get('medium'),'overview':strip_html(sh.get('summary')),'genres':sh.get('genres') or [],'kind':'TV / Drama','source':'TVmaze'})
  return [x for x in out if x['title'] and x['poster']]
def norm_jikan(s):
  out=[]
  for it in (s or {}).get('data',[]):
    img=((it.get('images') or {}).get('jpg') or {})
    yr=it.get('year')
    if not yr:
      try: yr=it['aired']['prop']['from']['year']
      except Exception: yr=None
    pic=img.get('large_image_url') or img.get('image_url')
    out.append({'title':it.get('title_english') or it.get('title'),'year':yr,'rating':it.get('score'),'poster':pic,'backdrop':pic,'overview':it.get('synopsis'),'genres':[g.get('name') for g in it.get('genres',[]) if g.get('name')],'kind':'Anime','source':'Jikan'})
  return [x for x in out if x['title'] and x['poster']]
def norm_itunes(s):
  out=[]
  for it in (s or {}).get('results',[]):
    art=(it.get('artworkUrl100') or '').replace('100x100bb','600x600bb')
    g=[]
    if it.get('primaryGenreName'): g=[it['primaryGenreName']]
    elif it.get('genres'): g=list(it['genres'])
    out.append({'title':it.get('trackName'),'year':(it.get('releaseDate') or '')[:4] or None,'rating':None,'poster':art,'backdrop':art,'overview':it.get('longDescription') or it.get('shortDescription'),'genres':g,'kind':'Movie','source':'iTunes'})
  return [x for x in out if x['title'] and x['poster']]
_APP_META=None
def _anorm(s):
    return re.sub(r'[^a-z0-9]','',(s or '').lower())
def _load_app_meta():
    global _APP_META
    if _APP_META is not None:
        return
    _APP_META={}
    try:
        for _f in (os.path.expanduser('~/.local/share/moviebox-tui/history.json'), os.path.expanduser('~/.local/share/moviebox-tui/favorites.json')):
            try:
                _d=json.load(open(_f))
            except Exception:
                continue
            _lists=[]
            if isinstance(_d,dict):
                for _k in ('items','watched','recent'):
                    if isinstance(_d.get(_k),list):
                        _lists.append(_d.get(_k))
                if not _lists:
                    _lists=[v for v in _d.values() if isinstance(v,list)]
            elif isinstance(_d,list):
                _lists=[_d]
            for _items in _lists:
                for _it in _items:
                    if not isinstance(_it,dict):
                        continue
                    _t=_it.get('title') or _it.get('name') or _it.get('subject_title') or _it.get('subject')
                    if not _t:
                        _sf=_it.get('stream_filename') or ''
                        if _sf:
                            _t=_sf.rsplit('.',1)[0] if '.' in _sf else _sf
                    if not _t:
                        continue
                    _k=_anorm(_t)
                    if _k not in _APP_META:
                        _APP_META[_k]={'title':_t,'year':_it.get('release_year') or _it.get('year'),'poster':_it.get('cover_url') or _it.get('cover') or _it.get('image') or _it.get('poster'),'movie':_it.get('stype')==1}
    except Exception:
        pass
def app_meta(title):
    if not title:
        return None
    _load_app_meta()
    return _APP_META.get(_anorm(title))
def movie_context(t):
    if not t:
        return False
    k=_anorm(t)
    for d in DOWNLOAD_DIRS:
        m=os.path.join(os.path.expanduser(d),'Movies')
        try:
            for _n in os.listdir(m):
                if os.path.isdir(os.path.join(m,_n)) and _anorm(_n)==k:
                    return True
        except Exception:
            pass
    am=app_meta(t)
    return bool(am and am.get('movie'))
def search_all(q):
  res=[]
  try: res+=norm_tv(fetch('https://api.tvmaze.com/search/shows?q='+urllib.parse.quote(q)))
  except Exception: pass
  try: res+=norm_itunes(fetch('https://itunes.apple.com/search?media=movie&limit=10&term='+urllib.parse.quote(q)))
  except Exception: pass
  try: res+=norm_jikan(fetch('https://api.jikan.moe/v4/anime?limit=10&q='+urllib.parse.quote(q)))
  except Exception: pass
  return res
def media_files(): return [f for f in sorted(os.listdir(MEDIA)) if not f.startswith('.') and '.full.' not in f]

VIDEO_EXTS=('.mp4','.mkv','.webm','.m4v')
DOWNLOAD_DIRS=[os.path.expanduser('~/Downloads'),os.path.expanduser('~/downloads'),'/workspaces/MovieBox-Tui/Downloads',os.path.expanduser('~/MovieBox'),os.path.expanduser('~/movies'),os.path.expanduser('~/Downloads/MovieBox-TUI')]

_META_PENDING=set()
_META_DONE=set()
def folder_title_hint(path, base):
  try:
    rel=os.path.relpath(os.path.dirname(path), base)
  except Exception:
    return None
  if rel=='.' or rel.startswith('..'):
    return None
  parts=rel.split(os.sep)
  if len(parts)<2:
    return None
  leaf=parts[-1]
  if leaf.lower() in ('movies','tv','shows','anime','downloads'):
    return None
  return leaf
def _meta_cached(fn, hint=None):
  if fn in CACHE and CACHE[fn].get("poster"):
    return CACHE[fn]
  if fn in _META_PENDING or fn in _META_DONE:
    return CACHE.get(fn)
  _META_PENDING.add(fn)
  def _bg():
    try:
      meta_for_file(fn, hint, force=True)
    except Exception:
      pass
    finally:
      _META_PENDING.discard(fn)
      _META_DONE.add(fn)
  threading.Thread(target=_bg, daemon=True).start()
  return CACHE.get(fn)
_PROBE_CACHE={}
_PROBE_PENDING=set()
def _find_sibling_audio(path):
  stem=os.path.splitext(os.path.basename(path))[0]
  i=stem.rfind(".f")
  if i<0 or not stem[i+2:].isdigit(): return None
  cand=stem[:i]+".f3.m4a"
  d=os.path.dirname(path)
  p=os.path.join(d,cand)
  if os.path.isfile(p): return p
  for root in [MEDIA]+list(DOWNLOAD_DIRS)+[os.path.expanduser("~/Downloads/MovieBox-TUI")]:
    for dirpath,dirs,fnames in os.walk(root):
      if dirpath[len(root):].count(os.sep)>4: dirs[:]=[]; continue
      if cand in fnames: return os.path.join(dirpath,cand)
  return None
def _ffprobe_streams(path):
  try:
    out=subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',path],capture_output=True,text=True,timeout=20)
    d=json.loads(out.stdout); ss=d.get('streams') or []
    vs=[x for x in ss if x.get('codec_type')=='video']; au=[x for x in ss if x.get('codec_type')=='audio']
    return {'video':(vs[0] if vs else {}),'audio':au}
  except Exception:
    return {'video':{},'audio':[]}
def _faststart(path):
    try:
        import struct as _st
        with open(path,'rb') as fh:
            fh.seek(0,2); size=fh.tell(); fh.seek(0)
            off=0; moov=None; mdat=None
            while off < size:
                h=fh.read(8)
                if len(h)<8: break
                sz,typ=_st.unpack('>I4s',h); typ=typ.decode('latin1')
                if sz==1:
                    sz=_st.unpack('>Q',fh.read(8))[0]
                elif sz==0:
                    sz=size-off
                if typ=='moov': moov=off
                if typ=='mdat' and mdat is None: mdat=off
                if moov is not None and mdat is not None: break
                off+=sz; fh.seek(off)
        return bool(moov is not None and (mdat is None or moov<mdat))
    except Exception:
        return False
_REPAIR_SPAWN={}
def _probe_cached(fn, path):
    if fn in _PROBE_CACHE:
        return _PROBE_CACHE[fn]
    if fn in _PROBE_PENDING:
        return None
    _PROBE_PENDING.add(fn)
    def _run():
        try:
            out=subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_type,codec_name,width,height,bits_per_raw_sample,pix_fmt,level:format=duration','-of','json',path],capture_output=True,text=True,timeout=20)
            d=json.loads(out.stdout);_dur=d.get('format',{}).get('duration')
            ss=d.get('streams') or []
            vs=[x for x in ss if x.get('codec_type')=='video']
            au=[x for x in ss if x.get('codec_type')=='audio']
            st=vs[0] if vs else {}
            h=st.get('height') or 0; w=st.get('width') or 0
            lev=st.get('level') or 0
            lab={2160:'2160p',1440:'1440p',1080:'1080p',720:'720p',480:'480p'}.get(h,(str(h)+'p') if h else '')
            codec=(st.get('codec_name') or '').lower()
            cname={'h264':'H.264','hevc':'HEVC','vp9':'VP9','av1':'AV1','mpeg4':'MPEG-4'}.get(codec,codec.upper() or '')
            bits=st.get('bits_per_raw_sample')
            ten=(isinstance(bits,int) and bits>=10) or ('10le' in (st.get('pix_fmt') or ''))
            playable=False
            if codec=='h264' and not ten: playable=True
            sib=None
            if not au: sib=_find_sibling_audio(path)
            warn=(not playable) or (sib is not None)
            _PROBE_CACHE[fn]={'label':((lab+' '+chr(183)+' '+cname) if lab and cname else (lab or cname)),'warn':warn,'no_audio':(not au),'sib_audio':bool(sib),'faststart':_faststart(path),'dur':_dur}
        except Exception:
            _PROBE_CACHE[fn]=None
        finally:
            _PROBE_PENDING.discard(fn)
    threading.Thread(target=_run,daemon=True).start()
    return None
def _maybe_repair(fn, path, pr):
    try:
        if not pr or not pr.get('no_audio') or not pr.get('sib_audio'):
            return
        now=time.time()
        last=_REPAIR_SPAWN.get(fn,0)
        if now-last < 600:
            return
        _REPAIR_SPAWN[fn]=now
        log=open(os.path.join(ROOT,'audio-repair.log'),'ab')
        subprocess.Popen(['bash',os.path.join(ROOT,'audio-repair.sh'),path],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    except Exception:
        pass
def _clean_entry(fn, path, base, state):
  hint=folder_title_hint(path, base) if path and base else None
  m=_meta_cached(fn, hint) or {}
  ftitle, fyear = clean_title(hint) if hint else (None, None)
  pr=None
  stem=fn[:-4] if fn.lower().endswith('.mp4') else os.path.splitext(fn)[0]
  _last=stem.rsplit('.',1)[-1] if '.' in stem else ''
  if _last[:1]=='f' and _last[1:].isdigit(): stem=stem.rsplit('.',1)[0]
  _full=stem+'.full.mp4'
  _fulln=_full if path and os.path.isfile(os.path.join(os.path.dirname(path),_full)) else None
  _served=os.path.join(os.path.dirname(path),_fulln) if _fulln else path
  _served_fn=_fulln if _fulln else fn
  pr=_probe_cached(_served_fn,_served) if path and os.path.isfile(_served) else None
  _maybe_repair(fn,path,pr)
  return {'name':fn,'bytes':os.path.getsize(path),'state':state,'mtime':int(os.path.getmtime(path)),'title':m.get('title') or ftitle or clean_title(fn)[0],'year':m.get('year') or fyear,'rating':m.get('rating'),'poster':m.get('poster'),'probe':(pr or {}).get('label') if pr else None,'probe_warn':bool(pr and pr.get('warn')),'no_audio':bool(pr and pr.get('no_audio')),'sib_audio':bool(pr and pr.get('sib_audio')),'faststart':bool(pr and pr.get('faststart')),'full_file':_fulln,'duration_s':(pr or {}).get('dur')}
def _ep_info(name):
  stem=name
  if '.' in stem:
    stem=stem.rsplit('.',1)[0]
  if '.' in stem:
    _l=stem.rsplit('.',1)[-1]
    if _l[:1]=='f' and _l[1:].isdigit():
      stem=stem.rsplit('.',1)[0]
  m=re.search(r'[Ss]([0-9]+)[Ee]([0-9]+)', stem)
  if not m:
    return (None,None,None)
  title=stem[:m.start()].strip()
  while title and title[-1] in ' -_.':
    title=title[:-1]
  return (title or stem, int(m.group(1)), int(m.group(2)))
def _series_known(title):
  eps=set()
  base=os.path.join(os.path.expanduser('~'),'Downloads','MovieBox-TUI','Series',title)
  if os.path.isdir(base):
    for root,dirs,files in os.walk(base):
      for f in files:
        t,s,ep=_ep_info(f)
        if t is not None and t.lower()==title.lower():
          eps.add((s,ep))
  return eps
def group_series(entries):
  series={}; out=[]
  for e in entries:
    t,s,ep=_ep_info(e.get('name',''))
    if t is None:
      out.append(e)
      continue
    key=(t.lower(), s)
    if key not in series:
      g={'kind':'series','title':t,'season':s,'name':'series:'+t+' s'+str(s),'seasons':[s],'episodes':[],'ready':0,'total':0,'poster':e.get('poster'),'year':e.get('year'),'rating':e.get('rating')}
      series[key]=g
      out.append(g)
    d=dict(e)
    d['episode']=ep; d['season']=s; d['ep_label']='Ep '+str(ep)
    series[key]['episodes'].append(d)
  for g in out:
    if g.get('kind')!='series':
      continue
    g['episodes'].sort(key=lambda x:(x.get('season',0),x.get('episode',0)))
    known=_series_known(g['title'])
    for (s,ep) in [(x.get('season',0),x.get('episode',0)) for x in g['episodes']]:
      known.add((s,ep))
    g['ready']=len([x for x in g['episodes'] if x.get('state')=='ready'])
    g['total']=len(known)
    g['bytes']=sum(x.get('bytes',0) for x in g['episodes'])
    g['state']='ready' if g['ready']==len(g['episodes']) else 'downloading'
    if g['episodes']:
      g['poster']=g['episodes'][0].get('poster') or g.get('poster')
      g['year']=g['episodes'][0].get('year') or g.get('year')
      g['rating']=g['episodes'][0].get('rating') or g.get('rating')
    [x.update(poster=None) for x in out if not x.get('kind')];return out
def downloads_list():
  media_set=set(media_files()); seen=set(media_set); out=[]
  for f in media_files():
    out.append(_clean_entry(f, os.path.join(MEDIA,f), MEDIA, 'ready'))
  for d in DOWNLOAD_DIRS:
    if not os.path.isdir(d): continue
    for root,dirs,files in os.walk(d):
      depth=root[len(d):].count(os.sep)
      if depth>4:
        dirs[:]=[]; continue
      for fn in sorted(files):
        if not fn.lower().endswith(VIDEO_EXTS): continue
        if fn in seen or fn.startswith('.'): continue
        p=os.path.join(root,fn)
        if os.path.isfile(p): out.append(_clean_entry(fn, p, d, 'downloading')); seen.add(fn)
  out.sort(key=lambda e:(0 if e['state']=='downloading' else 1, -e['mtime']))
  return out
def films_bytes():
  total=0
  seen=set()
  for d in [MEDIA]+DOWNLOAD_DIRS:
    if not os.path.isdir(d):
      continue
    for root,dirs_,files in os.walk(d):
      rel=os.path.relpath(root,d)
      depth=0 if rel=='.' else len(rel.split(os.sep))
      if depth>4:
        continue
      for f in files:
        if f.lower().endswith(('.mp4','.mkv','.webm','.m4v')) and f not in seen:
          seen.add(f)
          try:
            total+=os.path.getsize(os.path.join(root,f))
          except OSError:
            pass
  return total
def disk_info():
  fb=films_bytes()
  d=shutil.disk_usage(os.path.expanduser('~'))
  return {'films_bytes':fb,'films_gb':round(fb/1073741824,1),'free_gb':round(d.free/1073741824,1),'total_gb':round(d.total/1073741824,1),'used_gb':round(d.used/1073741824,1)}
def _safe_name(name):
  if not name or not isinstance(name,str): return None
  if '/' in name or chr(92) in name or '..' in name or name.startswith('.'): return None
  if name!=os.path.basename(name): return None
  return name
def delete_file(name):
  name=_safe_name(name)
  if not name: return {'ok':False,'error':'bad name'}
  removed=False
  p=os.path.join(MEDIA,name)
  if os.path.isfile(p):
    os.remove(p); removed=True
  _st=name[:-4] if name.lower().endswith('.mp4') else os.path.splitext(name)[0]
  _la=_st.rsplit('.',1)[-1] if '.' in _st else ''
  if _la[:1]=='f' and _la[1:].isdigit(): _st=_st.rsplit('.',1)[0]
  for _sfx in ('.full.mp4','.full.part.mp4'):
   _fp=os.path.join(MEDIA,_st+_sfx)
   if os.path.isfile(_fp): os.remove(_fp); removed=True
  for d in DOWNLOAD_DIRS:
    if not os.path.isdir(d): continue
    for root,dirs,files in os.walk(d):
      depth=root[len(d):].count(os.sep)
      if depth>4:
        dirs[:]=[]; continue
      if name in files:
        os.remove(os.path.join(root,name)); removed=True
  if name in CACHE:
    del CACHE[name]; save_cache()
  return {'ok':True} if removed else {'ok':False,'error':'not found'}

def delete_series(title, season):
    title = (title or "").strip()
    try:
        season = int(season)
    except Exception:
        return {"ok": False, "error": "bad season"}
    if not title:
        return {"ok": False, "error": "title is required"}
    removed = []
    for name in list(media_files()):
        t, s, ep = _ep_info(name)
        if t is not None and t.lower() == title.lower() and s == season:
            r = delete_file(name)
            if r.get("ok"):
                removed.append(name)
    base = os.path.join(os.path.expanduser("~"), "Downloads", "MovieBox-TUI", "Series")
    if os.path.isdir(base):
        for folder in os.listdir(base):
            if folder.lower() != title.lower():
                continue
            sdir = os.path.join(base, folder)
            if not os.path.isdir(sdir):
                continue
            for sub in os.listdir(sdir):
                sp = os.path.join(sdir, sub)
                if os.path.isdir(sp) and sub.lower().startswith("season"):
                    try:
                        num = int(sub.split()[-1])
                    except Exception:
                        num = None
                    if num == season:
                        for f in os.listdir(sp):
                            fp = os.path.join(sp, f)
                            try:
                                os.remove(fp)
                                removed.append("Series/" + folder + "/" + sub + "/" + f)
                            except Exception:
                                pass
                        try:
                            os.rmdir(sp)
                        except Exception:
                            pass
                elif os.path.isfile(sp):
                    t2, s2, ep2 = _ep_info(sub)
                    if t2 is not None and t2.lower() == title.lower() and s2 == season:
                        try:
                            os.remove(sp)
                            removed.append("Series/" + folder + "/" + sub)
                        except Exception:
                            pass
            try:
                os.rmdir(sdir)
            except Exception:
                pass
    return {"ok": True, "deleted": removed, "count": len(removed)}

KEYMAP={'esc':'Escape','tab':'Tab','up':'Up','down':'Down','enter':'Enter','backspace':'BSpace'}
def send_key(key):
 k=KEYMAP.get(key)
 if k is None: return {'ok':False,'error':'bad key'}
 subprocess.run(['tmux','send-keys','-t','moviebox',k],capture_output=True)
 return {'ok':True,'key':key}
def _istv(k):
    k=k or ''
    return k.startswith('TV') or ('Drama' in k)


def meta_for_file(fn, hint=None, force=False):
    if fn in CACHE and not force:
        c=CACHE[fn]
        if c.get('poster') or c.get('title'):
            return c
    titles=[]
    y_hint=None
    if hint:
        ht,hy=clean_title(hint)
        if ht and ht not in titles:
            titles.append(ht)
        y_hint=hy
    t2,y2=clean_title(fn)
    if t2 and t2 not in titles:
        titles.append(t2)
    year=y_hint or y2;year=year or next((HORROR_YEARS[x] for x in titles if x in HORROR_YEARS),None)
    best=None
    for t in titles:
        am=app_meta(t)
        if am and am.get('poster'):
            ay=am.get('year')
            if (not year) or (not ay) or (str(ay)==str(year)):
                best={'title':t,'year':(ay if ay else year),'rating':None,'poster':am.get('poster'),'overview':'','kind':'Movie' if am.get('movie') else '','source':'app'}
                if ay and not year:
                    year=ay
                break
        is_mov=movie_context(t) or bool(am and am.get('movie'))
        try:
            res=search_all(t)
        except Exception:
            res=[]
        if (not year) and is_mov:
            if any(_istv(r.get('kind')) and _norm_key(r.get('title',''))==_norm_key(t) for r in (res or [])):
                best=None
                break
        u=wiki_poster(t, year) if is_mov else None
        if u:
            best={'title':t,'year':year,'rating':None,'poster':u,'overview':'','kind':'Movie','source':'Wikipedia'}
            break
        rr=list(res or [])
        if year:
            rr=[r for r in rr if (not r.get('year')) or (str(r.get('year'))==str(year))]
        if is_mov:
            rr=[r for r in rr if not _istv(r.get('kind'))]
        m=best_match(rr,t)
        if m:
            best=m
            if m.get('year') and not year:
                year=m.get('year')
            break
    if best is None:
        best={'title':(titles[0] if titles else fn),'year':year,'rating':None,'poster':None,'overview':'','kind':'','source':''}
    elif best.get('year') is None and year:
        best['year']=year
    CACHE[fn]=best
    save_cache()
    return best
def top_movies(limit=25):
  d=fetch('https://itunes.apple.com/us/rss/topmovies/limit=%d/json'%limit); out=[]
  for e in d.get('feed',{}).get('entry',[]):
    imgs=e.get('im:image',[])
    pic=imgs[-1]['label'] if imgs else None
    cat=e.get('category',{}) or {}
    g=[cat.get('label')] if cat.get('label') else []
    out.append({'title':e.get('im:name',{}).get('label'),'year':(e.get('im:releaseDate',{}).get('label','') or '')[:4] or None,'rating':None,'poster':pic,'backdrop':pic,'overview':(e.get('summary') or {}).get('label',''),'genres':g,'kind':'Movie','source':'iTunes'})
  return [x for x in out if x['title'] and x['poster']]
KD_TITLES=['Squid Game','All of Us Are Dead','Business Proposal','Hometown Cha-Cha-Cha','Crash Landing on You','Vincenzo','My Demon','Queen of Tears','The Glory','Extraordinary Attorney Woo','Itaewon Class','Twenty-Five Twenty-One','Alchemy of Souls','Moving']
HORROR_TITLES=['Insidious','The Conjuring','A Quiet Place','Hereditary','The Nun','It','Annabelle','Insidious: The Red Door','M3GAN','Smile','The Exorcist: Believer']
def _norm_key(s): return re.sub(r'[^a-z0-9]','',(s or '').lower())
def best_match(results,title):
  want=_norm_key(title); scored=[]
  for x in results:
    k=_norm_key(x.get('title'))
    if not k: continue
    if k==want: return x
    if want and want in k: scored.append(x)
  if scored: return scored[0]
  return None
def resolve_tv(titles):
  out=[]
  for t in titles:
    try: res=norm_tv(fetch('https://api.tvmaze.com/search/shows?q='+urllib.parse.quote(t)))
    except Exception: res=[]
    m=best_match(res,t)
    if m: out.append(m)
  return out
def resolve_itunes(titles):
  out=[]
  for t in titles:
    try: res=norm_itunes(fetch('https://itunes.apple.com/search?media=movie&limit=6&term='+urllib.parse.quote(t)))
    except Exception: res=[]
    m=best_match(res,t)
    if m: out.append(m)
  return out
def row_cached(key,ttl,builder):
  c=CACHE.get(key)
  if c and time.time()-c.get('t',0)<ttl: return c['rows']
  rows=builder()
  if rows: CACHE[key]={'t':time.time(),'rows':rows}; save_cache()
  return rows
def row_trending():
  tv=[]
  try:
    shows=fetch('https://api.tvmaze.com/shows?page=0')
    shows=sorted(shows,key=lambda s:-(((s.get('rating') or {}).get('average')) or 0))
    tv=norm_tv(shows[:10])
  except Exception: tv=[]
  mv=[]
  try: mv=top_movies(6)
  except Exception: mv=[]
  out=[]
  for i in range(max(len(tv),len(mv))):
    if i<len(tv): out.append(tv[i])
    if i<len(mv): out.append(mv[i])
  return out
def row_latest():
  tv=[]
  try:
    today=time.strftime('%Y-%m-%d')
    eps=fetch('https://api.tvmaze.com/schedule?date='+today)
    seen={}
    for ep in eps or []:
      sh=ep.get('show') or {}
      if sh.get('id'): seen[sh['id']]=sh
    lst=[s for s in seen.values() if s.get('premiered')]
    lst=sorted(lst,key=lambda s:s.get('premiered',''),reverse=True)
    tv=norm_tv(lst[:10])
  except Exception: tv=[]
  if not tv:
    try:
      shows=fetch('https://api.tvmaze.com/shows?page=0')
      shows=[s for s in shows if s.get('premiered')]
      shows=sorted(shows,key=lambda s:s.get('premiered',''),reverse=True)
      tv=norm_tv(shows[:10])
    except Exception: tv=[]
  an=[]
  try: an=norm_jikan(fetch('https://api.jikan.moe/v4/seasons/now?limit=8'))
  except Exception: an=[]
  return tv+an
def row_kdrama(): return resolve_tv(KD_TITLES)
def row_anime():
 try:
  r=norm_jikan(fetch('https://api.jikan.moe/v4/top/anime?limit=16'))
  if r: return r
 except Exception: pass
 try: return fetch_anilist()
 except Exception: return []
def row_movies():
  try: return top_movies(25)
  except Exception: return []
def row_horror(): return resolve_itunes(HORROR_TITLES) or row_horror_static()
ROW_ORDER=['My Library','Trending','Latest','Korean Dramas','Anime','Movies','Horror Films']
def discover():
  rows={}
  rows['My Library']=[meta_for_file(f) for f in media_files()]
  rows['Trending']=row_cached('__trending',86400,row_trending)
  rows['Latest']=row_cached('__latest',86400,row_latest)
  rows['Korean Dramas']=row_cached('__kdrama',86400,row_kdrama)
  rows['Anime']=row_cached('__anime',86400,row_anime)
  rows['Movies']=row_cached('__movies',86400,row_movies)
  rows['Horror Films']=row_cached('__horror',86400,row_horror)
  old=_load_disc()
  for k in ROW_ORDER:
   if k!='My Library' and not rows.get(k) and old.get(k): rows[k]=old[k]
  _save_disc(rows)
  return rows
def catalog_items():
  rows=discover(); items=[]
  for k in ROW_ORDER: items+=rows.get(k,[])
  return items
DISCF=ROOT+'/discover_cache.json'
def _load_disc():
 try: return json.load(open(DISCF))
 except Exception: return {}
def _save_disc(rows):
 try: json.dump(rows,open(DISCF,'w'))
 except Exception: pass
def fetch_anilist():
 q='query{Page(perPage:16){media(sort:TRENDING_DESC,type:ANIME){title{romaji english}'
 q+='coverImage{large}averageScore seasonYear description genres}}}'
 b=json.dumps({'query':q}).encode()
 hd={'User-Agent':'Mozilla/5.0','Content-Type':'application/json'}
 r=urllib.request.Request('https://graphql.anilist.co',data=b,headers=hd)
 with urllib.request.urlopen(r,timeout=20) as h: d=json.loads(h.read().decode('utf-8','ignore'))
 out=[]
 for m in d.get('data',{}).get('Page',{}).get('media',[]) or []:
  ti=m.get('title') or {}
  out.append({'title':ti.get('english') or ti.get('romaji'),'year':m.get('seasonYear'),
  'rating':(m.get('averageScore') or 0)/10 or None,'poster':(m.get('coverImage') or {}).get('large'),
  'overview':strip_html(m.get('description')),'kind':'Anime','source':'AniList','genres':m.get('genres') or []})
 return [x for x in out if x['title'] and x['poster']]
def wiki_poster(t,y):
 k='__wiki_'+t
 if k in CACHE: return CACHE[k]
 for cand in [t,t+' (film)',t+' ('+str(y)+' film)']:
  try:
   d=fetch('https://en.wikipedia.org/api/rest_v1/page/summary/'+urllib.parse.quote(cand))
   u=(d.get('thumbnail') or {}).get('source')
   if u: CACHE[k]=u; save_cache(); return u
  except Exception: pass
 return None
HORROR_YEARS={'Insidious':2010,'The Conjuring':2013,'A Quiet Place':2018,'Hereditary':2018,'The Nun':2018,'It':2017,'Annabelle':2014,
'Insidious: The Red Door':2023,'M3GAN':2022,'Smile':2022,'The Exorcist: Believer':2023,'Resident Evil':2002}
def row_horror_static():
 out=[]
 for t in HORROR_TITLES:
  u=wiki_poster(t,HORROR_YEARS[t])
  if u: out.append({'title':t,'year':HORROR_YEARS[t],'rating':None,'poster':u,'overview':'','kind':'Movie','source':'Wikipedia'})
 return out
def _serve_live(handler,path):
    info=_ffprobe_streams(path)
    v=info.get('video') or {}
    a=info.get('audio') or []
    bits=v.get('bits_per_raw_sample')
    ten=(isinstance(bits,int) and bits>=10)
    if '10le' in (v.get('pix_fmt') or ''):
        ten=True
    w=v.get('width') or 0; h=v.get('height') or 0
    lev=v.get('level') or 0
    code=(v.get('codec_name') or '').lower()
    playable=False
    if code=='h264' and not ten:
        playable=True
    maps=['-map','0:v:0']; inputs=['-i',path]
    if a:
        acode=(a[0].get('codec_name') or '').lower()
        maps+=['-map','0:a:0']
        if acode=='aac':
            ac=['-c:a','copy']
        else:
            ac=['-c:a','aac','-b:a','128k']
    else:
        sib=_find_sibling_audio(path)
        if sib:
            inputs+=['-i',sib]
            maps+=['-map','1:a:0']
            ac=['-c:a','aac','-b:a','128k']
        else:
            ac=[]
    if playable:
        vc=['-c:v','copy']
    else:
        vc=['-c:v','libx264','-preset','ultrafast','-tune','zerolatency','-crf','23']
    if not playable and ((v.get('width') or 0)>1920 or (v.get('height') or 0)>1080): vc+=['-vf','scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2']
    mf='frag_keyframe+empty_moov+default_base_moof'
    cmd=['ffmpeg','-hide_banner','-loglevel','error']
    cmd+=inputs+maps+vc+ac
    cmd+=['-movflags',mf,'-shortest','-f','mp4','-']
    lp=os.path.expanduser('~/moviebox-watch/live.log')
    logf=open(lp,'ab')
    pp=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=logf,stdin=subprocess.DEVNULL)
    handler.send_response(200)
    handler.send_header('Content-Type','video/mp4')
    handler.send_header('Cache-Control','no-cache')
    handler.send_header('Accept-Ranges','none')
    handler.send_header('Connection','close')
    handler.end_headers()
    try:
        while True:
            chunk=pp.stdout.read(262144)
            if not chunk:
                break
            try:
                handler.wfile.write(chunk)
            except (BrokenPipeError,ConnectionResetError):
                break
    finally:
        try:
            pp.kill()
        except Exception:
            pass
        logf.close()

class H(http.server.BaseHTTPRequestHandler):
  def log_message(self,f,*a): open("/home/codespace/moviebox-watch/server.log","a").write(f%a+chr(10))
  def _json(self,obj):
    body=json.dumps(obj).encode(); self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
  def _send_file(self,path,attach=False):
    size=os.path.getsize(path); rng=self.headers.get('Range'); start,end=0,size-1; status=200
    if rng:
      try:
        spec=rng.split('=',1)[1].strip()
        if spec.startswith('-'):
          n=int(spec[1:]); start=max(0,size-n); end=size-1; status=206
        else:
          r=spec.split('-')
          if r[0]: start=int(r[0])
          if len(r)>1 and r[1]: end=int(r[1])
          if r[0] or (len(r)>1 and r[1]): status=206
      except Exception:
        start,end,status=0,size-1,200
    start=max(0,min(start,size-1)); end=max(start,min(end,size-1)); length=end-start+1
    self.send_response(status); self.send_header('Content-Type',mimetypes.guess_type(path)[0] or 'application/octet-stream')
    self.send_header('Accept-Ranges','bytes'); self.send_header('Content-Length',str(length))
    if attach: self.send_header('Content-Disposition','attachment; filename="%s"'%os.path.basename(path))
    if status==206: self.send_header('Content-Range','bytes %d-%d/%d'%(start,end,size))
    self.end_headers()
    with open(path,'rb') as f:
      f.seek(start); left=length
      while left>0:
        chunk=f.read(min(262144,left))
        if not chunk: break
        try: self.wfile.write(chunk)
        except (BrokenPipeError,ConnectionResetError): break
        left-=len(chunk)
  def do_GET(self):
    u=urllib.parse.urlparse(self.path); q=urllib.parse.parse_qs(u.query)
    if u.path=="/api/batch/status":
        subprocess.run(["python3", os.path.join(ROOT, "batchctl.py"), "reconcile"], timeout=15)
        try:
            with open(os.path.join(ROOT, "batch-state.json"), encoding="utf-8") as fh:
                st = json.load(fh)
        except Exception:
            st = {"state": "idle", "title": None, "season": None, "count": None, "targets": [], "current": None, "done": [], "failed": [], "skipped": [], "message": "No batch has run yet."}
        self._json(st)
        return
    if u.path=="/api/batch/log":
        try:
            with open(os.path.join(ROOT, "batch.log"), encoding="utf-8") as fh:
                lines = fh.readlines()[-120:]
        except Exception:
            lines = []
        self._json({"log": "".join(lines)})
        return
    if u.path=='/api/list': self._json(media_files()); return
    if u.path=='/api/downloads': self._json(group_series(downloads_list())); return
    if u.path=="/api/playback":
        try:
            with open(SESSION_FILE) as _f: _sess=json.load(_f)
        except Exception:
            _sess=None
        if _sess and float(_sess.get("until") or 0) > time.time():
            self._json({"session": _sess})
        else:
            self._json({"session": None})
        return
    if u.path=="/api/heartbeat": self._json({"ok": True, "ts": time.time()}); return
    if u.path=='/api/disk': self._json(disk_info()); return
    if u.path=='/api/library': self._json([meta_for_file(f) for f in media_files()]); return
    if u.path=='/api/discover': self._json(discover()); return
    if u.path=='/api/links':
      def rd(p):
        try: return open(os.path.join(ROOT,p)).read().strip()
        except Exception: return ''
      self._json({'watch':rd('tunnel-url.txt'),'app':rd('app-url.txt')}); return
    if u.path=='/api/search':
      query=(q.get('q',[''])[0]).strip()
      if not query: self._json([]); return
      lib=[meta_for_file(f) for f in media_files() if query.lower() in clean_title(f)[0].lower() or query.lower() in f.lower()]
      seen={ (x['title'] or '').lower() for x in lib }
      out=list(lib)
      for x in catalog_items():
        t=(x.get('title') or '').lower()
        if query.lower() in t and t not in seen: out.append(x); seen.add(t)
      for x in search_all(query):
        if (x['title'] or '').lower() not in seen: out.append(x); seen.add((x['title'] or '').lower())
      self._json(out); return
    if u.path=='/api/request':
      title=(q.get('title',[''])[0]).strip()
      if title:
        with open(os.path.join(ROOT,'requests.txt'),'a') as f: f.write(title+'\n')
      self._json({'ok':True}); return
    if u.path=='/proxy':
      url=q.get('url',[''])[0]
      if not url: self.send_error(400); return
      req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0','Referer':url})
      try:
        with urllib.request.urlopen(req) as r:
          self.send_response(200); self.send_header('Content-Type',r.headers.get('Content-Type','application/octet-stream')); self.end_headers()
          while True:
            c=r.read(262144)
            if not c: break
            self.wfile.write(c)
      except Exception as e: self.send_error(502,str(e))
      return
    if u.path.startswith('/live/'):
      name=urllib.parse.unquote(u.path[6:])
      if os.path.basename(name)!=name: self.send_error(400); return
      path=os.path.join(MEDIA,name)
      if os.path.isfile(path): _serve_live(self,path); return
      self.send_error(404); return
    if u.path.startswith('/media/'):
      name=urllib.parse.unquote(u.path[7:])
      if os.path.basename(name)!=name: self.send_error(400); return
      path=os.path.join(MEDIA,name)
      # raw fragment file: steer a fresh play to the packed file when one exists
      # playback session feed: a media request for the session file keeps it alive
      try:
          _sess=None
          if os.path.exists(SESSION_FILE):
              with open(SESSION_FILE) as _sf: _sess=json.load(_sf)
          if _sess:
              _want=str(_sess.get("file") or "")
              _hit=(name==_want)
              if not _hit and name.endswith(".mp4"):
                  _stem=name[:-4]; _i=_stem.rfind(".f")
                  if _i>0 and _stem[_i+2:].isdigit():
                      _hit=(_stem[:_i]+".full.mp4"==_want)
              if _hit:
                  _sess["last_media"]=time.time()
                  _rng=self.headers.get("Range") or ""
                  if (not _rng) or _rng.startswith("bytes=0"):
                      _sess["until"]=max(float(_sess.get("until") or 0), time.time()+float(_sess.get("duration_s") or 0))
                  with open(SESSION_FILE,"w") as _sf: json.dump(_sess,_sf)
      except Exception:
          pass
      packed=None
      if name.endswith('.mp4'):
        stem=name[:-4]
        i=stem.rfind('.f')
        if i>0 and stem[i+2:].isdigit():
          packed=stem[:i]+'.full.mp4'
      if packed and os.path.isfile(os.path.join(MEDIA,packed)):
        rng=self.headers.get('Range') or ''
        if (not rng) or rng.startswith('bytes=0'):
          loc='/media/'+urllib.parse.quote(packed)
          if '1' in q.get('dl',[]): loc+='?dl=1'
          self.send_response(302)
          self.send_header('Location',loc)
          self.end_headers()
          return
      if os.path.isfile(path): self._send_file(path, attach=('1' in q.get('dl',[]))); return
      self.send_error(404); return
    if u.path=='/combo': self._send_file(os.path.join(ROOT,'player','combo.html')); return
    self._send_file(os.path.join(ROOT,'player','terminal.html'))
  def do_POST(self):
    u=urllib.parse.urlparse(self.path)
    if u.path=="/api/playback":
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body = {}
        try:
            fn = str(body.get("file") or "")
            dur = float(body.get("duration_s") or 0)
            until = float(body.get("until") or 0)
            if not fn or not (0 < dur <= 43200) or until <= time.time():
                raise ValueError("bad session")
            sess = {"file": fn, "duration_s": dur, "started": time.time(), "until": until, "via": str(body.get("via") or "page"), "last_media": time.time()}
            tmp = SESSION_FILE + ".tmp"
            with open(tmp, "w") as f: json.dump(sess, f)
            os.replace(tmp, SESSION_FILE)
            self._json({"ok": True, "until": until, "file": fn})
        except Exception as e:
            self._json({"ok": False, "error": str(e)})
        return
    if u.path=="/api/batch/start":
        subprocess.run(["python3", os.path.join(ROOT, "batchctl.py"), "reconcile"], timeout=15)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body = {}
        try:
            st = json.load(open(os.path.join(ROOT, "batch-state.json"), encoding="utf-8"))
        except Exception:
            st = {"state": "idle"}
        if st.get("state") == "running":
            self._json({"ok": False, "error": "a batch is already running"})
            return
        title = str(body.get("title") or "").strip()
        season = int(body.get("season") or 1)
        count = body.get("count") or 5
        language=str(body.get("language") or "hindi").strip().lower()
        if language not in ("hindi", "english"):
            language="hindi"
        if not title:
            self._json({"ok": False, "error": "title is required"})
            return
        newst = {"state": "running", "title": title, "season": season, "count": count, "targets": [], "current": None, "done": [], "failed": [], "skipped": [], "skipped_lang": [], "language": language, "message": "Starting", "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "stop_requested": False}
        tmp = os.path.join(ROOT, "batch-state.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(newst, fh)
        os.replace(tmp, os.path.join(ROOT, "batch-state.json"))
        proc=subprocess.Popen(["python3", os.path.join(ROOT, "batch.py"), "run", title, str(season), str(count), language], cwd=ROOT, start_new_session=True, stdout=open(os.path.join(ROOT, "batch-run.log"), "ab"), stderr=subprocess.STDOUT)
        newst["pid"]=proc.pid
        tmp=os.path.join(ROOT, "batch-state.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh: json.dump(newst, fh)
        os.replace(tmp, os.path.join(ROOT, "batch-state.json"))
        self._json({"ok": True, "state": newst})
        return
    if u.path=="/api/batch/stop":
        try:
            st = json.load(open(os.path.join(ROOT, "batch-state.json"), encoding="utf-8"))
        except Exception:
            st = {"state": "idle"}
        st["stop_requested"] = True
        tmp = os.path.join(ROOT, "batch-state.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        os.replace(tmp, os.path.join(ROOT, "batch-state.json"))
        subprocess.run(["python3", os.path.join(ROOT, "batchctl.py"), "stop"], timeout=20)
        # STOP PATH: restore phone size synchronously, before the response returns.
        with suppress(Exception): subprocess.run(["tmux", "set-option", "-t", "moviebox", "window-size", "smallest"], timeout=5)
        with suppress(Exception): subprocess.run(["tmux", "set-option", "-t", "moviebox", "aggressive-resize", "off"], timeout=5)
        st=json.load(open(os.path.join(ROOT, "batch-state.json"), encoding="utf-8"))
        self._json({"ok": True, "state": st})
        return
    if u.path=='/api/key':
      try:
        n=int(self.headers.get('Content-Length') or 0)
        body=json.loads(self.rfile.read(n).decode('utf-8') or '{}')
      except Exception:
        body={}
      self._json(send_key(body.get('key')))
      return
    if u.path=='/api/delete':
      try:
        n=int(self.headers.get('Content-Length') or 0)
        body=json.loads(self.rfile.read(n).decode('utf-8') or '{}')
      except Exception:
        body={}
      self._json(delete_file(body.get('file')))
      return
    if u.path=="/api/delete-series":
        try:
            n=int(self.headers.get("Content-Length") or 0)
            body=json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body={}
        self._json(delete_series(body.get("title"), body.get("season")))
        return
    if u.path=="/api/shutdown":
        def _stop_codespace():
            time.sleep(2)
            try:
                cs=os.environ.get("WATCHDOG_CODESPACE", "vigilant-umbrella-5v9rvppv99gjf4x94")
                subprocess.run(["gh", "codespace", "stop", "-c", cs], stdout=open(os.path.join(ROOT, "shutdown.log"), "ab"), stderr=subprocess.STDOUT, timeout=180)
            except Exception:
                pass
        threading.Thread(target=_stop_codespace, daemon=True).start()
        self._json({"ok": True, "stopping": True})
        return
    self.send_error(404)
http.server.ThreadingHTTPServer(('0.0.0.0',8000),H).serve_forever()
