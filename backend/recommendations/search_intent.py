"""의미 기반 게임 검색을 위한 의도 형식과 검증.

이 모듈은 다음 작업만 수행한다.
- 의도 데이터의 형식 검증
- 대상 이름의 정확한 별칭 정규화
- 사용자 원문 근거 확인
- 대상과 수식어의 연결 구조 보존

게임의 실제 등장 여부나 문맥은 판단하지 않는다.
그 판단은 별도의 근거 추출·의미 검증 단계에서 수행한다.
"""

import unicodedata


class IntentValidationError(ValueError):
    """검색 의도를 안전하게 사용할 수 없을 때 발생한다."""


# 별칭은 정확히 일치할 때만 정규화한다.
# "dog"가 포함된 모든 문자열을 개로 판단하지 않는다.
_CONCEPT_ALIASES = {
    'dog': (
        '개',
        '강아지',
        '반려견',
        '애완견',
        '멍멍이',
        '댕댕이',
        'dog',
        'dogs',
        'puppy',
        'puppies',
        'canine',
    ),
    'cat': (
        '고양이',
        '반려묘',
        '냥이',
        'cat',
        'cats',
        'kitten',
        'kittens',
    ),
    'rabbit': (
        '토끼',
        'rabbit',
        'rabbits',
        'bunny',
        'bunnies',
    ),
}

_ALLOWED_MODES = {'single', 'multi', 'coop'}
_ALLOWED_OPERATORS = {'all', 'any'}
_MAX_ITEMS = 20
_MAX_TEXT_LENGTH = 500


def normalize_text(value):
    """유니코드와 공백을 정리한다. 부분 일치 판단은 하지 않는다."""
    if not isinstance(value, str):
        raise IntentValidationError('문자열이 필요한 위치에 다른 값이 있습니다.')

    return ' '.join(
        unicodedata.normalize('NFKC', value).split()
    )


_ALIAS_TO_CONCEPT = {
    normalize_text(alias).casefold(): concept
    for concept, aliases in _CONCEPT_ALIASES.items()
    for alias in aliases
}


def canonical_subject(value):
    """정확한 별칭만 같은 개념으로 묶는다."""
    normalized = normalize_text(value)

    if not normalized:
        raise IntentValidationError('검색 대상 이름이 비어 있습니다.')

    return _ALIAS_TO_CONCEPT.get(
        normalized.casefold(),
        normalized.casefold(),
    )


def subject_aliases(value):
    """개념의 별칭을 반환한다. 검색·의미 판정은 호출부가 수행한다."""
    concept = canonical_subject(value)
    return list(_CONCEPT_ALIASES.get(concept, (concept,)))


def _string_list(value, field):
    if not isinstance(value, list):
        raise IntentValidationError(f'{field}는 배열이어야 합니다.')

    if len(value) > _MAX_ITEMS:
        raise IntentValidationError(
            f'{field} 항목이 너무 많습니다. 최대 {_MAX_ITEMS}개입니다.'
        )

    result = []
    seen = set()

    for item in value:
        text = normalize_text(item)

        if not text:
            raise IntentValidationError(f'{field}에 빈 문자열이 있습니다.')

        if len(text) > _MAX_TEXT_LENGTH:
            raise IntentValidationError(f'{field}의 항목이 너무 깁니다.')

        key = text.casefold()
        if key not in seen:
            seen.add(key)
            result.append(text)

    return result


def _source_quote(value, prompt, field):
    """원문에 실제 존재하는 인용인지 확인한다.

    인용이 존재한다고 의미 해석까지 옳다고 보장하지는 않는다.
    """
    quote = normalize_text(value)

    if not quote:
        raise IntentValidationError(f'{field}의 원문 근거가 비어 있습니다.')

    if len(quote) > _MAX_TEXT_LENGTH:
        raise IntentValidationError(f'{field}의 원문 근거가 너무 깁니다.')

    if quote.casefold() not in prompt.casefold():
        raise IntentValidationError(
            f'{field}의 원문 근거가 사용자 검색 문장에 없습니다.'
        )

    return quote


def _subject_requirements(value, prompt, field):
    if not isinstance(value, list):
        raise IntentValidationError(f'{field}는 배열이어야 합니다.')

    if len(value) > _MAX_ITEMS:
        raise IntentValidationError(f'{field} 항목이 너무 많습니다.')

    result = []
    seen = set()

    for index, item in enumerate(value):
        location = f'{field}[{index}]'

        if not isinstance(item, dict):
            raise IntentValidationError(f'{location}는 객체여야 합니다.')

        subject = canonical_subject(item.get('subject'))

        if len(subject) > _MAX_TEXT_LENGTH:
            raise IntentValidationError(f'{location}의 대상 이름이 너무 깁니다.')

        qualifiers = _string_list(
            item.get('qualifiers', []),
            f'{location}.qualifiers',
        )

        source_quote = _source_quote(
            item.get('source_quote'),
            prompt,
            f'{location}.source_quote',
        )

        key = (
            subject,
            tuple(sorted(q.casefold() for q in qualifiers)),
        )

        if key not in seen:
            seen.add(key)
            result.append({
                'subject': subject,
                'qualifiers': qualifiers,
                'source_quote': source_quote,
            })

    return result


def _named_games(value, prompt):
    if not isinstance(value, list):
        raise IntentValidationError('named_games는 배열이어야 합니다.')

    if len(value) > _MAX_ITEMS:
        raise IntentValidationError('named_games 항목이 너무 많습니다.')

    result = []
    seen = set()

    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise IntentValidationError(
                f'named_games[{index}]는 객체여야 합니다.'
            )

        name = normalize_text(item.get('name'))

        if not name or len(name) > _MAX_TEXT_LENGTH:
            raise IntentValidationError('게임 고유명사가 비었거나 너무 깁니다.')

        source_quote = _source_quote(
            item.get('source_quote'),
            prompt,
            f'named_games[{index}].source_quote',
        )

        key = name.casefold()
        if key not in seen:
            seen.add(key)
            result.append({
                'name': name,
                'source_quote': source_quote,
            })

    return result


def normalize_intent(data, prompt):
    """LLM 등의 의도 분석 결과를 검증하고 공통 형식으로 반환한다."""
    if not isinstance(data, dict):
        raise IntentValidationError('검색 의도는 JSON 객체여야 합니다.')

    prompt = normalize_text(prompt)

    if not prompt:
        raise IntentValidationError('검색 문장이 비어 있습니다.')

    required_subjects = _subject_requirements(
        data.get('required_subjects', []),
        prompt,
        'required_subjects',
    )
    excluded_subjects = _subject_requirements(
        data.get('excluded_subjects', []),
        prompt,
        'excluded_subjects',
    )

    subject_operator = data.get('subject_operator', 'all')
    if subject_operator not in _ALLOWED_OPERATORS:
        raise IntentValidationError(
            'subject_operator는 all 또는 any여야 합니다.'
        )

    # 같은 대상을 조건 없이 제외하면서 동시에 요구하면 충돌이다.
    unqualified_exclusions = {
        item['subject']
        for item in excluded_subjects
        if not item['qualifiers']
    }

    if any(
        item['subject'] in unqualified_exclusions
        for item in required_subjects
    ):
        raise IntentValidationError(
            '같은 대상을 동시에 요구하고 제외하고 있습니다.'
        )

    player_modes = _string_list(
        data.get('player_modes', []),
        'player_modes',
    )
    player_modes = [mode.casefold() for mode in player_modes]

    if any(mode not in _ALLOWED_MODES for mode in player_modes):
        raise IntentValidationError('지원하지 않는 플레이 모드가 있습니다.')

    price_max = data.get('price_max')
    if price_max is not None:
        if type(price_max) is not int or price_max < 0:
            raise IntentValidationError(
                'price_max는 0 이상의 정수 또는 null이어야 합니다.'
            )

    is_korean = data.get('is_korean')
    if is_korean is not None and type(is_korean) is not bool:
        raise IntentValidationError(
            'is_korean은 불리언 또는 null이어야 합니다.'
        )

    return {
        'schema_version': 1,
        'required_subjects': required_subjects,
        'excluded_subjects': excluded_subjects,
        'subject_operator': subject_operator,
        'named_games': _named_games(
            data.get('named_games', []),
            prompt,
        ),
        'genres': _string_list(data.get('genres', []), 'genres'),
        'moods': _string_list(data.get('moods', []), 'moods'),
        'exclude_moods': _string_list(
            data.get('exclude_moods', []),
            'exclude_moods',
        ),
        'player_modes': player_modes,
        'platforms': _string_list(
            data.get('platforms', []),
            'platforms',
        ),
        'price_max': price_max,
        'is_korean': is_korean,
        'unresolved_constraints': _string_list(
            data.get('unresolved_constraints', []),
            'unresolved_constraints',
        ),
    }