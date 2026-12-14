"""Local atomic Agent mailbox. No sockets, no global notification interception."""
from pathlib import Path
import argparse,json,time,uuid,unicodedata,os,secrets,re
ROOT=Path(__file__).resolve().parent/'task_notifications'
DEFAULTS={'completed':'任務已完成！','needs_confirmation':'需要你確認！','failed':'任務遇到問題！'}
STATUSES=tuple(DEFAULTS)
AGENT_NAMES={'workbuddy':'WorkBuddy','codebuddy':'WorkBuddy Code CLI','claude':'Claude Code','codex':'Codex','cursor':'Cursor','doubao':'豆包工作','other':'其他 Agent'}
VERIFY_TTL=900

def _verify_file(root,key):
    if key not in AGENT_NAMES:raise ValueError('unknown Agent')
    return Path(root)/'verification'/ (key+'.json')

def _atomic_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name('.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');tmp.replace(path)

def verification(root,key):
    try:return json.loads(_verify_file(root,key).read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}

def reset_verification(key,root=ROOT):
    """Invalidate a previous test when the MCP configuration is rewritten.
    Remove only this Agent's pending verification event; ordinary task notices stay intact.
    """
    root=Path(root);record=verification(root,key);token=record.get('token','')
    if token:
        for stage in ('claim','queued','painted'):
            try:_stage_file(root,token,stage).unlink(missing_ok=True)
            except OSError:pass
    try:_verify_file(root,key).unlink(missing_ok=True)
    except OSError:pass
    for path in root.glob('*.done') if root.exists() else ():
        try:
            data=json.loads(path.read_text(encoding='utf-8'))
            if data.get('verify_agent')==key:path.unlink(missing_ok=True)
        except (OSError,ValueError,TypeError):pass

def start_verification(key,root=ROOT,name=None):
    record={'agent':key,'token':secrets.token_hex(16),'created':time.time(),'name':(clean(name,48) or AGENT_NAMES[key]) if key=='other' and name else AGENT_NAMES[key]}
    _atomic_json(_verify_file(root,key),record);return record

def _stage_file(root,token,stage):
    if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):raise ValueError('invalid token')
    return Path(root)/'verification'/(token+'.'+stage+'.json')

def verification_state(key,root=ROOT):
    record=verification(root,key)
    if not record:return '尚未驗證'
    for stage,label in [('painted','已驗證：阿蜥已舉牌'),('queued','已收到回執，等待舉牌')]:
        if _stage_file(root,record['token'],stage).exists():return label
    if time.time()-record['created']>VERIFY_TTL:return '驗證逾時，請重新測試'
    return '等待 Agent 實際呼叫'

def verification_current(event,root=ROOT):
    key=event.get('verify_agent');token=event.get('verify_token')
    return key in AGENT_NAMES and bool(token) and verification(root,key).get('token')==token

def verify_call(key,token,root=ROOT):
    record=verification(root,key)
    if not record or not secrets.compare_digest(record['token'],token):raise ValueError('驗證碼不符：請確認 Agent 類型、安裝路徑並重新複製測試指令')
    if time.time()-record['created']>VERIFY_TTL:raise ValueError('驗證碼逾時，請重新測試')
    claim=_stage_file(root,token,'claim')
    try:
        with claim.open('x',encoding='utf-8') as f:f.write('claimed')
    except FileExistsError:raise ValueError('驗證碼已使用；請查看阿蜥狀態或重新測試')
    try:
        ident=_publish(root,status='completed',source=record.get('name',AGENT_NAMES[key]),title='',text='',summary='',verify_agent=key,verify_token=token)
        _atomic_json(_stage_file(root,token,'queued'),{'id':ident,'at':time.time()})
        return ident
    except Exception:
        claim.unlink(missing_ok=True);raise

def mark_verification_painted(root,event):
    if not verification_current(event,root):return False
    try:
        queued=json.loads(_stage_file(root,event['verify_token'],'queued').read_text(encoding='utf-8'))
        if queued.get('id')!=event.get('id'):return False
    except (OSError,ValueError):return False
    path=_stage_file(root,event['verify_token'],'painted')
    if not path.exists():_atomic_json(path,{'id':event['id'],'at':time.time()})
    return True


def clean(value,limit):
    if not isinstance(value,str):raise ValueError('text fields must be strings')
    return ''.join(c for c in value if c=='\n' or unicodedata.category(c) not in ('Cc','Cf','Cs')).strip()[:limit]

def heartbeat(root=ROOT):
    """Local UI liveness hint, never proof of an external Agent connection."""
    root=Path(root)
    try:
        root.mkdir(parents=True,exist_ok=True)
        tmp=root/('.heartbeat-'+uuid.uuid4().hex+'.tmp')
        tmp.write_text(json.dumps({'at':time.time(),'pid':os.getpid(),'version':'2.6.17'}),encoding='utf-8')
        tmp.replace(root/'desktop_heartbeat.json')
    except OSError:pass

def desktop_active(root=ROOT,now=None):
    try:
        data=json.loads((Path(root)/'desktop_heartbeat.json').read_text(encoding='utf-8'))
        age=(time.time() if now is None else now)-float(data['at'])
        return data.get('version')=='2.6.17' and -1<=age<=8
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return False

def desktop_status(root=ROOT):
    return 'active (recent desktop heartbeat)' if desktop_active(root) else 'not observed (desktop may be closed, busy or wrong installation; check mailbox path)'

def receipt(root, stage, event):
    """Latest local-only receipt per stage; diagnostics never block delivery."""
    root=Path(root)
    try:
        root.mkdir(parents=True,exist_ok=True)
        tmp=root/('.receipt-'+uuid.uuid4().hex+'.tmp')
        tmp.write_text(json.dumps({'stage':stage,'at':time.time(),**{k:event.get(k,'') for k in ('id','source','title','status')}},ensure_ascii=False),encoding='utf-8')
        tmp.replace(root/('last_'+stage+'.json'))
    except OSError:pass

def diagnostics(settings, root=ROOT):
    root=Path(root);lines=['通知資料夾：'+str(root),'此安裝目錄桌寵：'+('最近 8 秒有執行訊號' if desktop_active(root) else '未偵測到近期執行訊號（可能未啟動、忙碌或連到其他版本）')]
    for stage,label in [('queued','最近收件'),('displayed','最近開始舉牌'),('acknowledged','最近確認收牌')]:
        try:
            d=json.loads((root/('last_'+stage+'.json')).read_text(encoding='utf-8'))
            lines.append(label+'：'+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(d['at']))+' | '+d['source']+' | '+(d['title'] or '未提供任務名稱')+' | '+d['status']+' | ID '+d['id'])
        except (OSError,ValueError,TypeError,KeyError):lines.append(label+'：尚無紀錄')
    paths=pending(root);enabled=sum(1 for p in paths if (e:=read(p)) and accepted(e,settings))
    lines.append(f'待處理：{len(paths)} 則（允許顯示 {enabled}，被來源/狀態設定過濾 {len(paths)-enabled}）')
    lines.extend(name+'：'+verification_state(key,root) for key,name in AGENT_NAMES.items())
    return '\n'.join(lines)

def publish(root=ROOT,*,status='completed',source='Agent',title='',text='',summary=''):
    return _publish(root,status=status,source=source,title=title,text=text,summary=summary)

def _publish(root,*,status,source,title,text,summary,verify_agent='',verify_token=''):
    if status not in STATUSES:raise ValueError('invalid status')
    data={'id':uuid.uuid4().hex,'status':status,'source':clean(source,80),'title':clean(title,160),'text':clean(text,120),'summary':clean(summary,500),'created':time.time()}
    if verify_agent:data.update(verify_agent=verify_agent,verify_token=verify_token)
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    name=f'{time.time_ns():020d}-{data["id"]}';tmp=root/(name+'.tmp');dest=root/(name+'.done')
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');tmp.replace(dest)
    receipt(root,'queued',data)
    return data['id']

def read(path):
    try:
        with Path(path).open(encoding='utf-8') as f:raw=f.read(8193)
        if len(raw)>8192:return None
        if raw.strip()=='completed':return {'status':'completed','source':'Agent','title':'','text':'','summary':''}
        d=json.loads(raw)
        if not isinstance(d,dict) or d.get('status') not in STATUSES:return None
        if d.get('verify_agent') and not verification_current(d,Path(path).parent):return None
        return {**{k:d[k] for k in ('verify_agent','verify_token') if k in d},**{'status':d['status'],'id':clean(d.get('id',''),80)},**{k:clean(d.get(k,''),n) for k,n in [('source',80),('title',160),('text',120),('summary',500)]}}
    except (OSError,ValueError,UnicodeError,TypeError):return None

def pending(root=ROOT):
    return sorted(p for p in Path(root).glob('*.done') if read(p) is not None)

def acknowledge(paths):
    for p in paths:
        try:
            event=read(p);p.unlink(missing_ok=True)
            if event:receipt(Path(p).parent,'acknowledged',event)
        except OSError:pass

def _short(text, n):
    return text if len(text)<=n else text[:n-1]+'…'

def board_text(event,settings):
    if event.get('verify_agent') in AGENT_NAMES:
        name=clean(event.get('source') or AGENT_NAMES[event['verify_agent']],48).replace('\n',' ').strip()
        return '與\n'+(name or AGENT_NAMES[event['verify_agent']])+'\n連動成功！'
    status=event.get('status','completed')
    label=clean(settings.get('labels',{}).get(status,DEFAULTS.get(status,'任務通知')),120) or DEFAULTS.get(status,'任務通知')
    title=clean(event.get('title',''),160)
    custom=clean(event.get('text',''),120)
    if not title:return custom or label
    # Keep the status and real task name even when custom text is generic.
    title=_short(title.replace('\n',' '),76)
    if custom and title in _short(custom,82):
        return _short(label,36)+'\n'+_short(custom,82)
    body=_short(label,30)+'\n'+title
    if custom and custom not in (label,title) and len(body)<108:
        body+='\n'+_short(custom,119-len(body))
    return body

def board_parts(event,settings):
    """四行任务牌：Agent 名 / 狀態 / 事項 / 補充。

    返回 {'head','title','sub'}：head 画在事项上方的小字（Agent + 状态），
    title 是牌子正中的大字（完成的事情），sub 是下方一行补充。
    """
    if event.get('verify_agent') in AGENT_NAMES:
        return {'head':'','title':board_text(event,settings),'sub':''}
    status=event.get('status','completed')
    label=clean(settings.get('labels',{}).get(status,DEFAULTS.get(status,'任務通知')),120) or DEFAULTS.get(status,'任務通知')
    title=clean(event.get('title',''),160).replace('\n',' ').strip()
    custom=clean(event.get('text',''),120).replace('\n',' ').strip()
    source=clean(event.get('source') or 'Agent',48).replace('\n',' ').strip() or 'Agent'
    head=source+'\n'+_short(label,36)
    if not title:
        return {'head':head,'title':_short(custom,82) or label,'sub':''}
    title=_short(title,76)
    if custom and title in _short(custom,82):
        return {'head':head,'title':title,'sub':_short(custom,82)}
    sub=_short(custom,82) if custom and custom not in (label,title) else ''
    return {'head':head,'title':title,'sub':sub}

def speech_text(event,settings,language='zh'):
    if event.get('verify_agent') in AGENT_NAMES:
        name=clean(event.get('source') or AGENT_NAMES[event['verify_agent']],48).replace('\n',' ').strip() or AGENT_NAMES[event['verify_agent']]
        return 'Connected to '+name+'!' if language=='en' else '與 '+name+' 連動成功！'
    source=event.get('source') or 'Agent'
    title=clean(event.get('title',''),160)
    if language=='en':
        state={'completed':'finished','needs_confirmation':'needs your confirmation for','failed':'encountered a problem with'}[event['status']]
        return source+' '+state+' '+(_short(title,100) or 'the task')+'.'
    if title:
        state={'completed':'完成啦！','needs_confirmation':'需要你確認！','failed':'遇到問題了！'}[event['status']]
        # 不念来源（WorkBuddy 之类英文名会被 TTS 拼成字母），只念牌面上的事项。
        return '「'+_short(title,100)+'」'+state
    return board_text(event,settings)

def accepted(event,settings):
    if event.get('verify_agent') in AGENT_NAMES:return True # explicitly requested test, independent of routine filters
    source=event.get('source','').lower().replace(' ','')
    source=source.replace('workbody','workbuddy')
    key='workbuddy' if 'workbuddy' in source else 'claude' if 'claude' in source else 'codex' if 'codex' in source else 'other'
    return settings.get('statuses',{}).get(event['status'],True) and settings.get('sources',{}).get(key,True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Queue an AXI local task notification')
    parser.add_argument('event',choices=STATUSES);parser.add_argument('--source',default='Agent');parser.add_argument('--title',default='');parser.add_argument('--text',default='');parser.add_argument('--summary',default='');args=parser.parse_args()
    print('AXI: notification queued: '+publish(status=args.event,source=args.source,title=args.title,text=args.text,summary=args.summary))

# File-deletion animation mailbox. It is intentionally separate from keyboard pulses
# and task-completion signs. Never store filenames, paths or file contents.
def publish_deletion(root=ROOT, *, target_type=None, success=False, user_authorized=False):
    # The animation is a narrow acknowledgement for an explicitly authorized,
    # successfully completed file/document deletion. Text editing is never a source.
    if target_type != 'file' or success is not True or user_authorized is not True:
        raise ValueError('only a user-authorized, successfully deleted file/document can trigger this animation')
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    ident=uuid.uuid4().hex
    payload={'id':ident,'event':'file_deleted','target_type':'file','success':True,'user_authorized':True,'created':time.time()}
    tmp=root/(ident+'.delete.tmp');tmp.write_text(json.dumps(payload),encoding='utf-8');tmp.replace(root/(ident+'.delete'))
    return ident

def consume_deletions(root=ROOT):
    found=False;now=time.time()
    for path in Path(root).glob('*.delete'):
        try:
            payload=json.loads(path.read_text(encoding='utf-8'))
            age=now-float(payload.get('created',0))
            valid=(payload.get('event')=='file_deleted' and payload.get('target_type')=='file'
                   and payload.get('success') is True and payload.get('user_authorized') is True and -1<=age<=30)
            found=found or valid
            path.unlink()
        except (OSError,ValueError,TypeError,AttributeError):
            try:path.unlink(missing_ok=True)
            except OSError:pass
    return found
