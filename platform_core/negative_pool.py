"""Optional management associations in the canonical material database.

These attributes never certify absence of a training target and never write GT.
"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
import secrets
import uuid

from .material_repository import AnnotationMaterialLifecycleError, material_annotation_lifecycle_fence
from .u3_owner_change_log import (
    MATERIAL_STREAM,
    NEGATIVE_POOL_STREAM,
    append_evidence_event,
    append_negative_pool_category,
    append_negative_pool_member,
    ensure_change_log,
)


class MemberOperationConflict(ValueError):
    """Opt-in membership packet conflicts with durable state."""


class MemberOperationScopeError(ValueError):
    """Receipt does not belong to the requested membership scope."""

class CategoryRevisionConflict(MemberOperationConflict):
    """A new category operation was rejected before any write."""


class NegativePoolAnnotationConflict(ValueError):
    """Materials still keep current formal target boxes in this transfer.

    The public pool is a background source: a member's current GT must be
    cleared. Clearing needs the caller's explicit confirmation bound to the
    exact annotation versions it reviewed, so the default answer is a conflict
    the API maps to 409 instead of silently deleting GT.
    """

    def __init__(self, material_ids, *, versions=None, code="NEGATIVE_POOL_ANNOTATED_MATERIALS"):
        self.material_ids = [str(value) for value in material_ids]
        self.count = len(self.material_ids)
        self.versions = {str(key): int(value) for key, value in (versions or {}).items()}
        self.code = str(code)
        message = f"{self.count} 张素材仍具有当前正式目标标注；转入负样本池需要明确确认"
        if self.code == "NEGATIVE_POOL_ANNOTATION_VERSION_REQUIRED":
            message = "转入负样本池前必须核验并确认当前标注版本；请刷新标注后重新确认"
        elif self.code == "NEGATIVE_POOL_ANNOTATION_VERSION_CHANGED":
            message = "标注版本已在确认后变化；请刷新后重新确认，系统不会清除未经确认的新标注"
        super().__init__(message)


_DDL = (
    "CREATE TABLE IF NOT EXISTS negative_pool_members (material_id TEXT PRIMARY KEY REFERENCES materials(id) ON DELETE CASCADE, joined_at TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS ix_negative_pool_joined ON negative_pool_members(joined_at,material_id)",
    "CREATE TABLE IF NOT EXISTS negative_pool_categories (id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, enabled INTEGER NOT NULL DEFAULT 1)",
    "CREATE TABLE IF NOT EXISTS negative_pool_links (material_id TEXT NOT NULL REFERENCES negative_pool_members(material_id) ON DELETE CASCADE, category_id TEXT NOT NULL REFERENCES negative_pool_categories(id) ON DELETE CASCADE, PRIMARY KEY(material_id,category_id))",
    "CREATE INDEX IF NOT EXISTS ix_negative_pool_category ON negative_pool_links(category_id,material_id)",
    "CREATE TABLE IF NOT EXISTS negative_pool_algorithm_members (algorithm_id TEXT NOT NULL, material_id TEXT NOT NULL REFERENCES negative_pool_members(material_id) ON DELETE CASCADE, joined_at TEXT NOT NULL, PRIMARY KEY(algorithm_id,material_id))",
    "CREATE INDEX IF NOT EXISTS ix_negative_pool_material_algorithm ON negative_pool_algorithm_members(material_id,algorithm_id)",
    "CREATE TABLE IF NOT EXISTS negative_pool_meta (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)",
    "INSERT OR IGNORE INTO negative_pool_meta VALUES (1,0)",
)
_LIVE = "json_extract(m.payload_json,'$._dataset_delete_claim') IS NULL AND json_extract(m.payload_json,'$._material_batch_delete_claim') IS NULL AND COALESCE(json_extract(m.payload_json,'$.deleted'),0)=0 AND json_extract(m.payload_json,'$.deleted_at') IS NULL"

# Direct pool members among the requested ids.
_RESTRICTED_MEMBER_SQL = (
    'SELECT m.id FROM materials m WHERE ' + _LIVE
    + ' AND m.id IN (SELECT value FROM json_each(?))'
    + ' AND EXISTS (SELECT 1 FROM negative_pool_members n WHERE n.material_id=m.id)'
)
# Content aliases of a live pool member: the live pool digests are built once
# from the membership rows, then the candidates are probed against that set.
# The earlier correlated EXISTS scanned the whole materials table per candidate.
_RESTRICTED_ALIAS_SQL = (
    'SELECT m.id FROM materials m'
    ' WHERE m.id IN (SELECT value FROM json_each(?))'
    " AND m.content_sha256<>''"
    ' AND m.content_sha256 IN ('
    'SELECT DISTINCT pm.content_sha256 FROM negative_pool_members n'
    ' CROSS JOIN materials pm WHERE pm.id=n.material_id'
    " AND pm.content_sha256<>'' AND " + _LIVE.replace('m.', 'pm.') + ')'
    ' AND ' + _LIVE
)
_REVIEW = "CASE WHEN COALESCE(json_extract(m.payload_json,'$.annotation_needs_review'),0)<>0 OR COALESCE(json_extract(m.payload_json,'$.external_annotation_needs_review'),0)<>0 OR COALESCE(json_extract(m.payload_json,'$.needs_review'),0)<>0 THEN 'stale' ELSE COALESCE(json_extract(m.payload_json,'$.annotation_state'),json_extract(m.payload_json,'$.annotation_status'),CASE WHEN m.annotated<>0 THEN 'annotated' ELSE 'unannotated' END) END"
_FILTERED_REMOVAL_PLAN = 'negative_pool.filtered_removal_plan.v1'
_FILTERED_RESTORE_PLAN = 'negative_pool.filtered_restore_plan.v1'
_MEMBER_OPERATION_LIMIT = 200


def open_negative_pool(materials):
    """Open the authoritative negative-pool owner for one project.

    SQLite stays the default; an admitted PostgreSQL material owner is wrapped
    by the PostgreSQL negative-pool implementation instead of mixing owners.
    """
    from .material_postgres_repository import PostgresMaterialRepository
    from .negative_pool_postgres import PostgresNegativePool

    if isinstance(materials, PostgresMaterialRepository):
        return PostgresNegativePool(materials, dsn=materials.dsn, project_id=materials.project_id)
    return NegativePool(materials)


class NegativePool:
    def __init__(self, materials):
        self.materials = materials

    @staticmethod
    def _exists(db):
        return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='negative_pool_members'").fetchone() is not None

    @staticmethod
    def _ids(values):
        if not isinstance(values, (list, tuple)) or len(values) > 50000:
            raise ValueError('image_ids/category_ids must be a list with at most 50000 entries')
        result = list(dict.fromkeys(str(v).strip() for v in values))
        if any(not v or len(v) > 256 for v in result):
            raise ValueError('invalid identity')
        return result

    @staticmethod
    def _annotation_versions(values, ids):
        """Validate the exact formal-GT versions the caller reviewed."""
        if not isinstance(values, dict) or len(values) > 200:
            raise ValueError('annotation_versions must be an object with at most 200 entries')
        selected = set(ids)
        result = {}
        for key, value in values.items():
            image_id = str(key or '').strip()
            if image_id not in selected:
                raise ValueError('annotation_versions contains an unrequested material')
            if type(value) is not int or value < 0:
                raise ValueError('annotation_versions values must be non-negative integers')
            result[image_id] = value
        return result

    def annotation_conflicts(self, image_ids):
        """Read-only preflight: current formal GT that a transfer would clear."""
        ids = self._ids(image_ids)
        if not ids or len(ids) > 5000:
            raise ValueError('annotation preflight supports 1-5000 images')
        from .annotation_repository import AnnotationRepository
        with material_annotation_lifecycle_fence(self.materials.project_path):
            annotations = AnnotationRepository(self.materials.project_path)
            records = {}
            for offset in range(0, len(ids), 500):
                records.update(annotations.get_many(ids[offset:offset + 500]))
        items = []
        for image_id in ids:
            record = records.get(image_id) or {}
            if not self._keeps_current_target(record):
                continue
            items.append({
                'image_id': image_id,
                'version': int(record.get('version') or 0),
                'content_digest': str(record.get('content_digest') or ''),
                'annotation_state': str(record.get('annotation_state') or ''),
                'box_count': len(record.get('boxes') or []),
            })
        return {
            'count': len(items),
            'items': items,
            'annotation_versions': {item['image_id']: item['version'] for item in items},
        }

    @classmethod
    def _pending_restore_ids(cls, image_ids):
        if (not isinstance(image_ids, list) or not 1 <= len(image_ids) <= 200
                or any(not isinstance(value, str) or value != value.strip() for value in image_ids)):
            raise ValueError('恢复待标注需要明确选择 1–200 张素材')
        ids = cls._ids(image_ids)
        if len(ids) != len(image_ids):
            raise ValueError('恢复待标注不能包含重复素材')
        return ids

    def _pending_restore_snapshot(self, image_ids, expected_revision, annotations):
        if not isinstance(expected_revision, str) or not re.fullmatch(r'0|[1-9][0-9]{0,18}', expected_revision):
            raise ValueError('恢复待标注需要公共池修订')
        if self.revision() != expected_revision or self.scoped_member_ids(image_ids, scope='project') != set(image_ids):
            raise MemberOperationConflict('公共池已变化，请重新选择待恢复的素材')
        materials = self.materials.assert_formal_annotation_admission(dict.fromkeys(image_ids))
        records = annotations.get_many(image_ids)
        items = []
        for image_id in image_ids:
            record = records.get(image_id) or {}
            state = str(record.get('annotation_state') or 'unannotated')
            boxes = record.get('boxes') or []
            if state == 'unannotated' and not boxes and not record.get('annotation_scope'):
                continue
            source = str(materials[image_id].get('content_sha256') or '').strip().lower()
            if not source or not record.get('content_digest') or not record.get('version'):
                raise MemberOperationConflict(f'素材 {image_id} 缺少正式标注版本或原图代际')
            items.append(dict(image_id=image_id, version=record['version'], source_content_sha256=source,
                              content_digest=record['content_digest'], annotation_state=state, box_count=len(boxes)))
        return items, records

    def restore_pending_annotations(self, image_ids, expected_revision, *, items=None, actor='', operation_id=''):
        """Preview or atomically restore the confirmed formal versions through AnnotationRepository."""
        from .annotation_repository import AnnotationRepository
        from .labels import label_governance_fence

        ids = self._pending_restore_ids(image_ids)
        annotations = AnnotationRepository(self.materials.project_path)
        try:
            with label_governance_fence(self.materials.project_path), material_annotation_lifecycle_fence(self.materials.project_path):
                snapshot, records = self._pending_restore_snapshot(ids, expected_revision, annotations)
                if items is None:
                    return dict(items=snapshot, already_pending=len(ids)-len(snapshot), negative_pool_revision=expected_revision)
                if not actor or not isinstance(operation_id, str) or not re.fullmatch(r'[a-f0-9]{32}', operation_id):
                    raise ValueError('恢复待标注需要可核对的账号和操作 ID')
                if not snapshot or snapshot != items:
                    raise MemberOperationConflict('标注或原图代际已变化，请重新预检并确认')
                annotations.record_transfer_evidence(
                    [dict(image_id=item['image_id'], annotation=records[item['image_id']]) for item in snapshot],
                    operation_id=operation_id, actor=actor,
                )
                saved = annotations.upsert_many([dict(image_id=item['image_id'], boxes=[], annotation_state='unannotated',
                    annotation_scope=[], expected_version=item['version'], expected_content_digest=item['content_digest'],
                    source_content_sha256=item['source_content_sha256']) for item in snapshot], return_rows=True)
                return dict(operation_id=operation_id,
                            restored=[dict(image_id=row['image_id'], version=row['version']) for row in saved])
        except AnnotationMaterialLifecycleError as error:
            raise MemberOperationConflict(str(error)) from error

    def pending_annotation_readback(self, image_ids):
        """Return current formal evidence. A state read is not an operation receipt."""
        from .annotation_repository import AnnotationRepository

        ids = self._pending_restore_ids(image_ids)
        with material_annotation_lifecycle_fence(self.materials.project_path):
            materials = {row['id']: row for row in self.materials.get_many(ids)}
            records = AnnotationRepository(self.materials.project_path).get_many(ids)
            return [dict(image_id=image_id, version=record['version'], content_digest=record['content_digest'],
                        source_content_sha256=str(materials[image_id].get('content_sha256') or '').strip().lower(),
                        pending=record['annotation_state']=='unannotated' and not record['boxes'] and not record['annotation_scope'])
                    for image_id, record in records.items() if image_id in materials and record.get('content_digest')]

    def _emit_members(self, db, image_ids):
        for image_id in dict.fromkeys(str(value) for value in image_ids):
            append_negative_pool_member(
                db, image_id,
                project_id=self.materials.project_path.name,
            )

    def _emit_category(self, db, category_id, *, last_row=None):
        append_negative_pool_category(
            db, category_id, last_row=last_row,
            project_id=self.materials.project_path.name,
        )

    def _mutate(self, operation, *, initialize_pool=True, member_receipt=None, result_patch=None):
        with material_annotation_lifecycle_fence(self.materials.project_path), closing(self.materials._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                ensure_change_log(
                    db, (MATERIAL_STREAM, NEGATIVE_POOL_STREAM),
                    self.materials.project_path.name,
                )
                if member_receipt:
                    exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_operations'").fetchone()
                    prior = db.execute('SELECT identity,result_json FROM negative_pool_operations WHERE operation_id=?', (member_receipt['operation_id'],)).fetchone() if exists else None
                    if prior:
                        if prior[0] != member_receipt['identity']:
                            raise MemberOperationConflict('member operation identity mismatch')
                        db.commit()
                        return json.loads(prior[1])
                if initialize_pool:
                    for sql in _DDL:
                        db.execute(sql)
                if member_receipt:
                    revision = str(db.execute('SELECT revision FROM negative_pool_meta WHERE id=1').fetchone()[0])
                    if revision != member_receipt['expected_revision']:
                        if member_receipt['operation_kind'] == 'negative_pool.category.v1':
                            raise CategoryRevisionConflict('negative pool revision changed; refresh categories')
                        raise MemberOperationConflict('negative pool revision changed; refresh before retry')
                result = operation(db)
                if result_patch:
                    result.update(result_patch)
                if initialize_pool:
                    db.execute('UPDATE negative_pool_meta SET revision=revision+1 WHERE id=1')
                if member_receipt:
                    result.update({key: member_receipt[key] for key in ('operation_id', 'operation_kind', 'project_id', 'algorithm_id', 'action')})
                    result.update(previous_revision=revision, negative_pool_revision=str(int(revision)+1))
                    db.execute('CREATE TABLE IF NOT EXISTS negative_pool_operations(operation_id TEXT PRIMARY KEY,identity TEXT NOT NULL,result_json TEXT NOT NULL)')
                    # The table now exists: install its triggers and record the
                    # evidence-table lifecycle version in the same pool transaction.
                    self.materials._ensure_evidence_generation(db)
                    db.execute('INSERT INTO negative_pool_operations VALUES (?,?,?)', (member_receipt['operation_id'], member_receipt['identity'], json.dumps(result)))
                    append_evidence_event(
                        db, "materials", "negative_pool_operations",
                        {
                            "operation_id": str(member_receipt['operation_id']),
                            "identity": str(member_receipt['identity']),
                            "result_json": json.dumps(result),
                        },
                        project_id=self.materials.project_path.name,
                    )
                db.commit()
                return result
            except Exception:
                db.rollback()
                raise

    def revision(self):
        with closing(self.materials._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_meta'").fetchone():
                return '0'
            return str(db.execute('SELECT revision FROM negative_pool_meta WHERE id=1').fetchone()[0])

    def member_snapshot(self, image_id):
        """Bounded rollback evidence; no full-pool identity scan per image."""
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return {'member': None, 'categories': [], 'algorithms': []}
            row = db.execute('SELECT joined_at FROM negative_pool_members WHERE material_id=?', (str(image_id),)).fetchone()
            has_algorithms = db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_algorithm_members'").fetchone()
            return {'member': row[0] if row else None,
                    'categories': [r[0] for r in db.execute('SELECT category_id FROM negative_pool_links WHERE material_id=?', (str(image_id),))],
                    'algorithms': [list(r) for r in db.execute('SELECT algorithm_id,joined_at FROM negative_pool_algorithm_members WHERE material_id=?', (str(image_id),))] if has_algorithms else []}

    def restore_members(self, snapshots, *, expected_revision, operation_id):
        """Rollback evidence and receipt commit in the SAME pool transaction."""
        import hashlib
        import json
        if not operation_id or not isinstance(snapshots, dict) or len(snapshots)>200:
            raise ValueError('rollback operation must contain at most 200 images')
        identity=hashlib.sha256(json.dumps(snapshots,sort_keys=True).encode()).hexdigest()
        with material_annotation_lifecycle_fence(self.materials.project_path):
            with closing(self.materials._connect()) as db:
                exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_operations'").fetchone()
                prior=db.execute('SELECT identity,result_json FROM negative_pool_operations WHERE operation_id=?',(str(operation_id),)).fetchone() if exists else None
                if prior:
                    if prior[0]!=identity: raise ValueError('rollback operation identity mismatch')
                    return json.loads(prior[1])
            def write(db):
                revision=str(db.execute('SELECT revision FROM negative_pool_meta WHERE id=1').fetchone()[0])
                if revision != str(expected_revision):
                    raise ValueError('negative pool revision changed; review conflicts before undo')
                for image_id,snapshot in snapshots.items():
                    db.execute('DELETE FROM negative_pool_members WHERE material_id=?',(str(image_id),))
                    if snapshot.get('member'):
                        db.execute('INSERT INTO negative_pool_members VALUES (?,?)',(str(image_id),snapshot['member']))
                        db.executemany('INSERT INTO negative_pool_links VALUES (?,?)',((str(image_id),c) for c in snapshot['categories']))
                        db.executemany('INSERT INTO negative_pool_algorithm_members VALUES (?,?,?)',((a,str(image_id),t) for a,t in snapshot['algorithms']))
                result={'restored':len(snapshots)}
                db.execute('CREATE TABLE IF NOT EXISTS negative_pool_operations(operation_id TEXT PRIMARY KEY,identity TEXT NOT NULL,result_json TEXT NOT NULL)')
                self.materials._ensure_evidence_generation(db)
                db.execute('INSERT INTO negative_pool_operations VALUES (?,?,?)',(str(operation_id),identity,json.dumps(result)))
                append_evidence_event(
                    db, "materials", "negative_pool_operations",
                    {
                        "operation_id": str(operation_id),
                        "identity": identity,
                        "result_json": json.dumps(result),
                    },
                    project_id=self.materials.project_path.name,
                )
                self._emit_members(db, snapshots.keys())
                return result
            return self._mutate(write)

    def candidate_ids(self, category_ids=(), *, algorithm_id=""):
        """Internal identity-only intersection; the public selection cap is separate."""
        categories=self._ids(category_ids)
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return []
            clause=''
            if categories:
                clause=' AND EXISTS (SELECT 1 FROM negative_pool_links l WHERE l.material_id=m.id AND l.category_id IN ('+','.join('?' for _ in categories)+'))'
            values=list(categories)
            if algorithm_id:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_algorithm_members'").fetchone(): return []
                clause += ' AND EXISTS (SELECT 1 FROM negative_pool_algorithm_members am WHERE am.material_id=m.id AND am.algorithm_id=?)'
                values.append(str(algorithm_id))
            return [r[0] for r in db.execute('SELECT m.id FROM negative_pool_members n JOIN materials m ON m.id=n.material_id WHERE '+_LIVE+clause+' ORDER BY m.id',values)]

    def restricted_identity(self, image_ids):
        """Every requested id restricted by ANY negative pool, regardless of scope.

        ``member_ids`` are pool members of any scope (the project pool or another
        algorithm's own pool). ``alias_ids`` are materials whose content digest
        equals a live pool member's, so a re-uploaded alias cannot bypass the
        Train-only rule. An empty digest never links two materials.

        The alias answer is a *set* comparison: the live pool digests are built
        once from the membership rows and the candidates are then probed against
        that set. Correlating the pool scan per candidate (the previous shape)
        made the cost grow with candidates × materials, which is the real
        training-create hot spot for a 20k+ frozen selection.
        """
        ids = self._ids(image_ids)
        empty = {'member_ids': set(), 'alias_ids': set()}
        if not ids:
            return empty
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return empty
            payload = json.dumps(ids)
            members = {str(row[0]) for row in db.execute(_RESTRICTED_MEMBER_SQL, [payload])}
            aliases = {str(row[0]) for row in db.execute(_RESTRICTED_ALIAS_SQL, [payload])}
            return {'member_ids': members, 'alias_ids': aliases - members}

    def restricted_content_sql(self, alias='m'):
        """Read predicate excluding pool members and their content aliases.

        Used by Test/independent-evaluation listings so a pool member (or a
        re-uploaded alias of one) is never offered as an evaluation sample.
        """
        name = str(alias or 'm')
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
            raise ValueError('invalid SQL alias')
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return False, '', []
        clause = (
            # The member itself is restricted even when its historical row has no
            # digest at all; a content alias is restricted only when both sides
            # carry the same non-empty digest.
            'NOT EXISTS (SELECT 1 FROM negative_pool_members n WHERE n.material_id=' + name + '.id)'
            ' AND NOT EXISTS (SELECT 1 FROM negative_pool_members n JOIN materials pm ON pm.id=n.material_id'
            " WHERE pm.content_sha256<>'' AND pm.content_sha256=" + name + '.content_sha256'
            ' AND ' + _LIVE.replace('m.', 'pm.') + ')'
        )
        return True, clause, []

    def scoped_member_ids(self, image_ids, *, algorithm_id="", scope="algorithm"):
        """Requested identities that belong to one declared negative-pool source.

        ``project`` is the single public pool: every project member qualifies,
        including materials that a historical algorithm association once
        pointed at. ``algorithm`` keeps the legacy per-algorithm membership for
        already frozen references only; new product entrances never create it.
        """
        ids=self._ids(image_ids)
        if not ids:
            return set()
        if scope not in {'project','algorithm'}:
            raise ValueError('invalid negative pool scope')
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return set()
            # Drive from the (small) membership table so the live-row predicate
            # is evaluated for real members only, not for every candidate id.
            clause=''
            values=[]
            if scope=='algorithm':
                # An association row is required for an algorithm-tier answer, so a
                # table that never held one is an empty pool, not an error. This is
                # the same fail-closed answer without a full candidate re-scan.
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='negative_pool_algorithm_members'").fetchone():
                    return set()
                if not db.execute("SELECT 1 FROM negative_pool_algorithm_members LIMIT 1").fetchone():
                    return set()
                clause += ' AND EXISTS (SELECT 1 FROM negative_pool_algorithm_members am WHERE am.material_id=m.id AND am.algorithm_id=?)'
                values.append(str(algorithm_id or '').strip())
            rows=db.execute('SELECT m.id FROM negative_pool_members n JOIN materials m ON m.id=n.material_id'
                + ' WHERE m.id IN (SELECT value FROM json_each(?))'+clause+' AND '+_LIVE,
                [json.dumps(ids), *values]).fetchall()
            return {str(row[0]) for row in rows}

    def algorithm_scope_sql(self, algorithm_id, *, alias='m'):
        """Read-only SQL predicate for algorithm-tier negative pool membership.

        The picker/selection paths reuse this single ownership rule instead of
        hand-writing a second algorithm-membership query. An absent member table
        means no material was ever associated with any algorithm; callers treat
        that as an empty algorithm pool rather than an error.
        """
        value = str(algorithm_id or '').strip()
        if not value:
            return True, '', []
        alias = str(alias or 'm')
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', alias):
            raise ValueError('invalid SQL alias')
        with closing(self.materials._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_algorithm_members'").fetchone():
                return False, '', []
        return True, ('EXISTS (SELECT 1 FROM negative_pool_algorithm_members am '
                      f'WHERE am.material_id={alias}.id AND am.algorithm_id=?)'), [value]

    def project_scope_sql(self, algorithm_id, *, alias='m'):
        """Read-only SQL predicate for the shared project negative pool.

        The pool is project-wide. A historical ``negative_pool_algorithm_members``
        row is legacy provenance, not an exclusive claim, so it never removes a
        material from the public candidate set. ``algorithm_id`` stays in the
        signature for existing callers and frozen references.
        """
        alias = str(alias or 'm')
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', alias):
            raise ValueError('invalid SQL alias')
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return False, '', []
        return True, '', []

    def categories(self, query=''):
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return []
            return [dict(r) for r in db.execute("SELECT c.*, (SELECT COUNT(*) FROM negative_pool_links l JOIN materials m ON m.id=l.material_id WHERE l.category_id=c.id AND " + _LIVE + ") AS material_count FROM negative_pool_categories c WHERE c.name LIKE ? ORDER BY c.name,c.id", ('%'+query+'%',))]

    def category(self, category_id=None, *, name=None, enabled=None, delete=False,
                 operation_id=None, expected_revision=None, actor=None, project_id=None):
        if name is not None:
            name = str(name).strip()
            if not name or len(name) > 100:
                raise ValueError('category name must contain 1–100 characters')
        if enabled is not None and not isinstance(enabled, bool):
            raise ValueError('enabled must be boolean')
        receipt = None
        actor_digest = None
        if operation_id is not None or expected_revision is not None:
            if (not actor or not isinstance(operation_id, str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', operation_id)
                    or not isinstance(expected_revision, str)
                    or not re.fullmatch(r'0|[1-9][0-9]{0,18}', expected_revision)):
                raise ValueError('category operation requires an identity, actor and revision')
            action = 'delete' if delete else 'update' if category_id else 'create'
            actor_digest = hashlib.sha256(actor.encode('utf-8')).hexdigest()
            project_id = str(project_id or self.materials.project_path.name)
            intent = [actor_digest, project_id, action, category_id, name, enabled, expected_revision]
            receipt = {
                'operation_id': operation_id,
                'operation_kind': 'negative_pool.category.v1',
                'project_id': project_id,
                'algorithm_id': '',
                'action': action,
                'identity': hashlib.sha256(json.dumps(intent, ensure_ascii=False).encode('utf-8')).hexdigest(),
                'expected_revision': expected_revision,
            }

        def write(db):
            identity = category_id or uuid.uuid4().hex
            if category_id:
                if not db.execute('SELECT 1 FROM negative_pool_categories WHERE id=?', (identity,)).fetchone():
                    raise ValueError('category not found')
                if delete:
                    previous = dict(db.execute(
                        'SELECT id,name,enabled FROM negative_pool_categories WHERE id=?',
                        (identity,),
                    ).fetchone())
                    db.execute('DELETE FROM negative_pool_categories WHERE id=?', (identity,))
                    self._emit_category(db, identity, last_row=previous)
                    return {'id': identity, 'deleted': True}
                if name is not None:
                    db.execute('UPDATE negative_pool_categories SET name=? WHERE id=?', (name,identity))
                if enabled is not None:
                    db.execute('UPDATE negative_pool_categories SET enabled=? WHERE id=?', (int(enabled),identity))
            else:
                if name is None:
                    raise ValueError('name is required')
                db.execute('INSERT INTO negative_pool_categories VALUES (?,?,1)', (identity,name))
            self._emit_category(db, identity)
            return dict(db.execute('SELECT * FROM negative_pool_categories WHERE id=?', (identity,)).fetchone())
        result = self._mutate(write, member_receipt=receipt,
                              result_patch={'category_actor': actor_digest} if receipt else None)
        result.pop('category_actor', None)
        return result

    def category_operation(self, operation_id, *, actor, project_id=None):
        result = self.member_operation(operation_id, algorithm_id='', project_id=project_id,
                                       operation_kind='negative_pool.category.v1')
        if not result or result.get('category_actor') != hashlib.sha256(actor.encode('utf-8')).hexdigest():
            raise MemberOperationScopeError('category operation receipt not found')
        result.pop('category_actor')
        return result

    def member_operation(self, operation_id, *, algorithm_id, project_id=None, operation_kind=None):
        if not isinstance(operation_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', operation_id):
            raise ValueError('invalid member operation identity')
        with closing(self.materials._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_operations'").fetchone():
                return None
            row = db.execute('SELECT result_json FROM negative_pool_operations WHERE operation_id=?', (operation_id,)).fetchone()
            if not row:
                return None
            result = json.loads(row[0])
            kind = operation_kind or ('negative_pool.members.v1' if algorithm_id else 'negative_pool.members.v2')
            if (result.get('operation_kind') != kind or result.get('algorithm_id') != str(algorithm_id)
                    or result.get('project_id') != str(project_id if project_id is not None else self.materials.project_path.name)):
                raise MemberOperationScopeError('member operation receipt not found')
            return result

    @classmethod
    def _filtered_removal_scope(cls, filters, excluded_image_ids):
        if not isinstance(filters, dict) or filters.keys() - {'query', 'category_ids', 'uncategorized', 'review_status'}:
            raise ValueError('invalid public pool filters')
        query = filters.get('query', '')
        review = filters.get('review_status', '')
        uncategorized = filters.get('uncategorized', False)
        if (not isinstance(query, str) or len(query) > 256 or not isinstance(review, str)
                or review not in ('', 'confirmed_empty', 'annotated', 'unannotated', 'stale')
                or type(uncategorized) is not bool):
            raise ValueError('invalid public pool filters')
        for values in (filters.get('category_ids', []), excluded_image_ids):
            if (not isinstance(values, list) or len(values) > _MEMBER_OPERATION_LIMIT
                    or any(not isinstance(value, str) for value in values)):
                raise ValueError('invalid categories or excluded materials')
        categories = sorted(cls._ids(filters.get('category_ids', [])))
        excluded = sorted(cls._ids(excluded_image_ids))
        if uncategorized and categories:
            raise ValueError('分类与未分类不能同时用于公共池筛选')
        scope = dict(query=query.strip(), category_ids=categories, uncategorized=uncategorized, review_status=review or None)
        if not any(scope.values()):
            raise ValueError('请先应用至少一项公共池筛选')
        return scope, excluded

    @staticmethod
    def _frozen_member_digest(image_ids):
        return hashlib.sha256(json.dumps(image_ids, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()

    def require_filtered_revisions(self, revisions, annotations):
        if (not isinstance(revisions, dict)
                or set(revisions) != {'material_revision', 'annotation_revision', 'negative_pool_revision'}
                or any(type(revisions[key]) is not int or revisions[key] < 0 for key in ('material_revision', 'annotation_revision'))
                or not isinstance(revisions['negative_pool_revision'], str)
                or not re.fullmatch(r'0|[1-9][0-9]{0,18}', revisions['negative_pool_revision'])):
            raise ValueError('需要有效的公共池列表修订')
        if (self.materials.current_revision() != revisions['material_revision']
                or annotations.current_revision() != revisions['annotation_revision']
                or self.revision() != revisions['negative_pool_revision']):
            raise MemberOperationConflict('公共池或正式标注已更新，请刷新后重新预览')

    def filtered_member_snapshot(self, filters, excluded_image_ids, revisions, annotations):
        """Read the exact bounded public selection at the supplied owner revisions."""
        scope, excluded = self._filtered_removal_scope(filters, excluded_image_ids)
        with material_annotation_lifecycle_fence(self.materials.project_path):
            self.require_filtered_revisions(revisions, annotations)
            selection = self.query(**scope, exclude_image_ids=excluded, ids_only=True, id_limit=_MEMBER_OPERATION_LIMIT)
            ids = sorted(selection['items'])
            if not ids:
                raise ValueError('当前筛选和排除条件下没有素材')
            self.require_filtered_revisions(revisions, annotations)
        return dict(filters=scope, excluded_image_ids=excluded, revisions=revisions, image_ids=ids,
                    selection_digest=self._frozen_member_digest(ids), selected_count=len(ids))

    def preview_filtered_removal(self, filters, excluded_image_ids, *, revisions, project_id, actor):
        """Freeze the exact bounded set under the original list predicates."""
        from .annotation_repository import AnnotationRepository

        annotations = AnnotationRepository(self.materials.project_path)
        with material_annotation_lifecycle_fence(self.materials.project_path):
            snapshot = self.filtered_member_snapshot(filters, excluded_image_ids, revisions, annotations)
            return self._freeze_filtered_plan(snapshot, annotations, project_id, actor,
                                              _FILTERED_REMOVAL_PLAN, 'preview_remove')

    def preview_filtered_restore(self, filters, excluded_image_ids, *, revisions, project_id, actor):
        from .annotation_repository import AnnotationRepository
        from .labels import label_governance_fence

        annotations = AnnotationRepository(self.materials.project_path)
        with label_governance_fence(self.materials.project_path), material_annotation_lifecycle_fence(self.materials.project_path):
            snapshot = self.filtered_member_snapshot(filters, excluded_image_ids, revisions, annotations)
            try:
                items, _ = self._pending_restore_snapshot(snapshot['image_ids'], revisions['negative_pool_revision'], annotations)
            except AnnotationMaterialLifecycleError as error:
                raise MemberOperationConflict(str(error)) from error
            snapshot['restore_items'] = items
            plan = self._freeze_filtered_plan(snapshot, annotations, project_id, actor,
                                              _FILTERED_RESTORE_PLAN, 'preview_restore')
        return dict(plan, items=items, already_pending=plan['selected_count'] - len(items))

    def _freeze_filtered_plan(self, snapshot, annotations, project_id, actor, operation_kind, action):
        if not actor:
            raise ValueError('需要已核验的登录账号')
        revisions = snapshot['revisions']
        plan_id, credential = uuid.uuid4().hex, secrets.token_urlsafe(32)
        snapshot.update(actor_digest=hashlib.sha256(actor.encode()).hexdigest(),
            credential_digest=hashlib.sha256(credential.encode()).hexdigest(), execution_id=uuid.uuid4().hex,
            expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat())
        receipt = dict(operation_id=plan_id, operation_kind=operation_kind, project_id=project_id,
                       algorithm_id='', action=action, expected_revision=revisions['negative_pool_revision'])
        receipt['identity'] = hashlib.sha256(json.dumps({**receipt, **snapshot}, sort_keys=True).encode()).hexdigest()
        self.require_filtered_revisions(revisions, annotations)

        def persist_plan(db):
            self._require_material_revision(db, revisions['material_revision'])
            return snapshot

        plan = self._mutate(persist_plan, member_receipt=receipt)
        return dict(project_id=project_id, plan_id=plan_id, confirmation_credential=credential,
                    selected_count=plan['selected_count'], selection_digest=plan['selection_digest'],
                    negative_pool_revision=plan['negative_pool_revision'], expires_at=plan['expires_at'])

    def _read_filtered_plan(self, plan_id, credential, digest, project_id, actor, operation_kind):
        if (not actor or not isinstance(plan_id, str) or not re.fullmatch(r'[a-f0-9]{32}', plan_id)
                or not isinstance(credential, str) or len(credential) != 43
                or not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest)):
            raise MemberOperationScopeError('未找到该公共池操作')
        plan = self.member_operation(plan_id, algorithm_id='', project_id=project_id, operation_kind=operation_kind)
        if (not plan or not hmac.compare_digest(plan['actor_digest'], hashlib.sha256(actor.encode()).hexdigest())
                or not hmac.compare_digest(plan['credential_digest'], hashlib.sha256(credential.encode()).hexdigest())
                or not hmac.compare_digest(plan['selection_digest'], digest)):
            raise MemberOperationScopeError('未找到该公共池操作')
        return plan

    def _require_live_filtered_plan(self, plan, annotations):
        if datetime.now(timezone.utc) >= datetime.fromisoformat(plan['expires_at']):
            raise MemberOperationConflict('公共池确认已过期，请重新预览')
        revisions = dict(plan['revisions'], negative_pool_revision=plan['negative_pool_revision'])
        self.require_filtered_revisions(revisions, annotations)
        live_ids = self.query(**plan['filters'], exclude_image_ids=plan['excluded_image_ids'],
                              ids_only=True, id_limit=_MEMBER_OPERATION_LIMIT)['items']
        self.require_filtered_revisions(revisions, annotations)
        if sorted(live_ids) != plan['image_ids']:
            raise MemberOperationConflict('筛选范围发生变化，请重新预览')

    def filtered_removal(self, plan_id, credential, digest, *, project_id, actor, confirm=False):
        """Read or execute the original plan. A lost response never requires a new write."""
        from .annotation_repository import AnnotationRepository

        with material_annotation_lifecycle_fence(self.materials.project_path):
            plan = self._read_filtered_plan(plan_id, credential, digest, project_id, actor, _FILTERED_REMOVAL_PLAN)
            prior = self.member_operation(plan['execution_id'], algorithm_id='', project_id=project_id)
            if prior or not confirm:
                return dict(project_id=project_id, plan_id=plan_id, selection_digest=digest,
                            state='COMPLETED' if prior else 'UNCONFIRMED', removed=prior['removed'] if prior else None)
            self._require_live_filtered_plan(plan, AnnotationRepository(self.materials.project_path))
            receipt = self.members(plan['image_ids'], action='remove', expected_revision=plan['negative_pool_revision'],
                operation_id=plan['execution_id'], operation_kind='negative_pool.members.v2', project_id=project_id,
                expected_material_revision=plan['revisions']['material_revision'])
            return dict(project_id=project_id, plan_id=plan_id, selection_digest=digest,
                        state='COMPLETED', removed=receipt['removed'])

    def filtered_restore(self, plan_id, credential, digest, *, project_id, actor, confirm=False):
        from .annotation_repository import AnnotationRepository
        from .labels import label_governance_fence

        result = dict(project_id=project_id, plan_id=plan_id, selection_digest=digest)
        with label_governance_fence(self.materials.project_path), material_annotation_lifecycle_fence(self.materials.project_path):
            plan = self._read_filtered_plan(plan_id, credential, digest, project_id, actor, _FILTERED_RESTORE_PLAN)
            items = plan['restore_items']
            if confirm:
                if not items:
                    raise ValueError('冻结范围内的素材均已待标注')
                self._require_live_filtered_plan(plan, AnnotationRepository(self.materials.project_path))
                receipt = self.restore_pending_annotations(plan['image_ids'], plan['negative_pool_revision'],
                    items=items, actor=actor, operation_id=plan['execution_id'])
                return dict(result, state='COMPLETED', restored=receipt['restored'])
            restored_ids = [item['image_id'] for item in items]
            return dict(result, state='READBACK', items=self.pending_annotation_readback(restored_ids) if restored_ids else [])

    def _require_material_revision(self, db, revision):
        if self.materials._revision(db) != revision:
            raise MemberOperationConflict('素材修订已变化，请重新预览')

    def members(self, image_ids, *, action='add', category_ids=(), categories_only=False, algorithm_id='', report_counts=False, require_empty_gt=False, expected_revision=None, operation_id=None, project_id=None, operation_kind=None, zip_folder=None, clear_annotations=False, annotation_versions=None, expected_material_revision=None):
        if type(report_counts) is not bool or type(require_empty_gt) is not bool or type(categories_only) is not bool or type(clear_annotations) is not bool:
            raise ValueError('report_counts/require_empty_gt/clear_annotations must be boolean')
        if require_empty_gt and clear_annotations:
            raise ValueError('require_empty_gt and clear_annotations are mutually exclusive')
        ids, categories = self._ids(image_ids), self._ids(category_ids)
        if clear_annotations and (action != 'add' or categories_only or len(ids) > 200):
            raise ValueError('clear_annotations supports only member add with at most 200 images')
        versions = self._annotation_versions(annotation_versions, ids) if annotation_versions else {}
        if operation_kind and (expected_revision is None or operation_id is None):
            raise ValueError('scoped member operations require a revision and operation ID')
        if expected_material_revision is not None and (type(expected_material_revision) is not int
                or expected_material_revision < 0 or operation_kind != 'negative_pool.members.v2' or action != 'remove'):
            raise ValueError('material revision checks require a scoped public pool removal')
        receipt = None
        if expected_revision is not None or operation_id is not None:
            ai_transfer = operation_kind == 'negative_pool.ai_transfer.v1'
            if (not isinstance(operation_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', operation_id)
                    or not isinstance(expected_revision, str) or not re.fullmatch(r'0|[1-9][0-9]{0,18}', expected_revision)
                    or (ai_transfer and (action != 'add' or categories_only or len(ids) != 1 or not categories))
                    or (not ai_transfer and not algorithm_id and operation_kind != 'negative_pool.members.v2')
                    or (not ai_transfer and algorithm_id and operation_kind not in (None, 'negative_pool.members.v1'))
                    or not ids or len(ids) > 200 or len(categories) > 200 or require_empty_gt
                    or (not ai_transfer and algorithm_id and (categories or categories_only or action not in ('add', 'remove')))
                    or (not algorithm_id and action == 'remove' and categories and not categories_only)):
                raise ValueError('member operation requires paired revision/id and a valid range of 1-200 material identities')
            report_counts = True
            kind = operation_kind or ('negative_pool.members.v1' if algorithm_id else 'negative_pool.members.v2')
            receipt = dict(operation_kind=kind, operation_id=operation_id,
                           project_id=str(project_id if project_id is not None else self.materials.project_path.name),
                           algorithm_id=str(algorithm_id), action=action, expected_revision=expected_revision)
            identity = {**receipt, 'image_ids': sorted(ids)}
            if ai_transfer or not algorithm_id:
                identity.update(category_ids=sorted(categories), categories_only=categories_only)
            if clear_annotations:
                # A confirmation to clear GT is part of the operation identity:
                # a retry with the same ID must not silently become a no-clear
                # operation (or vice versa).
                identity.update(clear_annotations=True, annotation_versions=versions)
            if expected_material_revision is not None:
                identity['material_revision'] = expected_material_revision
            receipt['identity'] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        if zip_folder and (action != 'add' or categories_only or algorithm_id or not categories or receipt):
            raise ValueError('invalid ZIP folder pool association')
        if action not in ('add','remove','set') or (action == 'set' and not categories_only):
            raise ValueError('invalid action')
        if require_empty_gt and (action != 'add' or categories_only or len(ids) > 200):
            raise ValueError('require_empty_gt supports only member add with at most 200 images')
        def write(db):
            if expected_material_revision is not None:
                self._require_material_revision(db, expected_material_revision)
            db.execute('CREATE TEMP TABLE pool_requested(id TEXT PRIMARY KEY)')
            db.executemany('INSERT INTO pool_requested VALUES (?)', ((v,) for v in ids))
            valid = [r[0] for r in db.execute('SELECT m.id FROM materials m JOIN pool_requested r ON r.id=m.id WHERE '+_LIVE)]
            if len(valid) != len(ids):
                raise ValueError('material missing or being deleted; no associations changed')
            for category in categories:
                row = db.execute('SELECT enabled FROM negative_pool_categories WHERE id=?',(category,)).fetchone()
                if not row or (action != 'remove' and not row[0]):
                    raise ValueError('category missing or disabled')
            if categories_only and db.execute('SELECT COUNT(*) FROM negative_pool_members n JOIN pool_requested r ON r.id=n.material_id').fetchone()[0] != len(ids):
                raise ValueError('material is not in negative pool')
            if not categories_only:
                if action == 'remove' and algorithm_id:
                    removed = db.execute('DELETE FROM negative_pool_algorithm_members WHERE algorithm_id=? AND material_id IN (SELECT id FROM pool_requested)', (str(algorithm_id),)).rowcount
                    self._emit_members(db, ids)
                    return {'affected':removed, 'already_absent':len(ids)-removed, 'algorithm_id':str(algorithm_id), **({'removed':removed} if report_counts else {})}
                if action == 'remove':
                    # Legacy per-algorithm links are management provenance, not
                    # training history: they no longer block the project owner
                    # from taking a material out of the public pool. Drop them in
                    # this same transaction so the FK cascade cannot hide the
                    # change, and report the count for the receipt.
                    has_algorithms = db.execute("SELECT 1 FROM sqlite_master WHERE name='negative_pool_algorithm_members'").fetchone() is not None
                    algorithm_links = (db.execute('DELETE FROM negative_pool_algorithm_members WHERE material_id IN (SELECT id FROM pool_requested)').rowcount
                                       if has_algorithms else 0)
                    removed = db.execute('DELETE FROM negative_pool_members WHERE material_id IN (SELECT id FROM pool_requested)').rowcount
                    self._emit_members(db, ids)
                    counts = {'removed':removed, 'already_absent':len(ids)-removed}
                    if algorithm_links:
                        counts['removed_algorithm_links'] = algorithm_links
                    return {'affected':len(ids), **(counts if report_counts else {})}
                if report_counts:
                    if algorithm_id:
                        existing = db.execute('SELECT COUNT(*) FROM negative_pool_algorithm_members am JOIN pool_requested r ON r.id=am.material_id WHERE am.algorithm_id=?', (str(algorithm_id),)).fetchone()[0]
                    else:
                        existing = db.execute('SELECT COUNT(*) FROM negative_pool_members n JOIN pool_requested r ON r.id=n.material_id').fetchone()[0]
                now = datetime.now(timezone.utc).isoformat()
                db.executemany('INSERT OR IGNORE INTO negative_pool_members VALUES (?,?)', ((v,now) for v in ids))
                if algorithm_id:
                    db.executemany('INSERT OR IGNORE INTO negative_pool_algorithm_members VALUES (?,?,?)', ((str(algorithm_id),v,now) for v in ids))
            if action == 'set':
                db.execute('DELETE FROM negative_pool_links WHERE material_id IN (SELECT id FROM pool_requested)')
            sql = 'DELETE FROM negative_pool_links WHERE material_id=? AND category_id=?' if action == 'remove' else 'INSERT OR IGNORE INTO negative_pool_links VALUES (?,?)'
            db.executemany(sql, ((v,c) for v in ids for c in categories))
            if zip_folder:
                for row in db.execute('SELECT m.* FROM materials m JOIN pool_requested r ON r.id=m.id').fetchall():
                    material = self.materials._row_payload(row)
                    source = material.get('zip_folder_source') or {}
                    if (any(source.get(key) != value for key, value in zip_folder.items())
                            or source.get('classification_status') != 'pending'
                            or source.get('sample_type') != 'negative' or source.get('negative_category_ids') != categories):
                        raise ValueError('素材不属于任务的待归集文件夹')
                    material['zip_folder_source'] = dict(source, classification_status='applied')
                    self.materials._write_row(db, material)
                self.materials._bump_revision(db)
            self._emit_members(db, ids)
            return {'affected':len(ids), **({'added':len(ids)-existing, 'already_present':existing} if report_counts and not categories_only else {})}
        if require_empty_gt:
            from .annotation_repository import AnnotationRepository
            # The same reentrant lifecycle fence also protects formal GT writes.
            # Read before Material's write transaction to avoid cross-DB lock order.
            with material_annotation_lifecycle_fence(self.materials.project_path):
                records = AnnotationRepository(self.materials.project_path).get_many(ids)
                conflicts = [identity for identity in ids if records[identity].get('boxes')]
                if conflicts:
                    raise ValueError('素材 ' + '、'.join(conflicts[:10]) + ' 存在正式GT目标框；本批未更改，请先处理冲突')
                return self._mutate(write)
        if action == 'add' and not categories_only:
            return self._add_with_annotation_transfer(
                ids, write, receipt=receipt, clear_annotations=clear_annotations,
                annotation_versions=versions,
            )
        return self._mutate(write, member_receipt=receipt) if receipt else self._mutate(write)

    @staticmethod
    def _keeps_current_target(record):
        return bool((record or {}).get('boxes')) or str((record or {}).get('annotation_state') or '') == 'annotated'

    def _add_with_annotation_transfer(self, ids, write, *, receipt, clear_annotations, annotation_versions=None):
        """Public-pool add under the "no current target GT" contract.

        The pool is a background source, so a member may not keep current formal
        target boxes. A transfer is bound to the exact annotation versions the
        caller reviewed: a newer GT revision is never cleared implicitly. The
        membership receipt is written with ``gt_conversion_status=pending`` before
        the annotation owner clears GT; after a successful clear the same receipt
        is completed with the prior version/digest evidence. A retry with the same
        operation ID therefore resumes the unfinished conversion instead of
        returning a false completed receipt.
        """
        from .annotation_repository import AnnotationRepository
        with material_annotation_lifecycle_fence(self.materials.project_path):
            annotations = AnnotationRepository(self.materials.project_path)

            def read_records():
                records = {}
                for offset in range(0, len(ids), 500):
                    records.update(annotations.get_many(ids[offset:offset + 500]))
                return records

            records = read_records()
            conflicts = [image_id for image_id in ids
                         if self._keeps_current_target(records.get(image_id))]
            if conflicts and not clear_annotations:
                raise NegativePoolAnnotationConflict(conflicts)
            expected = dict(annotation_versions or {})
            if conflicts and clear_annotations:
                missing = [image_id for image_id in conflicts if image_id not in expected]
                if missing:
                    raise NegativePoolAnnotationConflict(
                        missing,
                        versions={image_id: int((records.get(image_id) or {}).get('version') or 0)
                                  for image_id in missing},
                        code='NEGATIVE_POOL_ANNOTATION_VERSION_REQUIRED',
                    )
                changed = [image_id for image_id in conflicts
                           if int((records.get(image_id) or {}).get('version') or 0) != expected[image_id]]
                if changed:
                    raise NegativePoolAnnotationConflict(
                        changed,
                        versions={image_id: int((records.get(image_id) or {}).get('version') or 0)
                                  for image_id in changed},
                        code='NEGATIVE_POOL_ANNOTATION_VERSION_CHANGED',
                    )
            patch = {'gt_conversion_status': 'pending', 'annotation_versions': expected} if conflicts else None
            if receipt:
                result = self._mutate(write, member_receipt=receipt, result_patch=patch)
            else:
                result = self._mutate(write, result_patch=patch)
            if not conflicts and result.get('gt_conversion_status') != 'pending':
                return result
            if result.get('gt_conversion_status') == 'completed':
                return result

            # A retry may arrive after a partial failure. Re-read under the same
            # fence: the confirmed versions are either still current or a newer
            # GT exists (then fail closed and leave the receipt pending).
            records = read_records()
            remaining = [image_id for image_id in ids
                         if self._keeps_current_target(records.get(image_id))]
            confirmed = dict(result.get('annotation_versions') or {})
            confirmed.update(expected)
            if remaining:
                missing = [image_id for image_id in remaining if image_id not in confirmed]
                if missing:
                    raise NegativePoolAnnotationConflict(
                        missing,
                        versions={image_id: int((records.get(image_id) or {}).get('version') or 0)
                                  for image_id in missing},
                        code='NEGATIVE_POOL_ANNOTATION_VERSION_REQUIRED',
                    )
                changed = [image_id for image_id in remaining
                           if int((records.get(image_id) or {}).get('version') or 0) != confirmed[image_id]]
                if changed:
                    raise NegativePoolAnnotationConflict(
                        changed,
                        versions={image_id: int((records.get(image_id) or {}).get('version') or 0)
                                  for image_id in changed},
                        code='NEGATIVE_POOL_ANNOTATION_VERSION_CHANGED',
                    )
            cleared = []
            versions = {}
            if remaining:
                rows = []
                try:
                    for image_id in remaining:
                        record = records.get(image_id) or {}
                        cleared.append({
                            'image_id': str(image_id),
                            'version': int(record.get('version') or 0),
                            'content_digest': str(record.get('content_digest') or ''),
                            'boxes': len(record.get('boxes') or []),
                        })
                        rows.append({
                            'image_id': image_id,
                            'boxes': [],
                            'annotation_state': 'confirmed_empty',
                            'annotation_scope': [],
                            'expected_version': int(record.get('version') or 0),
                        })
                    annotations.record_transfer_evidence(
                        [{"image_id": image_id, "annotation": records.get(image_id) or {}}
                         for image_id in remaining],
                        operation_id=str((receipt or {}).get('operation_id') or ''),
                    )
                    persisted = annotations.upsert_many(rows, return_rows=True)
                    versions = {str(row['image_id']): int(row['version']) for row in persisted}
                except Exception as error:
                    raise ValueError(
                        'TRANSFER_PARTIAL: 素材已加入负样本池，但当前标注清理失败。原标注未被删除，'
                        '该素材在训练中按冲突处理；使用同一 operation_id 重试可继续完成收口'
                    ) from error
            result['gt_conversion_status'] = 'completed'
            result['cleared_annotations'] = len(cleared)
            result['annotation_transfer'] = cleared
            result['annotation_versions'] = versions
            if receipt:
                try:
                    self._complete_member_receipt(receipt, result)
                except Exception:
                    # The GT conversion is already committed; the receipt remains
                    # pending and a retry with the same identity completes it.
                    pass
            return result

    def _complete_member_receipt(self, receipt, result):
        """Persist the completed GT-conversion result on the existing receipt."""
        with closing(self.materials._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                ensure_change_log(db, (MATERIAL_STREAM, NEGATIVE_POOL_STREAM),
                                  self.materials.project_path.name)
                current = str(db.execute('SELECT revision FROM negative_pool_meta WHERE id=1').fetchone()[0])
                result['negative_pool_revision'] = str(int(current) + 1)
                updated = db.execute(
                    'UPDATE negative_pool_operations SET result_json=? WHERE operation_id=? AND identity=?',
                    (json.dumps(result), receipt['operation_id'], receipt['identity']),
                ).rowcount
                if not updated:
                    raise MemberOperationConflict('member operation receipt is missing')
                # Completing a pending receipt changes owner evidence; the owner
                # revision must advance with it or U3 sees same-revision drift.
                db.execute('UPDATE negative_pool_meta SET revision=revision+1 WHERE id=1')
                append_evidence_event(
                    db, "materials", "negative_pool_operations",
                    {
                        "operation_id": str(receipt['operation_id']),
                        "identity": str(receipt['identity']),
                        "result_json": json.dumps(result),
                    },
                    project_id=self.materials.project_path.name,
                )
                db.commit()
            except Exception:
                db.rollback()
                raise

    def set_positive_upload_intent(self, image_ids, label_codes):
        """Record labels the uploader plans to annotate, never formal GT.

        Empty codes are a legal ordinary-material confirmation: the uploader did
        not preselect a target, so no intent is persisted and no GT is written.
        This is intentionally separate from material.labels, label_counts and
        AnnotationRepository. A detector needs real boxes before these images
        can count as positive training evidence.
        """
        ids, codes = self._ids(image_ids), self._ids(label_codes)
        if not ids:
            raise ValueError('positive upload requires images')

        def write(db):
            records = []
            for image_id in ids:
                row = db.execute('SELECT m.* FROM materials m WHERE m.id=? AND '+_LIVE, (image_id,)).fetchone()
                if row is None:
                    raise ValueError('material missing or being deleted; no upload intent changed')
                record = self.materials._row_payload(row)
                if codes:
                    record['upload_intended_label_codes'] = list(codes)
                else:
                    record.pop('upload_intended_label_codes', None)
                records.append(record)
            for record in records:
                self.materials._write_row(db, record)
            self.materials._bump_revision(db)
            return {'affected': len(records), 'sample_type': 'positive', 'label_codes': codes}

        # Positive intent changes material metadata, not pool membership or its
        # revision. Existing training pool selections must not be invalidated.
        return self._mutate(write, initialize_pool=False)

    def query(self, *, algorithm_id='', query='', category_ids=(), labels=(), joined_days=None, joined_from=None, joined_to=None, review_status=None, uncategorized=False, page=1, page_size=50, ids_only=False, algorithm_membership=False, exclude_image_ids=(), id_limit=50000):
        if page < 1 or not 1 <= page_size <= 1000:
            raise ValueError('invalid pagination')
        if type(uncategorized) is not bool:
            raise ValueError('uncategorized must be boolean')
        clauses, params = [_LIVE], []
        if exclude_image_ids:
            clauses.append('m.id NOT IN (SELECT value FROM json_each(?))')
            params.append(json.dumps(exclude_image_ids))
        if algorithm_membership:
            if not str(algorithm_id).strip():
                raise ValueError('algorithm membership scope requires algorithm_id')
            available, membership, arguments = self.algorithm_scope_sql(algorithm_id)
            clauses.append(membership if available else '0 = 1')
            params.extend(arguments)
        if query:
            clauses.append("(m.filename LIKE ? OR m.id LIKE ? OR COALESCE(json_extract(m.payload_json,'$.name'),'') LIKE ?)")
            params.extend(['%'+query+'%']*3)
        if uncategorized:
            # "未分类" is a real predicate (no link row), not a category entity.
            clauses.append('NOT EXISTS (SELECT 1 FROM negative_pool_links l WHERE l.material_id=m.id)')
        for values, predicate in ((self._ids(category_ids), 'EXISTS (SELECT 1 FROM negative_pool_links l WHERE l.material_id=m.id AND l.category_id IN ({marks}))'), (self._ids(labels), 'EXISTS (SELECT 1 FROM material_labels ml WHERE ml.material_id=m.id AND ml.label_code IN ({marks}))')):
            if values:
                clauses.append(predicate.format(marks=','.join('?' for _ in values)))
                params.extend(values)
        if joined_days is not None:
            if joined_days not in (7,30):
                raise ValueError('joined_days must be 7 or 30')
            joined_from = (datetime.now(timezone.utc)-timedelta(days=joined_days)).isoformat()
        for value, operator in ((joined_from,'>='),(joined_to,'<=')):
            if value:
                parsed = datetime.fromisoformat(str(value).replace('Z','+00:00'))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                # A date-only upper bound includes that whole UTC calendar day.
                bound_operator = operator
                if operator == '<=' and len(str(value)) == 10:
                    parsed += timedelta(days=1)
                    bound_operator = '<'
                clauses.append('n.joined_at '+bound_operator+' ?')
                params.append(parsed.astimezone(timezone.utc).isoformat())
        # Original formal annotation projection, never target-specific negative approval.
        if review_status:
            clauses.append(_REVIEW+' = ?')
            params.append(review_status)
        base = ' FROM negative_pool_members n JOIN materials m ON m.id=n.material_id WHERE '+' AND '.join(clauses)
        with closing(self.materials._connect()) as db:
            if not self._exists(db):
                return {'items':[], 'total':0, 'page':page,'page_size':page_size}
            db.execute('BEGIN')
            total = db.execute('SELECT COUNT(*)'+base,params).fetchone()[0]
            if ids_only:
                if total > id_limit:
                    raise ValueError(f'筛选命中 {total} 张，单次操作最多 {id_limit} 张，请缩小范围' if id_limit != 50000
                                     else 'selection exceeds 50000; narrow filters')
                return {'items':[r[0] for r in db.execute('SELECT m.id'+base+' ORDER BY n.joined_at DESC,m.id',params)],'total':total,'limit':id_limit}
            rows = db.execute('SELECT m.*,n.joined_at,'+_REVIEW+' AS pool_review_status'+base+' ORDER BY n.joined_at DESC,m.id LIMIT ? OFFSET ?',params+[page_size,(page-1)*page_size]).fetchall()
            db.execute('CREATE TEMP TABLE pool_page(id TEXT PRIMARY KEY)')
            db.executemany('INSERT INTO pool_page VALUES (?)', ((r['id'],) for r in rows))
            links = {}
            for r in db.execute('SELECT l.material_id,c.* FROM negative_pool_links l JOIN negative_pool_categories c ON c.id=l.category_id JOIN pool_page p ON p.id=l.material_id'):
                links.setdefault(r['material_id'],[]).append({k:r[k] for k in ('id','name','enabled')})
            items=[]
            for row in rows:
                item=self.materials._row_payload(row)
                item['negative_pool']={'joined_at':row['joined_at'],'categories':links.get(row['id'],[]),'review_status':row['pool_review_status'],'training_usage':'unknown','algorithm_id':str(algorithm_id),'qualification':'pending_confirmation'}
                items.append(item)
            return {'items':items,'total':total,'page':page,'page_size':page_size,'total_pages':max(1,(total+page_size-1)//page_size)}

def negative_pool_qualification(materials, rows, effective_label_codes):
    """Page-only DTO from the existing formal GT owner, never pool membership."""
    from .annotation_repository import AnnotationRepository
    from .training_label_tasks import training_material_role, task_negative_confirmable
    codes = sorted(set(str(code) for code in effective_label_codes if str(code)))
    annotations = AnnotationRepository(materials.project_path)
    ids = [row['id'] for row in rows]
    formal = {}
    revision = annotations.current_revision()
    for offset in range(0, len(ids), 500):
        formal.update(annotations.get_many(ids[offset:offset+500]))
    result = {}
    for material in rows:
        identity = str(material['id'])
        annotation = formal[identity]
        current = {**material, **annotation, 'id': identity,
                   'annotation_source_content_sha256': annotation.get('source_content_sha256', ''),
                   'annotation_hash': annotation.get('content_digest', '')}
        contract = {'effective_label_codes': codes}
        role = training_material_role(current, contract)['role']
        qualification = ('confirmed_for_requested_scope' if role == 'confirmed_negative' else
                         'target_present' if role == 'positive' else
                         'pending_confirmation' if task_negative_confirmable(current, contract) else 'needs_review')
        result[identity] = {'qualification': qualification, 'role': role,
            'scope_kind': 'requested_labels', 'algorithm_qualification': 'not_evaluated',
            'effective_label_codes': codes, 'expected_version': int(annotation.get('version') or 0),
            'annotation_digest': str(annotation.get('content_digest') or ''),
            'source_content_sha256': str(material.get('content_sha256') or ''),
            'annotation_revision': revision}
    if annotations.current_revision() != revision:
        raise ValueError('formal annotations changed; refresh the pool')
    return result
