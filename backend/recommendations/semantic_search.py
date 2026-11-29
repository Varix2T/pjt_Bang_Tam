"""필수 조건 필터링과 의미 검증 기반 추천 순위."""

from games.models import Game

from .subject_matching import collect_game_evidence
from .semantic_validation import validate_game_evidence


class SearchConstraintError(ValueError):
    """현재 검색 방식으로 안전하게 처리할 수 없는 조건이다."""


def filter_by_constraints(intent):
    """명시된 조건을 DB에 적용한다. 알 수 없는 속성은 통과시키지 않는다."""
    if intent.get('unresolved_constraints'):
        raise SearchConstraintError(
            '해석하거나 지원하지 못한 조건이 있습니다: '
            + ', '.join(intent['unresolved_constraints'])
        )

    if intent.get('named_games'):
        raise SearchConstraintError(
            '특정 게임과의 유사성 검색은 아직 연결하지 않았습니다. '
            '원하는 소재·장르·플레이 방식을 직접 입력해 주세요.'
        )

    qs = Game.objects.all()

    price_max = intent.get('price_max')
    if price_max is not None:
        qs = qs.filter(
            final_price__isnull=False,
            final_price__lte=price_max,
        )

    is_korean = intent.get('is_korean')
    if is_korean is not None:
        qs = qs.filter(is_korean=is_korean)

    mode_fields = {
        'single': 'is_singleplayer',
        'multi': 'is_multiplayer',
        'coop': 'is_coop',
    }

    for mode in intent.get('player_modes', []):
        if mode not in mode_fields:
            raise SearchConstraintError('지원하지 않는 플레이 모드입니다.')
        qs = qs.filter(**{mode_fields[mode]: True})

    # 여러 조건은 모두 충족해야 한다.
    for genre in intent.get('genres', []):
        qs = qs.filter(genres__genre_name=genre)

    for mood in intent.get('moods', []):
        qs = qs.filter(moods__mood_name=mood)

    for mood in intent.get('exclude_moods', []):
        qs = qs.exclude(moods__mood_name=mood)

    for platform in intent.get('platforms', []):
        qs = qs.filter(platforms__platform_name=platform)

    return qs.distinct().order_by('game_id')


def _lexical_candidate(evidence, operator):
    """의미 검증할 설명 근거가 있는지 확인한다."""
    required = evidence['required_subjects']

    if not required:
        return True

    matches = [
        bool(item['description_match'])
        for item in required
    ]

    return all(matches) if operator == 'all' else any(matches)


def _verified_tier(verified, operator):
    """탈락은 None, 제목+설명은 2, 설명만은 1, 속성만은 0."""
    # '없다'는 조건은 언급이 없다는 이유만으로 충족했다고 보지 않는다.
    # 제외 대상의 명시적 반증이 있어야 통과한다.
    for item in verified['excluded_subjects']:
        if item['status'] != 'contradicted':
            return None

    required = verified['required_subjects']

    if not required:
        return 0

    confirmed = [
        item
        for item in required
        if item['status'] == 'confirmed'
    ]

    if operator == 'all':
        if len(confirmed) != len(required):
            return None

        title_confirmed = all(
            item['title_literal']
            for item in confirmed
        )
    else:
        if not confirmed:
            return None

        title_confirmed = any(
            item['title_literal']
            for item in confirmed
        )

    return 2 if title_confirmed else 1


def _make_result(game, tier, verified):
    # 확률이 아니라 검색 근거 등급을 나타내는 고정 점수다.
    score = {
        2: 95,
        1: 80,
        0: 60,
    }[tier]

    reason = {
        2: '설명에서 요청 조건을 확인했고, 제목도 같은 대상을 가리킵니다.',
        1: '설명에서 요청한 대상과 수식 조건을 확인했습니다.',
        0: '저장된 정보에서 명시한 필터 조건을 충족합니다.',
    }[tier]

    return {
        'game_id': game.game_id,
        'match_score': score,
        'match_tier': tier,
        'reason': reason,
        'semantic_evidence': verified,
    }


def search_by_intent(intent, limit=10, max_candidates=10):
    """정규화된 의도를 받아 결과와 탐색 범위를 반환한다.

    GMS 오류는 호출부에 전달하며 랜덤 결과로 바꾸지 않는다.
    max_candidates는 의미 검증할 게임 수의 상한이다.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError('limit은 1 이상의 정수여야 합니다.')

    if type(max_candidates) is not int or max_candidates < 1:
        raise ValueError('max_candidates는 1 이상의 정수여야 합니다.')

    operator = intent.get('subject_operator', 'all')
    if operator not in {'all', 'any'}:
        raise SearchConstraintError('지원하지 않는 소재 조건 연산입니다.')

    has_subjects = bool(
        intent.get('required_subjects')
        or intent.get('excluded_subjects')
    )

    has_filters = bool(
        intent.get('genres')
        or intent.get('moods')
        or intent.get('exclude_moods')
        or intent.get('player_modes')
        or intent.get('platforms')
        or intent.get('price_max') is not None
        or intent.get('is_korean') is not None
    )

    qs = filter_by_constraints(intent)

    if not has_subjects and not has_filters:
        raise SearchConstraintError(
            '검색 조건을 찾지 못했습니다. 원하는 소재나 조건을 입력하세요.'
        )

    # 소재 조건이 없다면 DB 필터 결과를 고정된 순서로 반환한다.
    if not has_subjects:
        count = qs.count()
        empty_evidence = {
            'required_subjects': [],
            'excluded_subjects': [],
        }

        results = [
            _make_result(game, 0, empty_evidence)
            for game in qs[:limit]
        ]

        return {
            'results': results,
            'candidate_count': count,
            'checked_count': 0,
            'unchecked_count': 0,
            'partial': False,
        }

    candidates = []

    for game in qs.iterator(chunk_size=200):
        evidence = collect_game_evidence(game, intent)

        if not _lexical_candidate(evidence, operator):
            continue

        # 비용 제한 전에 검증 순서를 정하는 참고값이다.
        # 최종 순위는 반드시 의미 검증 후 결정한다.
        title_hints = sum(
            bool(item['title_match'])
            for item in evidence['required_subjects']
        )

        candidates.append((game, evidence, title_hints))

    candidates.sort(
        key=lambda item: (-item[2], item[0].game_id)
    )

    selected = candidates[:max_candidates]
    results = []

    for game, evidence, _ in selected:
        verified = validate_game_evidence(evidence)
        tier = _verified_tier(verified, operator)

        if tier is None:
            continue

        results.append(_make_result(game, tier, verified))

    # 같은 근거 등급에서는 game_id로 안정적으로 정렬한다.
    # 평점이나 LLM의 임의 점수로 등급을 뒤집지 않는다.
    results.sort(
        key=lambda result: (
            -result['match_tier'],
            result['game_id'],
        )
    )

    unchecked = len(candidates) - len(selected)

    return {
        'results': results[:limit],
        'candidate_count': len(candidates),
        'checked_count': len(selected),
        'unchecked_count': unchecked,
        'partial': unchecked > 0,
    }