"""Exercise the real Django route with the current DB; roll back diagnostic logs."""
import os, json
from pathlib import Path
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import override_settings
from rest_framework.test import APIClient
from recommendations.models import RecommendationLog
client = APIClient()
user = get_user_model().objects.first()
assert user is not None, 'A local user is required'
client.force_authenticate(user)
count = RecommendationLog.objects.count()
reports = []
with override_settings(ALLOWED_HOSTS=['testserver']), transaction.atomic():
    for query, expected, forbidden in [
        ('친구와 온라인으로 함께 요리하는 게임', {468}, {304, 3}),
        ('농사를 짓고 마을 주민과 관계를 쌓는 게임', {48}, {140, 280, 604, 625}),
        ('혼자 할 수 있는 공간 이동 포털 퍼즐 게임', {3, 6}, set()),
    ]:
        response = client.post('/api/v1/recommend/', {'prompt_input': query}, format='json')
        data = response.json()
        assert response.status_code == 200, data
        rows = data['results']
        ids = [r['game']['id'] for r in rows]
        scores = [r['match_score'] for r in rows]
        assert expected <= set(ids) and not (forbidden & set(ids)), ids
        assert all(type(s) is int and 0 <= s <= 100 for s in scores)
        assert scores == sorted(scores, reverse=True)
        assert all(r['semantic_evidence']['ranking']['policy'] == 'evidence_rubric_v2_individual' for r in rows)
        history = client.get('/api/v1/recommend/logs/'+str(data['log_id'])+'/')
        assert history.json() == data
        reports.append({'query': query, 'http': response.status_code, 'result_ids': ids,
                        'scores': scores, 'history_equal': True,
                        'pipeline': data['search_metadata']['pipeline']})
    transaction.set_rollback(True)
assert RecommendationLog.objects.count() == count
report = {'queries': reports, 'diagnostic_logs_rolled_back': True}
Path('evaluation_reports/api_verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False))
