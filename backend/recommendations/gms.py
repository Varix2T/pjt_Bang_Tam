"""
GMS(AI 게이트웨이) 호출 클라이언트.

OpenAI 호환 규격(POST {BASE}/chat/completions, Bearer 인증)을 가정한다.
settings.GMS_MODEL 만 바꾸면 gpt / gemini / claude 모델을 교체할 수 있다.

⚠️ 실제 호출은 settings.RECOMMEND_USE_LLM 이 True 이고 키·BASE_URL 이
   설정돼 있을 때만 services.py 에서 일어난다. (그 전까지 토큰 0)
"""
import json

import requests
from django.conf import settings


class GMSError(Exception):
    """GMS 호출/파싱 관련 오류. API에서 실패 상태로 반환하며 랜덤 추천하지 않는다."""


def _endpoint():
    base = (settings.GMS_BASE_URL or '').rstrip('/')
    if not base:
        raise GMSError('GMS_BASE_URL 이 설정되지 않았습니다.')
    return f'{base}/chat/completions'


def chat(messages, *, temperature=0.4, json_mode=False, timeout=20, model=None):
    if not settings.GMS_API_KEY:
        raise GMSError('GMS_API_KEY(SSAFY_GMS_KEY)가 없습니다.')

    payload = {
        'model': model or settings.GMS_MODEL,
        'messages': messages,
        'temperature': temperature,
    }

    if json_mode:
        payload['response_format'] = {'type': 'json_object'}

    try:
        resp = requests.post(
            _endpoint(),
            headers={
                'Authorization': f'Bearer {settings.GMS_API_KEY}',
                'Content-Type': 'application/json',
            },
            json=payload,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise GMSError(
            f'GMS 연결 실패: {type(exc).__name__}'
        ) from exc

    if not resp.ok:
        try:
            body = resp.json()
        except ValueError:
            body = None

        if isinstance(body, dict):
            error = body.get('error', body)

            if isinstance(error, dict):
                detail = json.dumps(
                    {
                        'message': error.get('message'),
                        'type': error.get('type'),
                        'code': error.get('code'),
                        'param': error.get('param'),
                    },
                    ensure_ascii=False,
                )
            else:
                detail = str(error)
        else:
            detail = resp.text or '서버가 오류 설명을 반환하지 않았습니다.'

        # 오류 메시지에 인증 키가 포함되는 경우를 대비합니다.
        detail = detail.replace(
            settings.GMS_API_KEY,
            '[REDACTED]',
        )

        raise GMSError(
            f'HTTP {resp.status_code} / '
            f'모델={payload["model"]} / '
            f'상세={detail[:1500]}'
        )

    try:
        data = resp.json()
        content = data['choices'][0]['message']['content']
        from .search_runtime import current_budget
        if current_budget() and isinstance(data.get('usage'), dict):
            current_budget().usage(data['usage'])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise GMSError(
            'GMS 응답에서 번역 텍스트를 찾지 못했습니다.'
        ) from exc

    if not isinstance(content, str) or not content.strip():
        raise GMSError('GMS가 빈 텍스트를 반환했습니다.')

    return content


def chat_json(messages, **kwargs):
    """chat() 응답을 JSON(dict) 으로 파싱해 반환. 실패 시 GMSError."""
    kwargs.setdefault('json_mode', True)
    raw = chat(messages, **kwargs)
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError) as e:
        raise GMSError(f'JSON 파싱 실패: {e} / 원문 앞부분: {str(raw)[:200]}')
