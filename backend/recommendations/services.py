"""사이트와 평가 도구가 공유하는 근거 기반 추천 진입점."""
from django.conf import settings
from .general_search import extract_general_intent, search_general_intent
from .gms import GMSError
from .search_runtime import search_scope, SearchBudgetExceeded


def search_recommendations(prompt, user=None, limit=10):
    if not settings.RECOMMEND_USE_LLM:
        raise GMSError('추천 서비스가 비활성화되어 있습니다.')
    with search_scope() as budget:
        try:
            intent = extract_general_intent(prompt)
            result = search_general_intent(intent, limit=limit,
                max_candidates=getattr(settings, 'SEARCH_MAX_CANDIDATES', 60))
        except SearchBudgetExceeded as exc:
            raise GMSError('검색 예산 안에서 검증을 완료하지 못했습니다.') from exc
        result['search_metrics'] = budget.snapshot()
    result['conditions'] = intent['conditions']
    result['status'] = ('partial' if result['partial'] else
                        'complete' if result['results'] else 'no_results')
    return result


def generate_recommendations(prompt, user=None, limit=10):
    """목록을 사용하는 평가 도구용 진입점. 랜덤 폴백 없음."""
    return search_recommendations(prompt, user=user, limit=limit)['results']
