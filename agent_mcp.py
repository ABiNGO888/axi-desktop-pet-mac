"""Dependency-free MCP stdio tool. One JSON-RPC message per line, no network listener."""
import json,sys,argparse
import task_notify
TOOL={'name':'axi_notify','description':'Call AXI at real task completion, failure or confirmation request, before the final response. Include the actual concise task title (not just Task completed), source and optional board text. This tool queues a local notification; it does not authorize or complete the task.','inputSchema':{'type':'object','properties':{'status':{'type':'string','enum':list(task_notify.STATUSES)},**{k:{'type':'string','maxLength':n} for k,n in [('source',80),('title',160),('text',120),('summary',500)]}},'required':['status'],'additionalProperties':False}}
DELETE_TOOL={'name':'axi_deleted','description':'File/document deletion animation ONLY, and only for a deletion the user explicitly authorized that has already succeeded. All three arguments are required: target_type="file", success=true, user_authorized=true. Never call for Backspace/Delete keys, text editing, cancelling typing, deleting chat text, removing list items, or a failed/cancelled/unauthorized operation. Cosmetic paper-ball animation only; this tool does not delete files and accepts no filename, path or content.','inputSchema':{'type':'object','properties':{'target_type':{'type':'string','enum':['file']},'success':{'type':'boolean'},'user_authorized':{'type':'boolean'}},"required":["target_type","success","user_authorized"],'additionalProperties':False}}
VERIFY_TOOL={'name':'axi_verify','description':'Return the one-time connection verification code from AXI. This is not a task completion.','inputSchema':{'type':'object','properties':{'token':{'type':'string','minLength':32,'maxLength':32}},'required':['token'],'additionalProperties':False}}
AGENT=None
VERSIONS=('2024-11-05','2025-03-26','2025-06-18','2025-11-25')
def handle(req):
    if not isinstance(req,dict):return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}}
    method=req.get('method');rid=req.get('id');params=req.get('params',{});base={'jsonrpc':'2.0','id':rid}
    if 'id' not in req:return None
    try:
        if method=='initialize':
            v=params.get('protocolVersion');result={'protocolVersion':v if v in VERSIONS else VERSIONS[-1],'capabilities':{'tools':{}},'serverInfo':{'name':'axi-desktop-pet','version':'2.6.17'}}
        elif method=='ping':result={}
        elif method=='tools/list':result={'tools':[TOOL,DELETE_TOOL]+([VERIFY_TOOL] if AGENT else [])}
        elif method=='tools/call':
            try:
                if params.get('name')=='axi_verify':
                    args=params.get('arguments',{})
                    if not AGENT or not isinstance(args,dict) or set(args)!={'token'} or not isinstance(args['token'],str):raise ValueError('請使用新版對應 Agent 的配置及驗證碼')
                    ident=task_notify.verify_call(AGENT,args['token']);return {**base,'result':{'content':[{'type':'text','text':'AXI verification queued: '+ident+' | Agent: '+task_notify.verification(task_notify.ROOT,AGENT).get('name',task_notify.AGENT_NAMES[AGENT])+' | mailbox: '+str(task_notify.ROOT)+' | 等待阿蜥實際舉牌'}],'isError':False}}
                if params.get('name')=='axi_deleted':
                    args=params.get('arguments',{})
                    if (not isinstance(args,dict) or set(args)!={'target_type','success','user_authorized'}
                            or args.get('target_type')!='file' or args.get('success') is not True
                            or args.get('user_authorized') is not True):
                        raise ValueError('axi_deleted 只接受使用者已授權且已成功的檔案刪除事件：target_type=file, success=true, user_authorized=true；不可用於刪除文字、Backspace/Delete 或取消編輯')
                    ident=task_notify.publish_deletion(target_type='file',success=True,user_authorized=True)
                    return {**base,'result':{'content':[{'type':'text','text':'AXI file-deletion animation queued: '+ident}],'isError':False}}
                if params.get('name')!='axi_notify':raise ValueError('unknown tool')
                args=params.get('arguments',{});
                if not isinstance(args,dict) or 'status' not in args or set(args)-set(TOOL['inputSchema']['properties']):raise ValueError('invalid arguments')
                if AGENT and AGENT!='other':args={**args,'source':task_notify.AGENT_NAMES[AGENT]}
                ident=task_notify.publish(**args);result={'content':[{'type':'text','text':'AXI notification queued: '+ident+' | mailbox: '+str(task_notify.ROOT)+' | task: '+(args.get('title') or '(no task title supplied)')+' | desktop: '+task_notify.desktop_status()}],'isError':False}
            except (ValueError,TypeError,OSError) as e:result={'content':[{'type':'text','text':str(e)}],'isError':True}
        else:return {**base,'error':{'code':-32601,'message':'Method not found'}}
        return {**base,'result':result}
    except (AttributeError,TypeError,ValueError):return {**base,'error':{'code':-32602,'message':'Invalid params'}}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--agent',choices=task_notify.AGENT_NAMES);AGENT=parser.parse_args().agent
    sys.stdin.reconfigure(encoding='utf-8');sys.stdout.reconfigure(encoding='utf-8')
    for line in sys.stdin:
        try:reply=handle(json.loads(line))
        except ValueError:reply={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if reply is not None:print(json.dumps(reply,ensure_ascii=False),flush=True)
