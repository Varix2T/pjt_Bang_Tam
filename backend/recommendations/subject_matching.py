"""제목·설명의 소재 표현과 근거 문장을 추출한다.

이 모듈은 실제 등장 여부나 귀여움 등의 의미를 확정하지 않는다.
긍정문과 부정문 모두 문맥 검증 단계에 전달한다.
"""

import html
import re
import unicodedata
from functools import lru_cache

from .search_intent import canonical_subject, subject_aliases


# 회사 이름에 포함된 동물 단어는 등장 근거로 사용하지 않는다.
# 전체 게임을 제외하는 목록이 아니라 해당 표현만 가리는 목록이다.
_NON_SUBJECT_PHRASES = {
    'dog': (
        'Naughty Dog',
        '너티 독',
        '너티독',
        'Beamdog',
        '빔독',
    ),
}

# 한국어 명사 뒤에서 허용할 대표 조사.
# 모든 한국어 표현을 처리하는 형태소 분석기는 아니다.
_PARTICLES = (
    '으로부터',
    '에게서',
    '한테서',
    '으로',
    '에게',
    '한테',
    '에서',
    '처럼',
    '보다',
    '까지',
    '부터',
    '하고',
    '이랑',
    '랑',
    '와',
    '과',
    '은',
    '는',
    '이',
    '가',
    '을',
    '를',
    '의',
    '에',
    '도',
    '만',
    '로',
)

_PARTICLE_PATTERN = '|'.join(
    re.escape(value)
    for value in sorted(_PARTICLES, key=len, reverse=True)
)

_COUNT_BEFORE = re.compile(
    r'(?:'
    r'\d+(?:[,.]\d+)*(?:\s*[십백천만억조])*'
    r'|(?:수)?[일이삼사오육칠팔구십백천만억조]+'
    r'|한두|두세|서너|대여섯|예닐곱'
    r'|한|두|세|네|다섯|여섯|일곱|여덟|아홉'
    r'|열|열한|열두|열세|열네|열다섯'
    r'|스무|스물한|서른|마흔|쉰|예순|일흔|여든|아흔'
    r'|몇|여러'
    r')\s*$'
)
_SENTENCE_BREAK = re.compile(r'(?<=[.!?。！？])\s+|\n+')


def clean_text(value):
    """HTML과 공백을 정리하되 문장·문단 경계는 유지한다."""
    text = unicodedata.normalize('NFKC', str(value or ''))
    text = html.unescape(text)
    text = re.sub(
        r'<\s*(?:br|/p|/div|/li)\b[^>]*>',
        '\n',
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r'<[^>]+>', ' ', text)
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[^\S\n]+', ' ', text)
    return text.strip()


@lru_cache(maxsize=256)
def _term_pattern(term):
    escaped = re.escape(term)

    if re.search(r'[가-힣]', term):
        # 강아지, 강아지가, 강아지들을 등의 형태를 찾는다.
        return re.compile(
            rf'(?<!\w){escaped}(?:들)?'
            rf'(?:{_PARTICLE_PATTERN})?(?!\w)',
            re.IGNORECASE,
        )

    # dog는 dogs와 별도 별칭이며 Dogma/underdog 내부에는 걸리지 않는다.
    return re.compile(
        rf'(?<!\w){escaped}(?!\w)',
        re.IGNORECASE,
    )


def _mask_phrase(text, phrase):
    """길이를 유지하며 표현을 가려 원문 위치를 보존한다."""
    pattern = re.compile(
        rf'(?<!\w){re.escape(phrase)}(?!\w)',
        re.IGNORECASE,
    )
    return pattern.sub(lambda match: ' ' * len(match.group()), text)


def _mask_non_subject_phrases(text, subject):
    masked = text

    for phrase in _NON_SUBJECT_PHRASES.get(subject, ()):
        masked = _mask_phrase(masked, phrase)

    return masked


def _is_distinctive_title(title):
    """일반 명사 하나인 제목까지 설명 전체에서 지우지는 않는다."""
    if re.search(r'[가-힣]', title):
        return len(title.replace(' ', '')) >= 4

    return len(re.findall(r'\w+', title)) >= 2


def find_subject_terms(text, subject):
    """어휘 일치만 반환한다. 의미상 등장 판정은 하지 않는다."""
    subject = canonical_subject(subject)
    text = clean_text(text)
    masked = _mask_non_subject_phrases(text, subject)

    found = []

    for term in subject_aliases(subject):
        for match in _term_pattern(term).finditer(masked):
            # "두 개", "10 개" 같은 수량 표현을 제외한다.
            # 붙여 쓴 "10개"는 앞쪽 단어 경계 조건에서 제외된다.
            if term == '개':
                prefix = masked[max(0, match.start() - 20):match.start()]
                if _COUNT_BEFORE.search(prefix):
                    continue

            if term not in found:
                found.append(term)
            break

    return found

def _title_variants(title):
    """전체 제목과 여러 단어로 구성된 본제·부제를 추출한다."""
    title = clean_text(title)

    variants = [title]

    # 예:
    # Sleeping Dogs: Definitive Edition -> Sleeping Dogs
    # Kane & Lynch 2: Dog Days -> Dog Days
    parts = re.split(r'\s*[:：]\s*', title)

    if len(parts) > 1:
        variants.extend(parts)

    result = []
    seen = set()

    for value in variants:
        value = value.strip()

        if not value:
            continue

        # 단어 하나인 부제를 무조건 제거하면 실제 동물 표현까지
        # 지울 수 있으므로 여러 단어인 표현만 사용한다.
        if len(re.findall(r'\w+', value)) < 2:
            continue

        key = value.casefold()

        if key not in seen:
            seen.add(key)
            result.append(value)

    return sorted(result, key=len, reverse=True)


def _mask_title_reference(text, title):
    """제목의 구두점 차이와 뒤에 붙은 한국어 조사를 허용해 가린다."""
    masked = text

    # 복합 조사까지 포함해 제목 뒤의 한국어 표현을 처리한다.
    suffixes = sorted(
        set(_PARTICLES) | {
            '에서는',
            '에서도',
            '에게는',
            '으로는',
            '이라고',
            '라는',
            '이란',
            '입니다',
            '이다',
        },
        key=len,
        reverse=True,
    )

    suffix_pattern = '|'.join(
        re.escape(value)
        for value in suffixes
    )

    for variant in _title_variants(title):
        tokens = re.findall(r'\w+', variant)

        # 공백·콜론·하이픈 등의 차이를 허용한다.
        # Watch Dogs: Legion == Watch Dogs Legion
        phrase_pattern = r'[\W_]*'.join(
            re.escape(token)
            for token in tokens
        )

        pattern = re.compile(
            rf'(?<!\w){phrase_pattern}'
            rf'(?=(?:(?:{suffix_pattern}))?(?!\w))',
            re.IGNORECASE,
        )

        masked = pattern.sub(
            lambda match: ' ' * len(match.group()),
            masked,
        )

    return masked

def _description_evidence(
    description,
    field,
    subject,
    titles,
    max_evidence,
):
    sentences = [
        sentence.strip()
        for sentence in _SENTENCE_BREAK.split(description)
        if sentence.strip()
    ]

    evidence = []
    seen = set()
    total_hits = 0

    for index, sentence in enumerate(sentences):
        searchable = sentence

        for title in titles:
            # 기존의 정확한 제목 표현 제거도 유지한다.
            if _is_distinctive_title(title):
                searchable = _mask_phrase(searchable, title)

            # 짧은 제목·부제·구두점 차이·한국어 조사도 처리한다.
            searchable = _mask_title_reference(searchable, title)

        terms = find_subject_terms(searchable, subject)

        if not terms:
            continue

        key = sentence.casefold()

        if key in seen:
            continue

        seen.add(key)
        total_hits += 1

        if len(evidence) >= max_evidence:
            continue

        context = ' '.join(
            sentences[max(0, index - 1):index + 2]
        )

        evidence.append({
            'field': field,
            'sentence': sentence,
            'context': context,
            'matched_terms': terms,
        })

    return evidence, total_hits > max_evidence


def extract_subject_evidence(game, subject, max_evidence=6):
    """게임 객체에서 대상 하나의 제목·설명 근거 후보를 추출한다."""
    if type(max_evidence) is not int or max_evidence < 1:
        raise ValueError('max_evidence는 1 이상의 정수여야 합니다.')

    subject = canonical_subject(subject)

    title_fields = {
        'title': clean_text(getattr(game, 'title', '')),
        'title_ko': clean_text(getattr(game, 'title_ko', '')),
    }

    titles = [
        value
        for value in title_fields.values()
        if value
    ]

    title_evidence = []

    for field, text in title_fields.items():
        terms = find_subject_terms(text, subject)

        if terms:
            title_evidence.append({
                'field': field,
                'text': text,
                'matched_terms': terms,
            })

    description_evidence = []
    truncated = False

    for field in ('description', 'description_ko'):
        description = clean_text(getattr(game, field, ''))

        rows, field_truncated = _description_evidence(
            description=description,
            field=field,
            subject=subject,
            titles=titles,
            max_evidence=max_evidence,
        )

        description_evidence.extend(rows)
        truncated = truncated or field_truncated

    return {
        'game_id': getattr(game, 'game_id', None),
        'subject': subject,
        'title_match': bool(title_evidence),
        'description_match': bool(description_evidence),
        'title_evidence': title_evidence,
        'description_evidence': description_evidence,
        'evidence_truncated': truncated,
        'semantic_status': 'not_checked',
    }


def collect_game_evidence(game, intent, max_evidence=6):
    """포함·제외 조건별로 근거를 만들고 수식어와 원문을 유지한다."""
    output = {
        'game_id': getattr(game, 'game_id', None),
        'required_subjects': [],
        'excluded_subjects': [],
    }

    for field in ('required_subjects', 'excluded_subjects'):
        for requirement in intent.get(field, []):
            evidence = extract_subject_evidence(
                game,
                requirement['subject'],
                max_evidence=max_evidence,
            )

            evidence['qualifiers'] = list(
                requirement.get('qualifiers', [])
            )
            evidence['source_quote'] = requirement.get(
                'source_quote',
                '',
            )

            output[field].append(evidence)

    return output