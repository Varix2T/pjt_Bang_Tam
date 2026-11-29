"""Typed DB predicates: unknown values never satisfy required conditions."""

import re
from decimal import Decimal


BOOL_FIELDS = {'is_singleplayer', 'is_multiplayer', 'is_coop', 'is_korean'}
MARKERS = {
    'is_singleplayer': r'혼자|싱글|single|솔로|협동\s*전용',
    'is_multiplayer': r'멀티|multi|여럿|여러\s*명',
    'is_coop': r'협동|협력|co.?op',
    'is_korean': r'한국어|한글|korean',
}


def validate_predicate(predicate, quote):
    if predicate is None:
        return None
    if not isinstance(predicate, dict):
        raise ValueError('DB 조건은 객체 또는 null이어야 합니다.')
    field, op, value = (predicate.get(k) for k in ('field', 'op', 'value'))
    if field in BOOL_FIELDS:
        if op != 'eq' or type(value) is not bool:
            raise ValueError('플레이 모드·언어 조건은 boolean 동등 비교여야 합니다.')
        if not re.search(MARKERS[field], quote, re.I):
            return None  # Keep this condition for semantic checking instead.
        if re.search(r'온라인|오프라인|로컬|화면|online|local|split|둘|셋|\d+\s*(?:명|인)', quote, re.I):
            return None
    elif field == 'final_price':
        if op not in ('lte', 'lt', 'gte', 'gt', 'eq') or type(value) is not int or value < 0:
            raise ValueError('가격 조건 형식 오류')
        amounts = []
        for match in re.finditer(r'(\d[\d,]*(?:\.\d+)?)\s*(만|천)?\s*원', quote):
            scale = {'만': 10000, '천': 1000, None: 1}[match[2]]
            amounts.append(Decimal(match[1].replace(',', '')) * scale)
        if '무료' in quote:
            amounts.append(Decimal(0))
        if Decimal(value) not in amounts:
            raise ValueError('가격 필터 값이 사용자 원문의 금액과 다릅니다.')
    else:
        raise ValueError('지원하지 않는 DB 필터 필드입니다.')
    return {'field': field, 'op': op, 'value': value}


def evaluate_predicate(game, predicate):
    actual = getattr(game, predicate['field'])
    if actual is None:
        return 'unknown'
    expected = predicate['value']
    if predicate['field'] in BOOL_FIELDS:
        matched = actual is expected
    else:
        actual, expected = Decimal(str(actual)), Decimal(str(expected))
        matched = {
            'eq': actual == expected, 'lte': actual <= expected, 'lt': actual < expected,
            'gte': actual >= expected, 'gt': actual > expected,
        }[predicate['op']]
    return 'met' if matched else 'not_met'


def required_db_passes(game, intent):
    return all(evaluate_predicate(game, c['db_filter']) == 'met'
               for c in intent['conditions']
               if c['strength'] == 'required' and c.get('db_filter'))


def db_check(game, condition, index):
    predicate = condition['db_filter']
    actual = getattr(game, predicate['field'])
    return {
        'index': index, 'status': evaluate_predicate(game, predicate),
        'evidence_ids': ['metadata:0'],
        'evidence': [{'field': 'metadata', 'quote': f"{predicate['field']}={actual}"}],
        'explanation': f"{condition['text']} — DB {predicate['field']}={actual}",
        'checked_by': 'database',
    }
