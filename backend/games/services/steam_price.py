"""Steam 상세 정보를 조회하고 가격·한국어 지원·플레이 모드를 추출한다."""

from decimal import Decimal

import requests
from django.conf import settings


DETAIL_URL = settings.STEAM_APP_DETAIL_URL

_STEAM_SINGLE = {'single-player'}
_STEAM_MULTI = {
    'multi-player',
    'pvp',
    'online pvp',
    'shared/split screen pvp',
    'cross-platform multiplayer',
    'mmo',
}
_STEAM_COOP = {
    'co-op',
    'online co-op',
    'lan co-op',
    'shared/split screen co-op',
}


def _modes_from_categories(categories):
    """근거가 없으면 None, 있으면 플레이 모드 딕셔너리를 반환한다."""
    if not isinstance(categories, list):
        return None

    names = {
        str(category.get('description', '')).lower()
        for category in categories
        if isinstance(category, dict)
    }

    single = bool(names & _STEAM_SINGLE)
    multi = bool(names & _STEAM_MULTI)
    coop = bool(names & _STEAM_COOP)

    if not (single or multi or coop):
        return None

    return {
        'single': single,
        'multi': multi,
        'coop': coop,
    }


def _failed(message):
    """호출 실패. 가격 필드는 포함하지 않는다."""
    return {
        'status': 'failed',
        'error': message,
    }


def fetch_app_details(appid):
    """
    Steam 상세 정보를 반환한다.

    status:
        ok: 유효한 가격 또는 명시적인 무료 정보가 있음.
        unavailable: 정상 상세 응답이지만 가격을 확인할 수 없음.
        failed: 호출 또는 응답 검증 실패.

    기존 호출부와 호환되도록 initial_price, final_price,
    is_korean, modes는 기존 이름을 유지한다.
    """
    if not DETAIL_URL:
        return _failed('STEAM_APP_DETAIL_URL이 설정되지 않았습니다.')

    if isinstance(appid, bool):
        return _failed('유효하지 않은 Steam ID입니다.')

    try:
        appid = int(appid)
    except (TypeError, ValueError):
        return _failed('유효하지 않은 Steam ID입니다.')

    if appid <= 0:
        return _failed('Steam ID는 양수여야 합니다.')

    params = {
        'appids': appid,
        'cc': 'kr',
        'l': 'english',
    }

    try:
        response = requests.get(
            DETAIL_URL,
            params=params,
            timeout=15,
        )
        response.raise_for_status()
        body = response.json()

    except requests.Timeout:
        return _failed('Steam 응답 시간이 초과되었습니다.')

    except requests.HTTPError as exc:
        status_code = (
            exc.response.status_code
            if exc.response is not None
            else '알 수 없음'
        )
        return _failed(f'Steam HTTP 오류: {status_code}')

    except requests.RequestException as exc:
        return _failed(f'Steam 연결 오류: {type(exc).__name__}')

    except ValueError:
        return _failed('Steam 응답을 JSON으로 읽지 못했습니다.')

    if not isinstance(body, dict):
        return _failed('Steam 응답 형식이 올바르지 않습니다.')

    app = body.get(str(appid))

    if not isinstance(app, dict) or app.get('success') is not True:
        return _failed('Steam에서 해당 게임의 상세 정보를 제공하지 않았습니다.')

    info = app.get('data')

    if not isinstance(info, dict):
        return _failed('Steam 상세 데이터 형식이 올바르지 않습니다.')

    result = {
        'status': 'unavailable',
        'reason': '현재 응답에 가격 정보가 없습니다.',
        'modes': _modes_from_categories(info.get('categories')),
    }

    # 언어 정보 자체가 없으면 기존 한국어 지원 값을 덮어쓰지 않는다.
    languages = info.get('supported_languages')
    if isinstance(languages, str):
        result['is_korean'] = 'korean' in languages.lower()

    price = info.get('price_overview')

    if price is not None:
        if not isinstance(price, dict):
            result.update(
                status='failed',
                error='가격 정보 형식이 올바르지 않습니다.',
            )
            return result

        # 다른 통화 값을 원화로 저장하지 않는다.
        if price.get('currency') != 'KRW':
            result['reason'] = '원화 가격이 제공되지 않았습니다.'
            return result

        initial = price.get('initial')
        final = price.get('final')

        # bool도 int의 하위 타입이므로 type으로 정확히 검사한다.
        if (
            type(initial) is not int
            or type(final) is not int
            or initial < 0
            or final < 0
            or final > initial
        ):
            result.update(
                status='failed',
                error='가격 금액이 누락되었거나 유효하지 않습니다.',
            )
            return result

        result.update(
            status='ok',
            initial_price=Decimal(initial) / Decimal('100'),
            final_price=Decimal(final) / Decimal('100'),
        )
        result.pop('reason', None)
        return result

    # 가격 정보가 없어도 명시적으로 무료인 경우만 0원 처리한다.
    if info.get('is_free') is True:
        result.update(
            status='ok',
            initial_price=Decimal('0.00'),
            final_price=Decimal('0.00'),
        )
        result.pop('reason', None)

    return result


def fetch_price(appid):
    """기존 호출부를 위한 가격·언어 필드 반환 함수."""
    details = fetch_app_details(appid)

    return {
        key: details[key]
        for key in ('initial_price', 'final_price', 'is_korean')
        if key in details
    }