"""Defer heavy declarations per Work turn, after the host has applied its permissions."""
import json
import re

PACKS = {
    'files': ('read_file', 'read_range', 'list_dir', 'grep', 'find_files', 'file_outline',
              'read_pdf', 'view_image', 'office_list', 'office_read', 'artifact_read', 'artifact_grep'),
    'web': ('public_search', 'web_search', 'fetch_url'),
    'analysis': ('evaluate_math', 'calculator', 'summarize_numbers', 'unit_convert', 'plot_chart'),
    'report': ('create_document', 'create_spreadsheet', 'create_slides', 'write_file', 'file_export',
               'office_create', 'office_apply', 'office_export', 'office_render', 'office_read', 'office_list'),
}
_DEFERRED = {n for entries in PACKS.values() for n in entries}
_TRIGGERS = {
    'files': r'\bpdf\b|\.pdf|附件|工作区|本地|文件夹|读表|读取|[.](?:docx|xlsx|csv)|attached|workspace',
    'web': r'https?://(?!doi\.org/)|网页|官方网站|官网|联网搜索|全文|full[ -]?text|search the web',
    'analysis': r'绘图|画图|制图|图表|散点|折线|可视化|单位换算|plot|chart|convert units',
    'report': r'导出|保存|生成.{0,8}(?:报告|文档|表格)|写入|演示文稿|幻灯片|电子表格|(?:\b|\.)(?:pptx?|docx?|xlsx?|csv|pdf报告|excel|word|bib)\b|export|save as',
}


class ScienceTurn:
    def __init__(self, local, messages, chat_mode):
        self.enabled = not chat_mode and local.get('keystone_science_search', (None,None))[1] == ('science','science_search')
        self.active = set()
        self.changed = False
        if not self.enabled:
            return
        latest = next((m for m in reversed(messages) if m.role == 'user'), None)
        text = (getattr(latest, 'user_text', None) or getattr(latest, 'content', '') or '')[:6000]
        self.active = {k for k, pattern in _TRIGGERS.items() if re.search(pattern, text, re.I)}
        if getattr(latest,'attachment_names',None) or getattr(latest,'work_pngs',None):
            self.active.add('files')

    def select(self, rows):
        self.changed = False
        if not self.enabled or not any(r['function']['name']=='keystone_science_search' for r in rows):
            return rows
        allowed = {n for group in self.active for n in PACKS[group]}
        hidden = _DEFERRED - allowed
        return [r for r in rows if r['function']['name'].removeprefix('keystone_') not in hidden]

    def activate(self, args, response, rows):
        if not self.enabled or not response.get('ok') or args.get('group') not in PACKS:
            return
        group = args['group']
        # Only advertise tools actually granted to this turn. Never rediscover via the gateway.
        names = sorted(r['function']['name'] for r in rows or ()
                       if r['function']['name'].removeprefix('keystone_') in PACKS[group])
        if names and group not in self.active:
            self.active.add(group)
            self.changed = True
        response['content'] = json.dumps({'group':group,'available_next_round':names,
            'notice':'按下一轮提供的参数规格调用。' if names else '此组没有已授权并启用的工具。'},ensure_ascii=False)
