"""Score only eligible results against an absolute, evidence-based rubric.

Scores are ranking points, not probabilities. Equal evidence may receive equal
points; neither result count, insertion ID nor relative min/max changes scores.
"""
import json
import copy

RANK_RUBRIC = '''검색 원문과 검증된 인용 근거만 사용하라. 제목 인지도, 인기, ID, 입력 순서, 외부 지식은 점수 근거가 아니다.
source_context는 인용 속 대상·장소·수단의 뜻을 구별하는 자료다. 문맥을 무시하고 같은 단어라는 이유로 정확히 일치한다고 평가하지 마라.
요청과 관련된 일부 요소가 있다는 것과 요청한 활동 자체가 중심이라는 것을 구별하라. 다른 대상·장소·수단으로 바꾸어 해석해야 맞는 경우 specificity를 낮춰라.
각 게임을 아래 고정 척도로 평가한다. 다른 후보가 추가되어도 동일한 근거의 등급은 같아야 한다.
specificity(0~4): 4=요청한 행동·대상·수단·관계가 정확하고 구체적으로 일치, 3=명확히 일치하나 넓은 수준,
2=관련은 있지만 일부 요구의 구체성이 약함, 1=주변적인 관련, 0=직접 관련 근거 없음.
prominence(0~4): 4=요청한 활동/특성이 게임을 대표하는 반복 구조, 3=여러 주요 시스템 중 하나,
2=지원되는 부수 활동/모드, 1=짧거나 드문 요소, 0=중심성 근거 없음.
단, 분위기·품질 요청은 플레이 장르의 중심성을 평가하지 말고 요청한 분위기/품질이 얼마나 명시적으로 부각되는지 평가하라.
evidence_quality(0~4): 4=구체적인 작동 방식·관계·평가가 직접 설명됨, 3=명시적 속성 나열 또는 속성 태그,
2=넓은 분류 수준의 근거, 1=간접적·모호한 근거, 0=근거 없음.
외부 태그 하나는 그 속성을 확인하지만 상세한 품질 평가와 동일하지 않다. 인용 개수나 문장 길이 자체에 가산하지 마라.
같은 사실의 번역/반복은 추가 근거가 아니다. 긴 설명, 멋진 게임 이름에 가산하지 마라.
영어와 한국어의 근거 가치는 같다. 한 문장이라도 정확한 관계를 직접 설명하면 4등급이 가능하다.
세 차원은 독립적으로 판단한다. 구체적인 설명이 짧다는 이유로 specificity나 prominence까지 함께 낮추지 마라.
통과 판정이나 활동의 존재만으로 4등급을 주지 마라. 각 척도를 0부터 근거에 따라 평가하라.
요청한 여러 요소가 각각 나열되어 있다는 것과 그 요소를 연결한 플레이 방법이 설명되어 있다는 것은 다르다.
원문이 요구한 대상·장소·수단이 일부 다르거나 연결 관계가 불명확하면 specificity는 2 이하이다.
주요 시스템 중 하나라는 근거는 prominence=3이다. 게임을 대표하는 반복 활동이라는 근거가 있어야 4이다.
활동 목록이나 기능 존재만 명시하면 evidence_quality=3 이하이다. 활동의 구체적인 수행 방법이나 결과까지 직접 설명해야 4이다.
reason에는 일치의 구체성, 중심성, 근거 품질 각각의 이유와 한계를 구분해서 적어라.
필수 조건 전체를 평가하고 각 필수 의미 조건에서 적어도 한 개의 evidence_refs를 인용하라.
추가 선호와 가격·언어·플레이 인원 조건은 서버가 따로 계산하므로 세 등급은 필수 의미 조건만 평가한다.
모두 같은 등급이어도 괜찮다. 순위를 만들기 위해 점수를 억지로 다르게 하지 마라.'''

RANK_PROMPT = '한 게임의 인용 자료만으로 검색 관련성의 세 차원을 각각 평가한다. 이전 통과 여부나 점수는 알 수 없다. 새 게임을 추천하지 마라.\n' + RANK_RUBRIC + '''
반환 형식은 rankings 배열을 가진 JSON 객체다. 배열의 각 항목은 다음 필드를 모두 포함한다.
game_id: 입력 게임 번호 그대로인 정수.
specificity, prominence, evidence_quality: 각 척도로 독립적으로 판단한 0~4 정수.
evidence_refs: 실제 인용의 condition_index와 evidence_index 정수 쌍을 가진 객체들의 배열.
reason: 실제 인용 내용이 각 등급을 뒷받침하는 이유를 설명하는 한국어 문자열.
required_mismatches: 필수 조건과 인용 사이에 확인된 불일치가 있으면 condition_index, reason, evidence_refs를 가진 객체의 배열, 없으면 빈 배열.
불일치는 점수와 별도다. 구체적 필수 대상·장소·수단·관계를 다른 것으로 대체해야 맞거나 근거가 그 관계를 입증하지 못하면 기록하라.
단순히 설명이 짧거나 중심성이 낮다는 이유로 불일치를 만들어내지 마라. 추가 선호의 미충족도 여기에 넣지 마라.
reason에서 필수 수단/대상이 다르거나 없다고 판단했다면 required_mismatches에도 반드시 같은 내용을 기록하라.
모든 입력 game_id에 정확히 한 번씩 답하고 자료에 존재하는 evidence_refs를 반드시 인용하라.
reason 필드를 생략하거나 예시 문구를 그대로 반환하지 마라.'''


def ranking_request(intent, game_id, checks, context=None):
    indices = {i for i, c in enumerate(intent['conditions'])
               if c['strength'] == 'required' and not c.get('db_filter')}
    quotes = []
    for check in checks:
        if check['index'] in indices:
            for j, evidence in enumerate(check.get('evidence', [])[:3]):
                quotes.append({'condition_index': check['index'], 'evidence_index': j,
                               'field': evidence.get('field'), 'quote': evidence['quote']})
    return {'query': intent.get('query', ''),
            'required_conditions': [{'index': i, **{k: v for k, v in intent['conditions'][i].items()
                                                  if k != 'terms'}} for i in sorted(indices)],
            'games': [{'game_id': game_id, 'verified_evidence': quotes, 'source_context': context or {}}]}


def checked_grade(row, request):
    """Validate references and enforce the rubric's ceiling for tag-only evidence."""
    game = request['games'][0]
    pk = game['game_id']
    quotes = {(q['condition_index'], q['evidence_index']): q for q in game['verified_evidence']}
    row = copy.deepcopy(row)
    # Providers may express a pair as [condition, evidence]. This is a lossless
    # schema normalization, never an invented reference or relaxed validation.
    if isinstance(row, dict) and isinstance(row.get('evidence_refs'), list):
        row['evidence_refs'] = [
            {'condition_index': ref[0], 'evidence_index': ref[1]}
            if isinstance(ref, list) and len(ref) == 2 and all(type(v) is int for v in ref)
            else ref for ref in row['evidence_refs']]
    grade = copy.deepcopy(validate_rankings({'rankings': [row]}, {pk: set(quotes)})[pk])
    mismatches = grade.get('required_mismatches')
    if not isinstance(mismatches, list):
        raise ValueError('필수 조건 불일치 검사 누락: required_mismatches 배열이 필요합니다')
    indices = {q['condition_index'] for q in game['verified_evidence']}
    for mismatch in mismatches:
        if (not isinstance(mismatch, dict) or type(mismatch.get('condition_index')) is not int
                or mismatch['condition_index'] not in indices
                or not isinstance(mismatch.get('reason'), str) or not mismatch['reason'].strip()):
            raise ValueError('필수 조건 불일치 응답 오류')
        evidence_refs = mismatch.get('evidence_refs')
        if not isinstance(evidence_refs, list) or not evidence_refs or any(
            not isinstance(ref, dict) or type(ref.get('condition_index')) is not int
            or type(ref.get('evidence_index')) is not int
            or ref['condition_index'] != mismatch['condition_index']
            or (ref['condition_index'], ref['evidence_index']) not in quotes for ref in evidence_refs
        ):
            raise ValueError('필수 조건 불일치의 실제 인용 근거가 없습니다')
    used = [quotes[(ref['condition_index'], ref['evidence_index'])] for ref in grade['evidence_refs']]
    # A classification label can confirm an attribute, but cannot substantiate
    # detailed operation/quality or how prominent that attribute is in play.
    if all(q['field'] in {'source_tag', 'mood', 'metadata'} for q in used):
        grade['prominence'] = min(grade['prominence'], 3)
        grade['evidence_quality'] = min(grade['evidence_quality'], 3)
        grade['evidence_cap'] = 'classification_only'
    return grade


def score_components(grades, preferred_hits=0, preferred_count=0):
    # Required semantic fit dominates preference; no bonus merely for passing.
    semantic = (50 * grades['specificity'] + 30 * grades['prominence']
                + 20 * grades['evidence_quality']) / 4
    preference = preferred_hits / preferred_count if preferred_count else None
    value = semantic if preference is None else semantic * .8 + preference * 20
    return round(value), {'semantic_points': semantic, 'preference_ratio': preference,
                          'weights': {'specificity': 50, 'prominence': 30, 'evidence_quality': 20}}


def rank_results(intent, results, call, contexts=None):
    if not results:
        return results
    semantic_indices = {i for i, c in enumerate(intent['conditions'])
                        if c['strength'] == 'required' and not c.get('db_filter')}
    preferred = [i for i, c in enumerate(intent['conditions']) if c['strength'] == 'preferred']
    grades_by_id = {}
    for result in results:
        if not semantic_indices:
            continue
        pk = result['game_id']
        evidence = result['semantic_evidence']
        request = ranking_request(intent, pk, evidence['checks'], (contexts or {}).get(pk))
        if evidence.get('ranking_grade') is not None:
            # Production already scored this within the candidate's budget.
            # Sorting must not trigger a second scoring call.
            grades_by_id[pk] = checked_grade(evidence['ranking_grade'], request)
            continue
        # Offline replay / review-disabled configurations use the same absolute
        # rubric, but still send only one game. The raw response cache is now
        # independent of result count, ordering, and unrelated candidates.
        messages = [{'role': 'system', 'content': RANK_PROMPT},
                    {'role': 'user', 'content': json.dumps(request, ensure_ascii=False)}]
        for attempt in range(2):
            response = call(messages, audit=True, timeout=60)
            try:
                rows = response.get('rankings') if isinstance(response, dict) else None
                if not isinstance(rows, list) or len(rows) != 1:
                    raise ValueError('한 게임의 관련도 평가가 필요합니다')
                row = copy.deepcopy(rows[0])
                # With exactly one input/output game the top-level form is
                # unambiguous. Preserve the provider's explicit value; never
                # synthesize [] when the inspection was omitted altogether.
                if isinstance(row, dict) and 'required_mismatches' in response:
                    if ('required_mismatches' in row
                            and row['required_mismatches'] != response['required_mismatches']):
                        raise ValueError('필수 조건 불일치 응답끼리 모순됩니다')
                    row['required_mismatches'] = response['required_mismatches']
                grades_by_id[pk] = checked_grade(row, request)
                break
            except ValueError as exc:
                if attempt:
                    raise
                messages.append({'role': 'assistant', 'content': json.dumps(response, ensure_ascii=False)})
                messages.append({'role': 'user', 'content': (
                    f'검증 오류: {exc}. 방금 응답을 수정해 JSON 전체를 다시 작성하라. '
                    '각 항목은 game_id, specificity, prominence, evidence_quality, evidence_refs, reason, required_mismatches를 모두 포함해야 한다. '
                    'required_mismatches는 항상 배열이며 불일치가 없으면 []이다. '
                    '불일치 항목에는 condition_index, reason, evidence_refs를 넣어라. '
                    'reason은 인용 근거에 따른 실제 등급 설명이어야 하며 예시 문구를 복사하지 마라. '
                    '각 게임의 모든 필수 의미 조건을 evidence_refs에 한 번 이상 포함하라.'
                )})
    for result in results:
        checks = result['semantic_evidence']['checks']
        hits = sum(checks[i]['status'] == 'met' for i in preferred)
        grades = grades_by_id.get(result['game_id'])
        if grades is None:
            # Boolean/price-only searches do not have a semantic basis for differentiation.
            score = round(100 if not preferred else 80 + 20 * hits / len(preferred))
            details = {'policy': 'verified_constraints_only', 'preference_hits': hits,
                       'preference_count': len(preferred)}
        else:
            score, details = score_components(grades, hits, len(preferred))
            details.update(grades, policy='evidence_rubric_v2_individual')
        result['match_score'] = score
        result['semantic_evidence']['ranking'] = details
    # A genuine tie remains a tie. ID is used only for stable display, not as evidence.
    return sorted(results, key=lambda r: (-r['match_score'], r['game_id']))


def validate_rankings(response, allowed_refs):
    rows = response.get('rankings') if isinstance(response, dict) else None
    if not isinstance(rows, list):
        raise ValueError('관련도 평가 응답 형식 오류')
    found = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('관련도 평가 항목 오류')
        pk = row.get('game_id')
        if type(pk) is not int or pk not in allowed_refs or pk in found:
            raise ValueError('관련도 평가 게임 번호 오류')
        for key in ('specificity', 'prominence', 'evidence_quality'):
            if type(row.get(key)) is not int or not 0 <= row[key] <= 4:
                raise ValueError('관련도 등급은 0~4 정수여야 합니다')
        refs = row.get('evidence_refs')
        if not isinstance(refs, list) or not refs or any(
            not isinstance(ref, dict) or type(ref.get('condition_index')) is not int
            or type(ref.get('evidence_index')) is not int
            or (ref['condition_index'], ref['evidence_index']) not in allowed_refs[pk] for ref in refs):
            raise ValueError('관련도 평가의 실제 인용 근거가 없습니다')
        if not isinstance(row.get('reason'), str) or not row['reason'].strip():
            raise ValueError('관련도 평가 이유 누락')
        if row['reason'].strip() in {'등급을 뒷받침하는 짧은 한국어 설명', '인용에 근거한 실제 평가 이유를 여기에 작성'}:
            raise ValueError('reason에 예시 문구가 아닌 실제 인용 근거에 따른 평가 이유를 작성해야 합니다')
        if {ref['condition_index'] for ref in refs} != {i for i, _ in allowed_refs[pk]}:
            raise ValueError('일부 필수 조건의 관련도 인용 근거가 누락되었습니다')
        found[pk] = row
    if set(found) != set(allowed_refs):
        raise ValueError('관련도 평가 게임 누락')
    return found
