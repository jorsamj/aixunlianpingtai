"""Folder confirmation for the existing v19 ZIP import owner."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import PurePosixPath
import json
from zipfile import BadZipFile

from PIL import Image

from .yolo_import import parse_detection_line


_USAGE = {
    'train': 'train', 'training': 'train', '训练集': 'train',
    'val': 'val', 'valid': 'val', 'validation': 'val', '验证集': 'val',
    'test': 'test', 'testing': 'test', '测试集': 'test',
}
_LABEL_TEXT_LIMIT = 32 * 1024 * 1024


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def folder_key(image_path):
    return PurePosixPath(image_path).parent.as_posix()


def sources_by_stem(paths):
    groups = defaultdict(list)
    for path in paths:
        groups[PurePosixPath(path).stem].append(path)
    return groups


def structured_image(reference, annotation_path, image_paths, image_stems):
    reference = str(reference or '').replace('\\', '/')
    if not reference or reference.startswith('/') or '..' in PurePosixPath(reference).parts:
        return None
    source = PurePosixPath(reference)
    parent = PurePosixPath(annotation_path).parent
    relative = (parent / source).as_posix()
    for candidate in ((reference, relative) if len(source.parts) > 1 else (relative, reference)):
        if candidate in image_paths:
            return candidate
    matches = image_stems.get(source.stem, ())
    for index in range(len(parent.parts) - 1, -1, -1):
        if parent.parts[index].casefold() in {'labels', 'annotations'}:
            mirrored = PurePosixPath(*parent.parts[:index], 'images', *parent.parts[index + 1:]) / source
            if mirrored.as_posix() in image_paths:
                return mirrored.as_posix()
            break
    if len(matches) > 1:
        raise ValueError(f'标注 {annotation_path} 无法唯一对应图片 {reference}，请提供完整来源路径或拆分导入')
    return matches[0] if matches else None


def yolo_sidecar(image_path, label_paths, label_stems, image_stems):
    path = PurePosixPath(image_path).with_suffix('.txt')
    parts = list(path.parts)
    for index in range(len(parts) - 2, -1, -1):
        if parts[index].lower() == 'images':
            alternate = PurePosixPath(*parts[:index], 'labels', *parts[index + 1:]).as_posix()
            if alternate in label_paths:
                return alternate
    if path.as_posix() in label_paths:
        return path.as_posix()
    candidates = label_stems.get(path.stem, ())
    if len(candidates) == 1 and len(image_stems.get(path.stem, ())) == 1:
        return candidates[0]
    return None


def inspect_image(archive, member):
    try:
        with archive.open(member) as stream, Image.open(stream) as decoded:
            width, height = decoded.size
            if width < 1 or height < 1 or (Image.MAX_IMAGE_PIXELS and width * height > Image.MAX_IMAGE_PIXELS):
                return None
            decoded.load()
        with archive.open(member) as stream:
            content = sha256()
            while chunk := stream.read(1024 * 1024):
                content.update(chunk)
        return width, height, content.hexdigest()
    except (OSError, ValueError, SyntaxError, BadZipFile, Image.DecompressionBombError):
        return None


def inspect_yolo_sidecar(archive, member, class_ids, dimensions):
    if member is None:
        return 'MISSING_SIDECAR', {}, ''
    if member.file_size > _LABEL_TEXT_LIMIT:
        return 'INVALID_ANNOTATION', {}, ''
    width, height = dimensions
    counts = Counter()
    invalid = False
    nonempty = False
    evidence = sha256()
    try:
        with archive.open(member) as source:
            for raw in source:
                evidence.update(raw)
                line = raw.decode('utf-8-sig').strip()
                if not line:
                    continue
                nonempty = True
                box, _ = parse_detection_line(line, class_ids)
                if box is None or box['w'] * width < 2 or box['h'] * height < 2:
                    invalid = True
                    continue
                counts[box['class_id']] += 1
    except (OSError, ValueError, BadZipFile):
        return 'INVALID_ANNOTATION', {}, ''
    if not nonempty:
        return 'EMPTY_SIDECAR', {}, evidence.hexdigest()
    if counts:
        return ('PARTIAL_ANNOTATION' if invalid else 'VALID_GT'), dict(counts), evidence.hexdigest()
    return 'INVALID_ANNOTATION', {}, evidence.hexdigest()


def folder_rows(images):
    result = {}
    for image in images:
        key = folder_key(image['path'])
        if key not in result:
            components = {part.casefold() for part in PurePosixPath(key).parts}
            roles = {_USAGE[part] for part in components if part in _USAGE}
            manual = bool(components & {'试验集', '评测集'})
            suggestion = next(iter(roles)) if len(roles) == 1 and not manual else 'unassigned'
            reason = ('用途目录冲突' if len(roles) > 1 else '目录术语需人工确认' if manual
                      else '匹配标准用途目录' if roles else '未匹配用途目录')
            result[key] = dict(folder_key=key, folder_path=key, suggested_usage=suggestion,
                               suggestion_reason=reason, confirmation_required=True,
                               image_count=0, annotated_count=0, annotation_formats=set())
        row = result[key]
        row['image_count'] += 1
        if image.get('annotation_format'):
            row['annotated_count'] += 1
            row['annotation_formats'].add(image['annotation_format'])
        if state := image.get('annotation_state'):
            counts = row.setdefault('annotation_states', {})
            counts[state] = counts.get(state, 0) + 1
            if state in {'MISSING_SIDECAR', 'EMPTY_SIDECAR', 'INVALID_ANNOTATION'}:
                groups = row.setdefault('annotation_groups', {})
                group = groups.setdefault(state, {'group_id': digest([key, state]), 'state': state,
                                                   'image_count': 0, 'example_path': image['path']})
                group['image_count'] += 1
    for row in result.values():
        if 'annotation_groups' in row:
            row['annotation_groups'] = list(row['annotation_groups'].values())
    return [{**result[key], 'annotation_formats': sorted(result[key]['annotation_formats'])} for key in sorted(result)]


def scan_identity(project_id, job_id, source_sha256, images, scan):
    evidence = {'project_id': project_id, 'job_id': job_id, 'source_sha256': source_sha256,
                   'images': [(row['path'], row.get('annotation_format')) for row in images],
                   'classes': scan.get('external_classes'), 'scan_kind': scan.get('scan_kind'),
                   'mapping_conflict': scan.get('folder_mapping_conflict')}
    if any('annotation_state' in row for row in images):
        evidence['annotation_evidence'] = [(row['path'], row.get('annotation_state'), row.get('class_ids'),
                                            row.get('annotation_member')) for row in images]
    if any('content_sha256' in row for row in images):
        evidence['content_evidence'] = [(row['path'], row.get('content_sha256'), row.get('annotation_sha256')) for row in images]
    return digest(evidence)


def image_rule(plan, path):
    if 'image_rules' in plan:
        return plan['image_rules'].get(path)
    return plan['rules'].get(folder_key(path))


def normalize_purposes(images, selected_paths, class_purposes, group_purposes, mapping, classes, active_labels, categories, image_purposes=None):
    source_classes = {str(row['class_id']) for row in classes if row.get('box_count')}
    if class_purposes.keys() != source_classes:
        raise ValueError('请确认扫描中有有效标注的全部原始类别')
    positive_classes = {key for key, rule in class_purposes.items() if rule['purpose'] == 'positive'}
    if mapping.keys() != positive_classes or not set(mapping.values()) <= active_labels:
        raise ValueError('只有正样本原始类别可映射到有效平台标签')
    for rule in class_purposes.values():
        if (rule['purpose'] == 'positive' and rule['category_id']) or (rule['purpose'] == 'negative' and rule['category_id'] not in categories):
            raise ValueError('负样本类别不存在或已停用')

    valid = {row['path']: row for row in images if row.get('content_sha256') and row.get('annotation_state') != 'INVALID_IMAGE'}
    selected = set(valid if selected_paths is None else selected_paths)
    if not selected or not selected <= valid.keys():
        raise ValueError('选择范围为空或包含损坏、未知图片')
    overrides = image_purposes or {}
    if not overrides.keys() <= selected:
        raise ValueError('逐图用途必须指向当前扫描范围内的图片')
    groups = {group['group_id']: group for folder in folder_rows(valid[path] for path in sorted(selected))
              for group in folder.get('annotation_groups', [])}
    for key, rule in group_purposes.items():
        group = groups.get(key)
        kind, category = rule['purpose'], rule['category_id']
        if (not group or (kind == 'negative' and (group['state'] == 'INVALID_ANNOTATION' or category not in categories))
                or (kind != 'negative' and category)):
            raise ValueError('无标注图片分组或负样本归属无效')

    excluded = {path for path, rule in overrides.items() if rule['purpose'] == 'exclude'}
    if any(overrides[path]['category_id'] for path in excluded):
        raise ValueError('排除图片不应包含负样本分类')
    selected -= excluded
    if not selected:
        raise ValueError('请保留至少一张待导入图片')

    by_content = defaultdict(list)
    for path in sorted(selected):
        row = valid[path]
        state = row['annotation_state']
        key = folder_key(path)
        usage = row['split'] if row.get('split') in {'train', 'val', 'test'} else 'unassigned'
        original = [str(class_id) for class_id in row.get('class_ids', [])]
        approved = [class_id for class_id in original if class_id in positive_classes]
        negative = sorted({class_purposes[class_id]['category_id'] for class_id in original if class_id not in positive_classes})
        kind = 'unclassified'
        if approved:
            kind = 'positive'
        elif negative and state == 'VALID_GT' and usage != 'test':
            kind = 'negative'
        elif state in {'MISSING_SIDECAR', 'EMPTY_SIDECAR', 'INVALID_ANNOTATION'}:
            decision = group_purposes.get(digest([key, state]), {})
            kind = decision.get('purpose', 'unclassified')
            if kind == 'negative' and usage == 'test':
                kind = 'unclassified'
            negative = [decision['category_id']] if kind == 'negative' else []
        if path in overrides:
            decision = overrides[path]
            kind, category = decision['purpose'], decision['category_id']
            if kind == 'negative':
                if usage == 'test' or state == 'INVALID_ANNOTATION' or category not in categories:
                    raise ValueError('逐图负样本分类无效，或图片属于 Test/标注损坏')
                negative = [category]
                approved = []
            elif category:
                raise ValueError('只有逐图负样本可选择负样本分类')
            elif kind == 'positive' and state == 'VALID_GT' and not approved:
                raise ValueError('逐图正样本需要至少一个已映射的正样本标签')
            elif kind == 'positive' and state == 'INVALID_ANNOTATION':
                raise ValueError('标注损坏的图片不能逐图确认正样本')
            elif kind == 'unclassified':
                approved = []
        by_content[row['content_sha256']].append((path, {
            'folder_key': key, 'usage_intent': usage, 'sample_type': kind,
            'intended_label_codes': sorted({mapping[class_id] for class_id in approved}),
            'negative_category_ids': negative if kind == 'negative' else [],
            'source_content_sha256': row['content_sha256'], 'source_annotation_state': state,
            'source_annotation_member': row.get('annotation_member'), 'source_annotation_sha256': row.get('annotation_sha256'),
            'source_class_ids': original, 'positive_class_ids': approved,
        }))

    rules = {}
    for alternatives in by_content.values():
        path, rule = alternatives[0]
        if len(alternatives) > 1:
            rule['duplicate_sources'] = [other_path for other_path, _ in alternatives[1:]]
            fields = ('usage_intent', 'sample_type', 'intended_label_codes', 'negative_category_ids', 'source_annotation_sha256')
            if any(any(rule[field] != other[field] for field in fields) for _, other in alternatives[1:]):
                usage = 'test' if any(other['usage_intent'] == 'test' for _, other in alternatives) else 'unassigned'
                rule.update(usage_intent=usage, sample_type='unclassified', intended_label_codes=[],
                            negative_category_ids=[], positive_class_ids=[], conflict='DUPLICATE_PURPOSE_OR_GT')
        rules[path] = rule
    return sorted(selected), rules


def normalize_rules(images, selected_paths, rules, active_labels, categories):
    image_paths = {row['path'] for row in images}
    selected = set(selected_paths or image_paths)
    if not selected or not selected <= image_paths:
        raise ValueError('选择含有不属于当前扫描的图片')
    selected_rows = {row['folder_key']: row for row in folder_rows(row for row in images if row['path'] in selected)}
    normalized = {}
    for rule in rules:
        key = rule.get('folder_key')
        if not isinstance(key, str) or key not in selected_rows or key in normalized:
            raise ValueError('文件夹不存在、重复或未在导入范围内')
        usage, kind = rule.get('usage_intent'), rule.get('sample_type')
        if usage not in ('train', 'val', 'test', 'unassigned') or kind not in ('positive', 'negative', 'unclassified'):
            raise ValueError(f'{key}：请确认用途和素材类型')
        codes = rule.get('intended_label_codes', [])
        groups = rule.get('negative_category_ids', [])
        if any(not isinstance(values, list) or any(not isinstance(value, str) for value in values)
               for values in (codes, groups)):
            raise ValueError(f'{key}：标签和分类必须是 ID 列表')
        codes, groups = sorted(set(codes)), sorted(set(groups))
        if kind == 'positive' and (not codes or groups or not set(codes) <= active_labels):
            raise ValueError(f'{key}：请选择有效平台目标标签')
        if kind == 'negative' and (not groups or codes or not set(groups) <= categories):
            raise ValueError(f'{key}：请选择当前项目的有效负样本分类')
        if kind == 'unclassified' and (codes or groups or selected_rows[key]['annotated_count']):
            raise ValueError(f'{key}：含外部标注的文件夹必须确认映射及归集类型')
        normalized[key] = dict(folder_key=key, usage_intent=usage, sample_type=kind,
                               intended_label_codes=codes, negative_category_ids=groups)
    if normalized.keys() != selected_rows.keys():
        raise ValueError('所有待导入图片所在的文件夹都必须明确确认')
    return sorted(selected) if selected != image_paths else [], normalized
