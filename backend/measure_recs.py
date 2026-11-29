"""
AI 추천 수정 후 측정 (P7 포트폴리오용, DB 변경 없음).
실행: cd backend && python measure_recs.py
결과는 화면 + measure_result.txt 에 저장된다.
"""
import os, django, statistics, logging, datetime
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); django.setup()
logging.basicConfig(level=logging.WARNING)  # ③단계(이유·관련도) 실패도 화면에 보이게
from django.conf import settings
from games.models import Game
from recommendations import services as S

# 수정 전 DB 기록(31b49b2)에 있던 프롬프트와 동일
PROMPTS = ['동물이 나오는 게임', '동물', '고양이가 나오는 게임', '강아지가 나오는 게임',
           '아기자기한 퍼즐 게임', '귀여운 공포게임', '음악이 좋은 게임 추천',
           '총 쏘는 게임', '아포칼립스 게임', '공포스러운 분위기에 RPG']

lines = []
def out(s=''):
    print(s); lines.append(s)

out(f'[점검] {datetime.datetime.now():%Y-%m-%d %H:%M}')
out(f'[점검] 키 로드={"OK" if settings.GMS_API_KEY else "FAIL(.env 확인)"} '
    f'| USE_LLM={settings.RECOMMEND_USE_LLM} | MODEL={settings.GMS_MODEL!r} | 게임 수={Game.objects.count()}')
scores, zero, fail = [], 0, 0
for p in PROMPTS:
    try:
        rs = S.generate_recommendations(p, limit=10)   # 폴백 없이 LLM 경로만
    except Exception as e:
        fail += 1; out(f'[FAIL] {p} -> {e}'); continue
    sc = [r['match_score'] for r in rs]; scores += sc; zero += (not sc)
    out(f'[OK] n={len(sc):2d} 100%={sc.count(100)} {sc} | {p}')
out(f'--- 프롬프트 {len(PROMPTS)} | LLM 실패 {fail} | 0건 {zero}')
if scores:
    out(f'관련도 최소/중앙/최대 = {min(scores)}/{statistics.median(scores)}/{max(scores)}'
        f' | 100% 비율 {scores.count(100)/len(scores):.0%} ({scores.count(100)}/{len(scores)})')
with open('measure_result.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))
print('\n→ measure_result.txt 저장 완료')
