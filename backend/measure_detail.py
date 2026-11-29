"""
상세 페이지 응답 시간 측정 (P8 포트폴리오용, DB 변경 없음 — 끝나면 전부 롤백).

비교하는 것 (영상이 아직 없는 게임을 처음 열 때):
  [수정 전 재현] 예전 상세 API처럼, 상세 응답 안에서 YouTube 영상을 가져온 뒤 응답
                 = fetch_videos_for(game) + GET /games/{id}/
  [수정 후]      상세는 영상 없이 바로 응답          = GET /games/{id}/
                 영상은 별도 API가 나중에 채움       = GET /games/{id}/videos/

⚠️ YouTube 쿼터를 씀: 게임 1개당 검색 최대 6회(약 600 유닛). 기본 3개 게임 = 약 1,800 유닛.
⚠️ 같은 프로세스 안에서 Django 테스트 클라이언트로 재므로, 실제 네트워크 왕복 시간은 빠져 있음.

실행:  cd backend && python measure_detail.py        (게임 3개)
       cd backend && python measure_detail.py 5      (게임 5개)
결과는 화면 + measure_detail_result.txt 에 저장된다.
"""
import os, sys, time, random, statistics, logging, datetime
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django; django.setup()
logging.basicConfig(level=logging.WARNING)

from django.conf import settings
from django.db import transaction
from django.test import Client
from django.urls import reverse
from games.models import Game, GameVideo
from games.services.videos import fetch_videos_for

N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
lines = []
def out(s=''):
    print(s); lines.append(s)

def ms(t0):
    return (time.perf_counter() - t0) * 1000

client = Client(HTTP_HOST='127.0.0.1')
detail_url = lambda gid: reverse('api_v1:games:game-detail', kwargs={'game_id': gid})
videos_url = lambda gid: reverse('api_v1:games:game-videos', kwargs={'game_id': gid})

keys = getattr(settings, 'YOUTUBE_DATA_API_KEYS', []) or []
out(f'[점검] {datetime.datetime.now():%Y-%m-%d %H:%M}')
out(f'[점검] YouTube 키 {len(keys)}개 {"OK" if keys else "FAIL(.env 확인)"} | 게임 수={Game.objects.count()} | 측정 게임 수={N}')
out(f'[점검] URL 예시: {detail_url(1)} , {videos_url(1)}')

games = list(Game.objects.all())
random.seed(42)
sample = random.sample(games, min(N, len(games)))
before_counts = {g.game_id: GameVideo.objects.filter(game=g).count() for g in sample}

# 워밍업(첫 요청의 import·URL 해석 비용 제외)
client.get(detail_url(sample[0].game_id))

before, after_detail, after_videos, normal = [], [], [], []
for g in sample:
    try:
        with transaction.atomic():
            # 평소: 영상이 이미 있는 상태의 상세 응답
            t0 = time.perf_counter(); r = client.get(detail_url(g.game_id)); t_norm = ms(t0)
            if r.status_code != 200:
                raise RuntimeError(f'상세 응답 {r.status_code}')

            # [수정 전 재현] 영상 비우고 → 상세 안에서 YouTube 호출 후 응답
            GameVideo.objects.filter(game=g).delete()
            t0 = time.perf_counter()
            saved = fetch_videos_for(g)
            r = client.get(detail_url(g.game_id))
            t_before = ms(t0)

            # [수정 후] 영상 다시 비우고 → 상세 따로, 영상 따로
            GameVideo.objects.filter(game=g).delete()
            t0 = time.perf_counter(); r1 = client.get(detail_url(g.game_id)); t_after_d = ms(t0)
            t0 = time.perf_counter(); r2 = client.get(videos_url(g.game_id)); t_after_v = ms(t0)
            saved2 = len(r2.json()) if r2.status_code == 200 else -1

            transaction.set_rollback(True)   # 측정 중 바뀐 영상 데이터 원상복구

        flag = 'OK' if (saved > 0 and saved2 > 0) else 'WARN(영상 0개: 쿼터 소진/키 문제면 수정 전 시간이 짧게 나와 무효)'
        out(f'[{flag}] {g.title[:30]:30} | 평소 {t_norm:7.0f}ms | 수정 전 {t_before:7.0f}ms '
            f'| 수정 후 상세 {t_after_d:7.0f}ms + 영상 {t_after_v:7.0f}ms | 영상 {saved}/{saved2}개')
        if flag == 'OK':
            normal.append(t_norm); before.append(t_before)
            after_detail.append(t_after_d); after_videos.append(t_after_v)
    except Exception as e:
        out(f'[FAIL] {g.title[:30]} -> {e}')

out(f'--- 측정 {len(sample)}개 | 유효 {len(before)}개')
if before:
    med = statistics.median
    out(f'상세 첫 화면까지 (중앙값): 수정 전 {med(before)/1000:.2f}초 → 수정 후 {med(after_detail)/1000:.2f}초')
    out(f'영상 영역 채우기 (중앙값, 수정 후 별도 요청): {med(after_videos)/1000:.2f}초')
    out(f'참고: 영상이 이미 있는 평소 상세 응답 (중앙값): {med(normal)/1000:.2f}초')

after_counts = {g.game_id: GameVideo.objects.filter(game=g).count() for g in sample}
out(f'[검증] DB 영상 개수 원상복구 = {"OK" if after_counts == before_counts else "FAIL " + str(before_counts) + " -> " + str(after_counts)}')

with open('measure_detail_result.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))
print('\n→ measure_detail_result.txt 저장 완료')
