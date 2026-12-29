"""Preview local, authorized write arguments without executing them or exporting file text."""
import hashlib
from revon.secrets import assert_public_path, read_public_bytes, redact
from .local_tool_runtime import workspace_path, ToolFailure
from .card_protocol import diff_lines


def _read(root,name):
    path=workspace_path(root,name)
    assert_public_path(path)
    if not path.exists():return '',None
    if not path.is_file() or path.stat().st_size>64000:raise ValueError()
    data=read_public_bytes(path,root=root,limit=64000)
    if b'\0' in data or len(data)>64000:raise ValueError()
    return data.decode('utf-8').replace('\r\n','\n').replace('\r','\n'), hashlib.sha256(data).hexdigest()


def preview(root,tool,args):
    if tool not in ('write_file','edit_file','apply_patch','delete_file') or not isinstance(args,dict):
        return '',{}
    try:
        rows=(args.get('patches') or args.get('edits')) if tool=='apply_patch' else [args]
        if not isinstance(rows,list) or not 1<=len(rows)<=24:raise ValueError()
        before,after,stamps={},{},{}
        for row in rows:
            path=row['path']
            if path not in before:
                before[path],stamps[path]=_read(root,path)
                after[path]=before[path]
            text=after[path]
            if tool=='write_file':
                after[path]=(text if row.get('append') else '')+row['content']
            elif tool=='delete_file':
                after[path]=''
            elif row.get('old'):
                if tool=='edit_file' and any(row.get(k) is not None for k in ('start_line','end_line')):raise ValueError()
                old=row['old']
                if not text.count(old) or (not row.get('replace_all') and text.count(old)!=1):
                    raise ValueError()
                after[path]=text.replace(old,row['new'],-1 if row.get('replace_all') else 1)
            else:
                if tool!='edit_file' or not ('start_line' in row or 'end_line' in row):raise ValueError()
                lines=text.splitlines(keepends=True)
                start,end=row.get('start_line',1),row.get('end_line',len(lines))
                if not 1<=start<=end<=len(lines):raise ValueError()
                new=row['new']
                after[path]=''.join(lines[:start-1])+new+('\n' if new and not new.endswith('\n') else '')+''.join(lines[end:])
            if len(after[path])>64000 or len(after[path].splitlines())>1800:raise ValueError()
        result='\n'.join('--- '+name+'\n+++ '+name+'\n'+diff_lines(before[name],after[name])
                         for name in before if before[name]!=after[name])
        if len(result)>125000:raise ValueError()
        return redact(result),stamps
    except (ValueError,KeyError,TypeError,RuntimeError,OSError,ToolFailure):
        return '',{}


def ask(approve,root,title,args,cancel):
    display,versions=preview(root,title,args)
    if not display:return approve(title,args,cancel)
    if not approve(title,args,cancel,preview=display):return False
    try:
        if any(_read(root,name)[1]!=stamp for name,stamp in versions.items()):
            raise ValueError()
    except (ValueError,RuntimeError,OSError,ToolFailure):
        raise PermissionError('等待批准时文件已变化，请重新核对差异。') from None
    return True
