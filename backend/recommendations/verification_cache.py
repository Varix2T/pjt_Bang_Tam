"""Reusable preliminary checks for the same complete semantic condition set.

Conditions are not merged by fuzzy similarity. Reusing checks never skips the
query-specific independent review, and DB predicates are evaluated afresh.
"""
import copy
import hashlib
import json
import unicodedata
from pathlib import Path
from django.conf import settings
from django.core.cache.backends.filebased import FileBasedCache


def condition_key(condition):
    return json.dumps({k: (' '.join(unicodedata.normalize('NFKC', condition[k]).casefold().split())
                           if isinstance(condition.get(k), str) else condition.get(k))
                       for k in ('text', 'strength', 'aspect', 'db_filter')}, ensure_ascii=False, sort_keys=True)


def cache_context(game, intent, sources, policy):
    if (not getattr(settings, 'SEARCH_CACHE_ENABLED', True)
            or not getattr(settings, 'SEARCH_VERIFICATION_CACHE_ENABLED', True)
            or not getattr(settings, 'SEARCH_REVIEW_SUPPORT', True)):
        return None
    keys = {i: condition_key(c) for i, c in enumerate(intent['conditions']) if not c.get('db_filter')}
    if not keys or len(set(keys.values())) != len(keys):
        return None
    value = {'version': 1, 'game_id': game.game_id, 'conditions': sorted(keys.values()),
             'sources': sources, 'policy': policy, 'model': settings.SEARCH_AUDIT_MODEL,
             'endpoint': settings.GMS_BASE_URL}
    key = hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    directory = getattr(settings, 'SEARCH_VERIFICATION_CACHE_DIR',
                        Path(settings.BASE_DIR) / '.search-verification-cache')
    cache = FileBasedCache(str(directory), {'TIMEOUT': 7 * 86400, 'OPTIONS': {'MAX_ENTRIES': 30000}})
    return cache, key, keys


def restore(context, checks, sources):
    if context is None:
        return False
    cache, key, keys = context
    data = cache.get(key)
    if not isinstance(data, dict) or set(data) != set(keys.values()):
        return False
    replacements = {}
    for index, condition in keys.items():
        check = copy.deepcopy(data[condition])
        if check.get('status') not in ('met', 'unknown') or check.get('request_audit'):
            return False
        if check['status'] == 'met':
            ids = check.get('evidence_ids', [])
            if not ids or any(i not in sources for i in ids):
                return False
            if check.get('evidence') != [sources[i] for i in ids]:
                return False
        check['index'] = index
        if 'audit' in check:
            check['audit']['index'] = index
        replacements[index] = check
    for index, check in replacements.items():
        checks[index] = check
    return True


def remember(context, checks):
    if context is None:
        return
    cache, key, keys = context
    # A joint-request rejection must not be reused as a condition-level rejection.
    if any(checks[i].get('request_audit') for i in keys):
        return
    data = {condition: copy.deepcopy(checks[i]) for i, condition in keys.items()}
    for check in data.values():
        check.pop('independent_review', None)
    cache.set(key, data)
