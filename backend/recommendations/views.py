from rest_framework import generics, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from games.models import Game
from .models import RecommendationLog, RecommendationResult
from .serializers import (
    RecommendationLogSerializer, RecommendationLogListSerializer,
)
from django.db import transaction
from .services import search_recommendations
from .semantic_search import SearchConstraintError
from .gms import GMSError


class RecommendView(APIView):
    """
    POST /recommend/  AI 추천 받기
    prompt_input → 추천 결과 + 로그 저장
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        raw_prompt = request.data.get('prompt_input')
        prompt = raw_prompt.strip() if isinstance(raw_prompt, str) else ''
        if not prompt or len(prompt) > 2000:
            return Response({'detail': '검색어를 1~2000자로 입력해 주세요.', 'status': 'invalid'}, status=400)
        try:
            search = search_recommendations(prompt, user=request.user)
        except SearchConstraintError:
            return Response({'status': 'unsupported', 'detail': '조건을 충분히 해석하지 못했습니다. 원하는 활동과 필수 조건을 구체적으로 입력해 주세요.'}, status=422)
        except (GMSError, ValueError):
            return Response({'status': 'error', 'detail': '추천 검증을 완료하지 못했습니다. 잠시 후 다시 시도해 주세요.'}, status=503)
        metadata = {k: search[k] for k in (
            'status', 'pipeline', 'conditions', 'partial', 'candidate_count',
            'checked_count', 'unchecked_count', 'verification_error_count')}
        metadata.update({k: search[k] for k in ('search_metrics', 'stop_reason', 'verification_batches') if k in search})
        with transaction.atomic():
            log = RecommendationLog.objects.create(
                user=request.user, prompt_input=prompt, search_metadata=metadata)
            RecommendationResult.objects.bulk_create([
                RecommendationResult(log=log, game_id=r['game_id'],
                    reason=r.get('reason', ''), match_score=r.get('match_score'),
                    semantic_evidence=r['semantic_evidence'])
                for r in search['results']
            ])

        # 4) 저장된 형태로 응답
        log.refresh_from_db()
        serializer = RecommendationLogSerializer(
            log, context={'request': request}
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


class RecommendLogListView(generics.ListAPIView):
    """GET /recommend/logs/  최근 추천 기록 (본인 것)"""
    permission_classes = [IsAuthenticated]
    serializer_class = RecommendationLogListSerializer

    def get_queryset(self):
        return RecommendationLog.objects.filter(user=self.request.user)\
                                        .prefetch_related('results')


class RecommendLogDetailView(generics.RetrieveAPIView):
    """GET /recommend/logs/{log_id}/  추천 기록 상세 (본인 것만)"""
    permission_classes = [IsAuthenticated]
    serializer_class = RecommendationLogSerializer
    lookup_url_kwarg = 'log_id'

    def get_queryset(self):
        # 본인 로그만 조회 가능 → 남의 것 접근 시 404
        return RecommendationLog.objects.filter(user=self.request.user)\
            .prefetch_related('results__game__genres')


class RecommendLogDestroyView(generics.DestroyAPIView):
    """DELETE /recommend/logs/{log_id}/delete/  추천 기록 삭제 (본인 것만)"""
    permission_classes = [IsAuthenticated]
    lookup_url_kwarg = 'log_id'

    def get_queryset(self):
        return RecommendationLog.objects.filter(user=self.request.user)
