"""Open-vocabulary game features. Labels are data, never a genre whitelist."""
import hashlib
import json
import unicodedata

KINDS = {'mechanic', 'theme', 'mood', 'quality'}


def fingerprint(game):
    value = [game.description, game.description_ko, getattr(game, 'source_tags', [])]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def normalize_label(label):
    return ' '.join(unicodedata.normalize('NFKC', label).casefold().split())


def validate_features(items, sources):
    """Store only grounded features; aliases aid retrieval, not proof of relevance."""
    if not isinstance(items, list) or len(items) > 40:
        raise ValueError('게임 특징 형식 오류')
    merged = {}
    for item in items:
        if not isinstance(item, dict) or item.get('kind') not in KINDS:
            raise ValueError('게임 특징 구분 오류')
        label, aliases, ids = item.get('label'), item.get('aliases', []), item.get('evidence_ids')
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 100:
            raise ValueError('게임 특징 이름 오류')
        if not isinstance(aliases, list) or len(aliases) > 10 or any(
            not isinstance(a, str) or not 1 <= len(a.strip()) <= 100 for a in aliases):
            raise ValueError('동의 표현 오류')
        if item.get('role') not in {'core', 'incidental', 'evaluation'}:
            raise ValueError('게임 특징 역할 오류')
        if item['kind'] == 'quality' and item['role'] != 'evaluation':
            raise ValueError('품질은 평가 근거가 필요합니다')
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in sources for i in ids):
            raise ValueError('게임 특징의 원문 근거 누락')
        key = (item['kind'], normalize_label(label), item['role'])
        feature = merged.setdefault(key, {'kind': key[0], 'label': key[1], 'role': key[2],
                                         'aliases': [], 'evidence': []})
        feature['aliases'] = sorted(set(feature['aliases'] + [normalize_label(a) for a in aliases]))
        for source_id in ids:
            if sources[source_id] not in feature['evidence']:
                feature['evidence'].append(sources[source_id].copy())
    return list(merged.values())


def current_features(game):
    profile = getattr(game, 'search_features', {}) or {}
    if profile.get('source_hash') != fingerprint(game):
        return []
    return profile.get('features', [])


def feature_text(game):
    return ' '.join(' '.join([f['label'], *f['aliases']]) for f in current_features(game))
