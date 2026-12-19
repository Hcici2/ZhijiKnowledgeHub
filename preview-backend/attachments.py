from contextlib import closing
from hashlib import file_digest
from pathlib import Path
from threading import Lock
from uuid import uuid4
from zipfile import ZipFile
import json
import os
import re
import shutil
import sqlite3
import tempfile

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask


MAX_BYTES = 250 * 1024 * 1024
MAX_ZIP_FILES = 50
PREVIEW_TYPES = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
    '.gif': 'image/gif', '.webp': 'image/webp', '.pdf': 'application/pdf',
    '.mp4': 'video/mp4', '.webm': 'video/webm',
}

def stored_name(row):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', row['name']).rstrip(' .')
    extension = Path(name).suffix
    stem = name[:-len(extension)] if extension else name
    extension = extension.encode()[:40].decode(errors='ignore')
    stem = stem.encode()[:160].decode(errors='ignore').rstrip(' .')
    return (stem or '附件') + '-' + row['id'] + extension


def stored_file(directory, row):
    named = directory / stored_name(row)
    return named if named.exists() else directory / row['id']


def same_bytes(source, target):
    with source.open('rb') as original, target.open('rb') as copied:
        return file_digest(original, 'sha256').digest() == file_digest(copied, 'sha256').digest()


def init_attachments(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS attachments (
        id TEXT PRIMARY KEY, record_id INTEGER REFERENCES records(id) ON DELETE SET NULL,
        name TEXT NOT NULL, size INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        trashed_at TEXT
    )""")
    if 'trashed_at' not in {column[1] for column in conn.execute('PRAGMA table_info(attachments)')}:
        conn.execute('ALTER TABLE attachments ADD COLUMN trashed_at TEXT')
    conn.execute('CREATE INDEX IF NOT EXISTS attachments_record ON attachments(record_id)')
    conn.execute('CREATE TABLE IF NOT EXISTS attachment_storage (id INTEGER PRIMARY KEY CHECK(id=1), path TEXT NOT NULL)')
    conn.execute("""CREATE TABLE IF NOT EXISTS attachment_checks(
        id TEXT PRIMARY KEY REFERENCES attachments(id) ON DELETE CASCADE, sha256 TEXT NOT NULL)""")


def sync_references(db):
    """Read protocol file references, including superseded changes and unresolved conflicts."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, column in (('sync_files','files'),('sync_changes','files'),('sync_conflicts','doc'),
                          ('sync_obj','doc'),('sync_obj_pending','body')):
        if table not in tables:
            continue
        where = " WHERE kind='history'" if table == 'sync_obj' else ''
        for (raw,) in db.execute(f"SELECT {column} FROM {table}{where}"):
            doc = json.loads(raw)
            parts = doc if column == 'files' else doc.get('document',doc).get('files',[])
            for item in parts:
                digest = item['hash']
                if not re.fullmatch(r'[0-9a-f]{64}',digest):
                    raise ValueError('同步附件摘要无效')
                yield item['id'].replace('-','').lower(), digest


def portable_copy(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'attachment_storage' in tables:
        db.execute("DELETE FROM attachment_storage")
    if 'sync_devices' in tables:
        # A portable backup must not grant access to a previously paired device.
        db.execute("UPDATE sync_devices SET token_hash=NULL")


def _copy_checked(archive, member, path, size, expected):
    from hashlib import sha256
    digest = sha256()
    total = 0
    with path.open('rb') as src, archive.open(member,'w',force_zip64=True) as dst:
        for block in iter(lambda:src.read(1024*1024), b''):
            total += len(block)
            if total > size:
                raise ValueError('附件大小异常')
            digest.update(block)
            dst.write(block)
    actual = digest.hexdigest()
    if total != size or any(actual != value for value in expected):
        raise ValueError('附件校验失败，请保留原件并检查已有备份')
    return actual


def _installed_baseline(data):
    # Only an installed profile declares both sibling folders. Preview and
    # standalone copies must never consult a different library's configuration.
    backups = os.environ.get("ZHIJI_BACKUP_DIR")
    if not backups or data.name != "data" or Path(backups).resolve() != data.resolve().parent / "backups":
        return {}
    manifest = data.resolve().parent / "config" / "attachment-hashes.json"
    if manifest.resolve() != manifest:
        raise ValueError("附件校验清单位置无效")
    if not manifest.exists():
        return {}
    known = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(known,dict) or any(not isinstance(v,str) or not re.fullmatch("[0-9a-f]{64}",v)
                                         for v in known.values()):
        raise ValueError("附件校验清单无效")
    return known


def archive_originals(db, archive, data, source, rows, *, baseline=None, approvals=()):
    """One archive contract for settings and installer. No disk credentials or orphan cache files."""
    known = _installed_baseline(data) if baseline is None else dict(baseline)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='attachment_checks'").fetchone():
        for key,h in db.execute('SELECT id,sha256 FROM attachment_checks'):
            if known.setdefault(key,h) != h:
                raise ValueError('附件校验基线冲突')
    refs = {}
    for key,h in sync_references(db):
        if refs.setdefault(key,h) != h:
            raise ValueError('同一附件标识关联多个摘要')
    missing, hashes = [], {}
    for row in rows:
        key = row['id']
        name = stored_name(row)
        original = stored_file(source,row)
        if (Path(name).name != name or original.resolve().parent != source.resolve()
                or original.is_symlink()):
            raise ValueError('附件路径无效')
        if not original.exists():
            identity = {k:row[k] for k in ('id','record_id','name','size')}
            approved = next((item for item in approvals if item.get('attachment') == identity
                             and item.get('reason') and item.get('confirmed_at')),None)
            if approved is None:
                raise ValueError('缺少未确认的附件原件')
            missing.append(approved)
            continue
        expected = [v for v in (known.get(key),refs.get(key.replace('-','').lower())) if v is not None]
        hashes[key] = _copy_checked(archive,'attachments/'+name,original,row['size'],expected)
    # On cold restore original-backed blobs can be rebuilt. Archive history-only bytes once.
    cached = sorted(set(refs.values()) - set(hashes.values()))
    for digest in cached:
        blob = data.resolve() / 'blobs' / digest
        if blob.resolve() != blob or blob.stat().st_size > 256*1024*1024:
            raise ValueError('历史附件缓存无效')
        _copy_checked(archive,'blobs/'+digest,blob,blob.stat().st_size,[digest])
    archive.writestr('attachment-integrity.json',json.dumps(
        {'sha256':hashes,'missing':missing,'cached':cached},ensure_ascii=False))
    return hashes, missing


def attach_files(conn, record_id, ids):
    ids = list(dict.fromkeys(ids))
    if not ids:
        return
    markers = ','.join('?' for _ in ids)
    updated = conn.execute(
        f'UPDATE attachments SET record_id=? WHERE record_id IS NULL AND trashed_at IS NULL AND id IN ({markers})',
        [record_id, *ids],
    )
    if updated.rowcount != len(ids):
        raise HTTPException(409, '有附件已关联到其他笔记或找不到，请重新选择。')


class StorageLocation(BaseModel):
    path: str = Field(max_length=1024)


def attachment_router(get_db, require_session, data_dir, db_path):
    router = APIRouter(prefix='/api', dependencies=[Depends(require_session)])
    lock = Lock()
    default_root = data_dir / 'attachments'

    def root(conn):
        row = conn.execute('SELECT path FROM attachment_storage WHERE id=1').fetchone()
        return Path(row['path']) if row else default_root

    def finish_upload(path, name, size):
        key = uuid4().hex
        with lock:
            target = None
            created = False
            try:
                with get_db() as conn:
                    directory = root(conn)
                    directory.mkdir(parents=True, exist_ok=True)
                    target = directory / stored_name({'id': key, 'name': name})
                    with path.open('rb') as source, target.open('xb') as output:
                        created = True
                        shutil.copyfileobj(source, output)
                    with target.open("rb") as stored:
                        digest = file_digest(stored, "sha256").hexdigest()
                    conn.execute('INSERT INTO attachments(id,name,size) VALUES (?,?,?)', (key, name, size))
                    conn.execute("INSERT INTO attachment_checks VALUES (?,?)",(key,digest))
            except (OSError, sqlite3.Error) as error:
                if created and target:
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        pass
                raise HTTPException(507, '无法保存附件，请检查存储目录和磁盘空间。') from error
        return {'id': key, 'name': name, 'size': size}

    @router.post('/attachments', status_code=201)
    async def upload(request: Request, name: str):
        name = name.replace('\\', '/').rsplit('/', 1)[-1].strip()
        if not name or len(name) > 240 or any(ord(char) < 32 for char in name):
            raise HTTPException(400, '文件名无效或过长。')
        size = 0
        with tempfile.TemporaryDirectory(dir=data_dir) as staging:
            path = Path(staging) / 'upload'
            with path.open('wb') as output:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(413, '单个附件不能超过 250 MB。')
                    output.write(chunk)
            return await run_in_threadpool(finish_upload, path, name, size)

    @router.get('/attachments')
    def list_files(record_id: int | None = None, trash: bool = False):
        filters = 'a.trashed_at IS NOT NULL' if trash else 'a.trashed_at IS NULL'
        if record_id is not None:
            filters += ' AND a.record_id=?'
        with get_db() as conn:
            rows = conn.execute(f"""SELECT a.*, r.deleted_at, r.note_date,
                COALESCE(NULLIF(TRIM(r.title), ''), substr(r.content,1,60)) AS record_title
                FROM attachments a LEFT JOIN records r ON a.record_id=r.id
                WHERE {filters} ORDER BY COALESCE(a.trashed_at, a.created_at) DESC, a.id DESC""",
                (record_id,) if record_id is not None else ()).fetchall()
        return {'attachments': [dict(row) for row in rows]}

    @router.get('/attachments/download')
    def download_selected(ids: list[str] = Query(...)):
        keys = list(dict.fromkeys(ids))
        if not keys or len(keys) > MAX_ZIP_FILES or any(not re.fullmatch(r'[a-f0-9]{32}', key) for key in keys):
            raise HTTPException(400, '请选择 1 到 50 个有效附件。')
        folder = tempfile.TemporaryDirectory(dir=data_dir)
        archive_path = Path(folder.name) / 'selected.zip'
        try:
            with lock, get_db() as conn:
                markers = ','.join('?' for _ in keys)
                rows = {row['id']: row for row in conn.execute(
                    f'SELECT * FROM attachments WHERE trashed_at IS NULL AND id IN ({markers})', keys
                )}
                if len(rows) != len(keys):
                    raise HTTPException(404, '有附件已移入回收站或不存在，请刷新后重新选择。')
                if sum(row['size'] for row in rows.values()) > MAX_BYTES:
                    raise HTTPException(413, '每次最多下载 250 MB，请分批选择。')
                directory = root(conn)
                used = set()
                with ZipFile(archive_path, 'w') as archive:
                    for key in keys:
                        row = rows[key]
                        source = stored_file(directory, row)
                        if source.stat().st_size != row['size']:
                            raise OSError('attachment size mismatch')
                        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', row['name']).strip(' .') or '附件'
                        extension = Path(name).suffix
                        stem = name[:-len(extension)] if extension else name
                        if re.fullmatch(r'(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])', stem.split('.')[0], re.I):
                            stem = '_' + stem
                        candidate = stem + extension
                        counter = 2
                        while candidate.casefold() in used:
                            candidate = f'{stem} ({counter}){extension}'
                            counter += 1
                        used.add(candidate.casefold())
                        archive.write(source, candidate)
        except HTTPException:
            folder.cleanup()
            raise
        except OSError as error:
            folder.cleanup()
            raise HTTPException(409, '无法打包附件，请检查文件和磁盘空间。') from error
        return FileResponse(archive_path, media_type='application/zip', filename='知己附件.zip',
                            background=BackgroundTask(folder.cleanup))

    @router.delete('/records/{record_id}/attachments/{key}')
    def detach_file(record_id: int, key: str):
        with lock, get_db() as conn:
            updated = conn.execute("""
                UPDATE attachments SET record_id=NULL
                WHERE id=? AND record_id=? AND trashed_at IS NULL
                AND EXISTS (SELECT 1 FROM records WHERE id=? AND deleted_at IS NULL)
            """, (key, record_id, record_id))
            if not updated.rowcount:
                raise HTTPException(404, '找不到这篇笔记中可解除关联的附件。')
        return {'success': True}

    @router.post('/attachments/{key}/trash')
    def trash_file(key: str):
        with lock, get_db() as conn:
            updated = conn.execute('UPDATE attachments SET trashed_at=CURRENT_TIMESTAMP WHERE id=? AND trashed_at IS NULL', (key,))
            if not updated.rowcount:
                raise HTTPException(404, '找不到可移入回收站的附件。')
        return {'success': True}

    @router.post('/attachments/{key}/restore')
    def restore_file(key: str):
        with lock, get_db() as conn:
            updated = conn.execute('UPDATE attachments SET trashed_at=NULL WHERE id=? AND trashed_at IS NOT NULL', (key,))
            if not updated.rowcount:
                raise HTTPException(404, '附件不在回收站。')
        return {'success': True}

    @router.delete('/attachments/{key}')
    def purge_file(key: str):
        with lock, get_db() as conn:
            row = conn.execute('SELECT id, name FROM attachments WHERE id=? AND trashed_at IS NOT NULL', (key,)).fetchone()
            if not row:
                raise HTTPException(409, '请先将附件移入回收站。')
            try:
                stored_file(root(conn), row).unlink(missing_ok=True)
            except OSError as error:
                raise HTTPException(409, '无法删除附件文件，请关闭正在使用它的程序后重试。') from error
            conn.execute('DELETE FROM attachments WHERE id=?', (key,))
        return {'success': True}

    @router.get('/attachments/{key}/file')
    def serve_file(key: str, preview: bool = False, trash: bool = False):
        with get_db() as conn:
            row = conn.execute('SELECT * FROM attachments WHERE id=? AND (trashed_at IS NOT NULL)=?', (key, trash)).fetchone()
            if not row:
                raise HTTPException(404, '附件不存在。')
            path = stored_file(root(conn), row)
        if not path.is_file():
            raise HTTPException(404, '附件文件找不到，请检查存储位置。')
        media = PREVIEW_TYPES.get(Path(row['name']).suffix.lower()) if preview else None
        return FileResponse(path, media_type=media or 'application/octet-stream', filename=row['name'],
                            content_disposition_type='inline' if media else 'attachment',
                            headers={'X-Content-Type-Options': 'nosniff'})

    @router.get('/settings/attachment-storage')
    def get_storage():
        with get_db() as conn:
            return {'path': str(root(conn)), 'default_path': str(default_root)}

    @router.get('/settings/attachment-folders')
    def browse_folders(path: str = Query('', max_length=1024)):
        if not path:
            roots = os.listdrives() if os.name == 'nt' else [os.path.abspath(os.sep)]
            return {'path': '', 'parent': '', 'folders': [{'name': root, 'path': root} for root in roots]}
        directory = Path(path)
        if not directory.is_absolute() or directory.drive.startswith('\\'):
            raise HTTPException(400, '请选择本地磁盘上的文件夹。')
        try:
            with os.scandir(directory) as entries:
                folders = [
                    {'name': entry.name, 'path': entry.path}
                    for entry in entries if entry.is_dir(follow_symlinks=False)
                ]
        except (OSError, ValueError) as error:
            raise HTTPException(400, '无法打开这个文件夹，请检查磁盘和访问权限。') from error
        return {
            'path': str(directory),
            'parent': str(directory.parent) if directory.parent != directory else '',
            'folders': sorted(folders, key=lambda folder: folder['name'].casefold()),
        }

    @router.put('/settings/attachment-storage')
    def change_storage(settings: StorageLocation):
        raw_path = settings.path.strip()
        if raw_path.startswith('"') and raw_path.endswith('"'):
            raw_path = raw_path[1:-1].strip()
        if settings.path.strip() and not raw_path:
            raise HTTPException(400, '请输入要切换到的本地文件夹路径。')
        requested = Path(raw_path) if raw_path else default_root
        if not requested.is_absolute() or requested.drive.startswith('\\'):
            raise HTTPException(400, '请输入本地文件夹的完整路径。')
        with lock, get_db() as conn:
            current = root(conn).resolve()
            try:
                destination = requested.resolve()
            except (OSError, ValueError, RuntimeError) as error:
                raise HTTPException(400, '无法访问这个文件夹，请检查路径和权限。') from error
            if (not destination.is_relative_to(data_dir.resolve()) and
                    conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_changes'").fetchone()):
                raise HTTPException(409, '此资料库已启用设备同步。请选择资料库内的附件文件夹，或使用默认目录。原件未移动。')
            in_place = destination == current
            rows = conn.execute('SELECT id, name FROM attachments').fetchall()
            created = []
            cleanup = set()
            try:
                destination.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryFile(dir=destination):
                    pass
                for row in rows:
                    source = stored_file(current, row)
                    target = destination / stored_name(row)
                    legacy_target = destination / row['id']
                    if target.is_symlink():
                        raise OSError('destination is a symbolic link')
                    if legacy_target != source and legacy_target.exists():
                        if legacy_target.is_symlink() or not same_bytes(source, legacy_target):
                            raise OSError('legacy destination conflict')
                        cleanup.add(legacy_target)
                    if source == target:
                        continue
                    if target.exists():
                        if not same_bytes(source, target):
                            raise OSError('destination conflict')
                    else:
                        with source.open('rb') as original, target.open('xb') as copied:
                            created.append(target)
                            shutil.copyfileobj(original, copied)
                        if not same_bytes(source, target):
                            raise OSError('verification failure')
                    cleanup.add(source)
                if not in_place:
                    conn.execute('INSERT OR REPLACE INTO attachment_storage(id,path) VALUES (1,?)', (str(destination),))
                    conn.commit()
            except (OSError, ValueError, sqlite3.Error) as error:
                for path in created:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
                raise HTTPException(409, '迁移未完成。请检查目录权限、空间和原附件，当前存储位置保持不变。') from error
            cleanup_remaining = 0
            for path in cleanup:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    cleanup_remaining += 1
        return {'path': str(destination), 'copied': len(created),
                'cleanup_remaining': cleanup_remaining, 'previous_path': str(current)}

    @router.get('/settings/full-backup')
    def full_backup():
        folder = tempfile.TemporaryDirectory(dir=data_dir)
        directory = Path(folder.name)
        database, archive = directory / 'zhiji.db', directory / 'zhiji-backup.zip'
        try:
            with lock, closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(database)) as snapshot:
                source.backup(snapshot)
                snapshot.row_factory = sqlite3.Row
                attachment_root = root(snapshot)
                portable_copy(snapshot)
                snapshot.commit()
                if snapshot.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise OSError('invalid database snapshot')
                rows = snapshot.execute('SELECT id, name, size, record_id FROM attachments').fetchall()
                with ZipFile(archive, 'w') as backup:
                    hashes, _ = archive_originals(snapshot,backup,data_dir,attachment_root,rows)
                    snapshot.executemany("INSERT OR IGNORE INTO attachment_checks VALUES (?,?)",hashes.items())
                    snapshot.commit()
                    backup.write(database, 'zhiji.db')
                    backup.writestr('attachments.json', json.dumps([dict(row) for row in rows], ensure_ascii=False, indent=2))
                    account = data_dir / 'account.sqlite3'
                    if account.is_file():
                        account_snapshot = directory / account.name
                        with closing(sqlite3.connect(account)) as account_source, closing(sqlite3.connect(account_snapshot)) as account_copy:
                            account_source.backup(account_copy)
                            if account_copy.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                                raise OSError('invalid account snapshot')
                        backup.write(account_snapshot, account.name)
                    backup.writestr('恢复说明.txt', '关闭知己后，先另存当前 data 目录。将备份里的 zhiji.db、attachments 和 blobs 文件夹（如有）和 account.sqlite3（如有）放到原 data 目录，再启动知己。恢复的数据库会使用默认附件目录。')
                with ZipFile(archive) as check:
                    if check.testzip():
                        raise OSError("备份压缩包校验失败")
                with source:
                    source.executemany("""INSERT OR IGNORE INTO attachment_checks
                        SELECT id,? FROM attachments WHERE id=?""", ((h,k) for k,h in hashes.items()))
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as error:
            folder.cleanup()
            raise HTTPException(409, '无法生成完整备份，请检查附件是否齐全及磁盘空间。') from error
        return FileResponse(archive, media_type='application/zip', filename='知己-笔记与附件.zip', background=BackgroundTask(folder.cleanup))

    return router
