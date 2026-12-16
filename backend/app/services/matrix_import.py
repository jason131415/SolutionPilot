"""Bounded matrix preview and atomic, source-preserving requirement import."""
import csv
import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from app.models.customer_input import CustomerInput
from app.models.requirement import Requirement
from app.models.requirement_review import RequirementReviewEvent
from app.services.inputs import MAX_UPLOAD_BYTES, _decode_text, _guard_docx_decompressed_size
from app.services.context_revision import lock_project_context, touch_project_context
from app.services.requirements import _last_code_number, requirement_analysis_lock

MAX_ROWS = 2000
MAX_COLS = 50

def parse(name, data):
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, '文件超过上传限制')
    ext = Path(name).suffix.lower()
    sheets = []
    if ext == '.csv':
        text = _decode_text(data).lstrip('\ufeff')
        csv.field_size_limit(MAX_UPLOAD_BYTES)
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        sheets = [('CSV', csv.reader(io.StringIO(text), dialect))]
    elif ext == '.xlsx':
        if not data.startswith(b'PK\x03\x04'):
            raise HTTPException(415, 'XLSX 文件签名不匹配')
        _guard_docx_decompressed_size(data)
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
        if len(book.worksheets) > 20:
            book.close()
            raise HTTPException(413, '最多支持20个工作表')
        sheets = [(s.title, s.iter_rows(values_only=True)) for s in book.worksheets]
    else:
        raise HTTPException(415, '需求矩阵仅支持 XLSX/CSV')
    output, total = [], 0
    try:
        for title, iterator in sheets:
            rows = []
            for number, values in enumerate(iterator, 1):
                if number > MAX_ROWS + 1 or len(values) > MAX_COLS:
                    raise HTTPException(413, '矩阵每表最多2000行、50列')
                values = ['' if v is None else str(v) for v in values]
                if any(v.startswith('=') for v in values):
                    raise HTTPException(422, '矩阵含公式，请核对后导出为纯值再导入')
                if any(values):
                    rows.append({'row': number, 'values': values})
                    total += 1
                if total > MAX_ROWS + 20:
                    raise HTTPException(413, '单次最多2000条需求')
            if rows:
                output.append({'name': title, 'headers': rows[0]['values'], 'rows': rows[1:]})
    finally:
        if ext == '.xlsx':
            book.close()
    if not output:
        raise HTTPException(422, '未发现非空表格')
    return {'sha256': hashlib.sha256(data).hexdigest(), 'sheets': output}

def import_matrix(db, pid, name, data, mapping, actor):
    parsed = parse(name, data)
    if not isinstance(mapping, dict) or not mapping:
        raise HTTPException(422, '请明确选择工作表和字段映射')
    selected = []
    for sheet in parsed['sheets']:
        if sheet['name'] not in mapping:
            continue
        fields = mapping[sheet['name']]
        if not isinstance(fields, dict) or set(fields) - {'title', 'description', 'module'}:
            raise HTTPException(422, '字段映射不合法')
        for field in ('title', 'description'):
            index = fields.get(field)
            if type(index) is not int or index < 0 or index >= len(sheet['headers']):
                raise HTTPException(422, '必须映射有效的标题和正文列')
        if fields['title'] == fields['description']:
            raise HTTPException(422, '标题和正文应选择不同的列')
        for row in sheet['rows']:
            def cell(key):
                i = fields.get(key)
                return row['values'][i].strip() if type(i) is int and 0 <= i < len(row['values']) else ''
            title, description, module = cell('title'), cell('description'), cell('module')
            if not title or not description:
                raise HTTPException(422, f"{sheet['name']} 第{row['row']}行标题或正文为空，未写入任何需求")
            title = f'{module} · {title}' if module else title
            if len(title) > 500:
                raise HTTPException(422, '需求标题超过500字符')
            selected.append((sheet['name'], row, title, description))
    if not selected:
        raise HTTPException(422, '所选工作表没有需求')
    # Stable raw source, independent of mapping: re-import with changed mapping
    # cannot silently duplicate the same file. Correct a bad mapping before commit.
    content = '矩阵SHA256=' + parsed['sha256'] + '\n' + '\n'.join(json.dumps({'sheet': s['name'], **r}, ensure_ascii=False) for s in parsed['sheets'] for r in s['rows'])
    with requirement_analysis_lock(db, pid):
        lock_project_context(db, pid)
        existing = db.scalar(select(CustomerInput).where(CustomerInput.project_id == pid, CustomerInput.content == content))
        if existing:
            return {'created': 0, 'duplicates': len(selected), 'source_id': existing.id, 'message': '重复文件，未重复写入'}
        source = CustomerInput(id=str(uuid4()), project_id=pid, type='text', title=Path(name).stem[:200], file_name=name[:255], content=content, source='customer')
        db.add(source)
        start = _last_code_number(db, pid)
        known = set(db.execute(select(Requirement.title, Requirement.description).where(Requirement.project_id == pid)).all())
        changes, duplicates = [], 0
        for sheet, row, title, description in selected:
            key = (title, description)
            if key in known:
                duplicates += 1
                # Preserve the duplicate row in source; never silently delete evidence.
                continue
            known.add(key)
            rid = str(uuid4())
            quote = json.dumps({'sheet': sheet, **row}, ensure_ascii=False)
            code = f'RQ-{start + len(changes) + 1:03d}'
            db.add(Requirement(id=rid, project_id=pid, code=code, title=title, description=description, source_type='customer_input', source_id=source.id, source_quote=quote, status='proposed', category='functional', priority='P1', confidence=1.0))
            changes.append({'id': rid, 'code': code, 'before': None, 'after': 'proposed', 'sheet': sheet, 'row': row['row']})
        epoch = touch_project_context(db, pid, 'customer_input')
        db.flush()
        for r in db.scalars(select(Requirement).where(Requirement.id.in_([c['id'] for c in changes]))):
            r.freshness_epoch = epoch
        db.add(RequirementReviewEvent(project_id=pid, actor_id=actor, request_id=str(uuid4()), action='matrix_import', details={'changes': changes, 'succeeded': len(changes), 'failed': 0, 'duplicates': duplicates, 'sha256': parsed['sha256'], 'mapping': mapping}))
        db.commit()
        return {'created': len(changes), 'duplicates': duplicates, 'source_id': source.id, 'message': '已保留工作表、行号和原始单元格；重复条目保留在来源中，未重复写入需求'}
