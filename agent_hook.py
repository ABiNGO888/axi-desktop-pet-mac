"""Opt-in WorkBuddy Code CLI TaskCompleted hook; no desktop popup interception.
Accepts only explicit TaskCompleted events with a real task title. Never reads transcripts.
"""
import json,sys
import task_notify

def forward(payload, root=task_notify.ROOT):
    if not isinstance(payload,dict) or payload.get('hook_event_name')!='TaskCompleted':
        return None
    task=payload.get('task')
    if not isinstance(task,dict):task={}
    title=next((v.strip() for v in (payload.get('task_subject'),payload.get('task_title'),payload.get('task_name'),task.get('subject'),task.get('title'),task.get('name')) if isinstance(v,str) and v.strip()),'')
    if not title:return None
    return task_notify.publish(root,status='completed',source='WorkBuddy Code',title=title)

if __name__=='__main__':
    try:
        raw=sys.stdin.buffer.read(131073)
        if len(raw)>131072:raise ValueError('oversize hook input')
        ident=forward(json.loads(raw.decode('utf-8')))
        if not ident:print('AXI: ignored non-TaskCompleted or missing task title',file=sys.stderr)
    except (ValueError,TypeError,OSError) as e:
        print('AXI hook: '+str(e),file=sys.stderr)
    # Notification failure must not block Agent task completion.
