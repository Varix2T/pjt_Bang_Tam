"""LLM의 의미 승인 결과에 추가적인 보수적 검사를 적용한다."""

import re

from .subject_matching import find_subject_terms


_CUTE_QUALIFIERS = {
    '귀여운',
    '귀여움',
    '귀엽다',
    'cute',
    'adorable',
}

_CUTE_WORDS = re.compile(
    r'\b(?:cute|cutest|cuter|adorable|adorably|cuteness)\b'
    r'|귀여[운움워웠울우]'
    r'|귀엽',
    re.IGNORECASE,
)

# 이 검사에서는 명백한 부정 표현이 있으면 재검토 대상으로 둔다.
# 문장의 정확한 부정 범위를 분석하는 기능은 아니다.
_NEGATIVE_WORDS = re.compile(
    r'\b(?:not|never|no|without)\b'
    r'|않|아니|없는|없다|없습니다|없어요',
    re.IGNORECASE,
)


def _unknown(result, reason):
    updated = dict(result)
    updated.update({
        'status': 'unknown',
        'title_literal': False,
        'title_evidence': None,
        'reason': reason,
    })
    return updated


def enforce_semantic_guards(result):
    """승인 근거가 부족하면 unknown으로 낮춘다.

    이 함수는 인용문의 존재 검증을 마친 결과에 적용한다.
    의미가 정확하다는 보장은 아니며 추가적인 필요조건 검사다.
    """
    if result.get('status') != 'confirmed':
        return result

    subject = result['subject']
    evidence = result.get('evidence') or {}
    quote = evidence.get('quote', '')

    if not find_subject_terms(quote, subject):
        return _unknown(
            result,
            '대표 인용문에 요청 대상의 명시적 근거가 없습니다.',
        )

    qualifier_rows = {
        row['qualifier']: row['evidence']['quote']
        for row in result.get('qualifier_evidence', [])
    }

    for qualifier in result.get('qualifiers', []):
        normalized = qualifier.strip().casefold()

        # 이번 수정은 귀여움 조건에 대한 명시적 근거 검사를 추가한다.
        # 다른 수식어의 의미 판정은 기존 검증을 사용한다.
        if normalized not in _CUTE_QUALIFIERS:
            continue

        qualifier_quote = qualifier_rows.get(qualifier, '')

        if not _CUTE_WORDS.search(qualifier_quote):
            return _unknown(
                result,
                '대상 등장 근거는 있으나 귀여움을 명시한 인용 근거가 없습니다.',
            )

        if not find_subject_terms(qualifier_quote, subject):
            return _unknown(
                result,
                '귀여움 인용문에 요청 대상이 함께 확인되지 않습니다.',
            )

        if _NEGATIVE_WORDS.search(qualifier_quote):
            return _unknown(
                result,
                '귀여움 근거에 부정 표현이 있어 추가 문맥 확인이 필요합니다.',
            )

    return result