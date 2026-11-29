# games/admin.py
import io
import json
import os
import tempfile

from django.contrib import admin, messages
from django.core.management import call_command, CommandError
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import path

from .models import (
    Game, Genre, Platform, Mood, GameTag, GamePlatform, Screenshot, GameVideo,
    SearchLog,
)


class GameTagInline(admin.TabularInline):
    model = GameTag
    extra = 1


class GamePlatformInline(admin.TabularInline):
    model = GamePlatform
    extra = 1


class ScreenshotInline(admin.TabularInline):
    model = Screenshot
    extra = 1


class GameVideoInline(admin.TabularInline):
    model = GameVideo
    extra = 1


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ['game_id', 'title', 'title_ko', 'translation_locked',
                    'final_price', 'metacritic_score', 'release_date']
    # 목록에서 한글 제목·잠금을 바로 수정 (LLM 오역 교정용)
    list_editable = ['title_ko', 'translation_locked']
    list_filter = ['is_korean', 'offline', 'translation_locked']
    search_fields = ['title', 'title_ko']
    inlines = [GameTagInline, GamePlatformInline,
               ScreenshotInline, GameVideoInline]
    # 목록 상단에 "RAWG 신작 가져오기" 버튼을 추가한 템플릿
    change_list_template = 'admin/games/game/change_list.html'
    actions = [
        'refresh_videos_action',
        'refresh_selected_prices_action',
        'translate_missing_action',
    ]

    @admin.action(description='선택한 게임의 미번역 제목·설명 번역')
    def translate_missing_action(self, request, queryset):
        from games.management.commands.translate_games import (
            MIN_LEN,
            _needs_translation,
        )

        selected = list(queryset.order_by('game_id'))

        if len(selected) > 10:
            self.message_user(
                request,
                '한 번에 최대 10개 게임을 선택하세요. '
                '번역은 GMS 크레딧을 사용하며 완료까지 시간이 걸립니다.',
                level=messages.WARNING,
            )
            return

        locked_count = sum(
            1 for game in selected if game.translation_locked
        )

        def needs_work(game):
            title_missing = (
                bool((game.title or '').strip())
                and _needs_translation(game.title_ko)
            )
            description_missing = (
                len((game.description or '').strip()) >= MIN_LEN
                and _needs_translation(game.description_ko)
            )
            return title_missing or description_missing

        targets = [
            game
            for game in selected
            if not game.translation_locked and needs_work(game)
        ]

        if not targets:
            self.message_user(
                request,
                '번역할 대상이 없습니다. '
                f'번역 잠금 게임은 {locked_count}개입니다. '
                '이미 번역된 항목과 원문이 없거나 너무 짧은 설명은 제외합니다.',
                level=messages.INFO,
            )
            return

        target_ids = [game.game_id for game in targets]
        out = io.StringIO()
        errors = io.StringIO()

        try:
            call_command(
                'translate_games',
                ids=','.join(str(game_id) for game_id in target_ids),
                titles=True,
                stdout=out,
                stderr=errors,
                no_color=True,
            )
        except Exception as exc:
            self.message_user(
                request,
                f'번역 작업이 중단되었습니다: {type(exc).__name__}. '
                '중단 전에 저장된 번역은 유지됩니다.',
                level=messages.ERROR,
            )
            return

        refreshed = list(
            Game.objects.filter(game_id__in=target_ids)
        )

        remaining = sum(
            1 for game in refreshed if needs_work(game)
        )
        missing_rows = len(target_ids) - len(refreshed)
        completed = len(refreshed) - remaining

        warning_lines = [
            line.strip()
            for line in errors.getvalue().splitlines()
            if line.strip()
        ]

        summary = (
            f'번역 대상 {len(target_ids)}개 / '
            f'번역 대상 필드 완료 {completed}개 / '
            f'미번역 잔여 {remaining}개 / '
            f'잠금 제외 {locked_count}개'
        )

        if missing_rows:
            summary += f' / 처리 후 조회되지 않은 게임 {missing_rows}개'

        has_warning = bool(
            remaining or missing_rows or warning_lines
        )

        self.message_user(
            request,
            summary,
            level=messages.WARNING if has_warning else messages.SUCCESS,
        )

        if warning_lines:
            self.message_user(
                request,
                '일부 번역 요청에서 오류·경고가 발생했습니다. '
                '게임 상세에서 결과를 확인한 뒤, '
                '미번역 게임만 다시 선택해 실행하세요.',
                level=messages.WARNING,
            )
    
    def get_urls(self):
        """기본 admin URL 에 신작 적재·영상 채우기 커스텀 URL 을 끼워넣는다."""
        custom = [
            path(
                'add-games/',
                self.admin_site.admin_view(self.add_more_games),
                name='games_game_add_more',
            ),
            path(
                'fill-videos/',
                self.admin_site.admin_view(self.fill_missing_videos),
                name='games_game_fill_videos',
            ),
            path(
                'refresh-prices/',
                self.admin_site.admin_view(self.refresh_prices_view),
                name='games_game_refresh_prices',
            ),
        ]
        return custom + super().get_urls()

    def _run_price_refresh(self, request, *, skipped=0, **options):
        """가격 갱신 명령을 실행하고 결과를 관리자 메시지로 표시한다."""
        out = io.StringIO()
        errors = io.StringIO()

        try:
            call_command(
                'refresh_prices',
                stdout=out,
                stderr=errors,
                no_color=True,
                **options,
            )
        except CommandError as exc:
            self.message_user(
                request,
                f'가격 갱신 명령을 완료하지 못했습니다: {exc}',
                level=messages.ERROR,
            )
            return
        except Exception as exc:
            self.message_user(
                request,
                f'가격 갱신 작업이 중단되었습니다: '
                f'{type(exc).__name__}. '
                '중단 전에 처리된 게임은 이미 저장됐을 수 있습니다.',
                level=messages.ERROR,
            )
            return

        output_lines = [
            line.strip()
            for line in out.getvalue().splitlines()
            if line.strip()
        ]

        error_lines = [
            line.strip()
            for line in errors.getvalue().splitlines()
            if line.strip()
        ]

        summary = next(
            (
                line
                for line in reversed(output_lines)
                if line.startswith('처리 결과:')
            ),
            None,
        )

        if summary is None:
            self.message_user(
                request,
                '가격 갱신 명령은 종료됐지만 처리 결과를 '
                '확인하지 못했습니다. '
                'refresh_prices 명령의 결과 출력을 확인하세요.',
                level=messages.WARNING,
            )
        else:
            if skipped:
                summary += (
                    f' / 유효한 Steam ID가 없어 제외한 게임 {skipped}개'
                )

            if error_lines or skipped:
                level = messages.WARNING
            elif summary.startswith('처리 결과: 대상 0개 /'):
                level = messages.INFO
            else:
                level = messages.SUCCESS

            self.message_user(
                request,
                summary,
                level=level,
            )

        if error_lines:
            # 관리자 화면이 길어지지 않도록 상세는 최대 3건만 표시한다.
            preview = ' / '.join(
                line[:250]
                for line in error_lines[:3]
            )

            remaining = len(error_lines) - 3
            if remaining > 0:
                preview += f' / 추가 안내 {remaining}건'

            self.message_user(
                request,
                f'가격 갱신 상세: {preview}',
                level=messages.WARNING,
            )

    def refresh_prices_view(self, request):
        """오래 갱신하지 않은 게임부터 최대 150개의 가격을 처리한다."""
        self._run_price_refresh(
            request,
            limit=150,
        )

        return redirect('admin:games_game_changelist')

    @admin.action(description='선택한 게임의 Steam 가격 갱신')
    def refresh_selected_prices_action(self, request, queryset):
        """선택한 게임 중 유효한 Steam ID가 있는 게임만 처리한다."""
        eligible_ids = list(
            queryset.filter(steam_id__gt=0)
            .values_list('game_id', flat=True)
        )

        skipped = queryset.count() - len(eligible_ids)

        if not eligible_ids:
            self.message_user(
                request,
                '선택한 게임에 유효한 Steam ID가 없어 '
                '가격 갱신을 실행하지 않았습니다.',
                level=messages.WARNING,
            )
            return

        self._run_price_refresh(
            request,
            ids=','.join(
                str(game_id)
                for game_id in eligible_ids
            ),
            skipped=skipped,
        )

    @admin.action(description='선택한 게임의 Steam 가격 갱신')
    def refresh_selected_prices_action(self, request, queryset):
        # Steam ID가 있는 게임만 가격 수집 대상으로 사용합니다.
        eligible = queryset.filter(steam_id__isnull=False)
        ids = ','.join(
            str(game_id)
            for game_id in eligible.values_list('game_id', flat=True)
        )

        skipped = queryset.filter(steam_id__isnull=True).count()

        if not ids:
            self.message_user(
                request,
                '선택한 게임에 Steam ID가 없어 가격을 갱신할 수 없습니다.',
                level=messages.WARNING,
            )
            return

        out = io.StringIO()
        errors = io.StringIO()

        try:
            call_command(
                'refresh_prices',
                ids=ids,
                stdout=out,
                stderr=errors,
            )
        except CommandError as exc:
            self.message_user(
                request,
                f'가격 갱신 명령을 완료하지 못했습니다: {exc}',
                level=messages.ERROR,
            )
            return
        except Exception as exc:
            self.message_user(
                request,
                f'가격 갱신 중 오류가 발생했습니다. '
                f'일부 게임은 이미 처리됐을 수 있습니다: {exc}',
                level=messages.ERROR,
            )
            return

        output_lines = out.getvalue().strip().splitlines()
        summary = (
            output_lines[-1]
            if output_lines
            else '가격 갱신 명령 실행이 종료되었습니다.'
        )

        error_lines = [
            line.strip()
            for line in errors.getvalue().splitlines()
            if line.strip()
        ]

        if skipped:
            summary += f' Steam ID가 없는 게임 {skipped}개는 제외했습니다.'

        if error_lines:
            # 메시지가 너무 길어지지 않도록 처음 3줄만 표시합니다.
            error_preview = ' / '.join(error_lines[:3])
            self.message_user(
                request,
                f'{summary} 오류·경고: {error_preview}',
                level=messages.WARNING,
            )
        else:
            self.message_user(
                request,
                summary,
                level=messages.INFO,
            )
    
    @admin.action(description='선택한 게임의 유튜브 영상 새로고침(리뉴얼)')
    def refresh_videos_action(self, request, queryset):
        """선택한 게임들의 영상을 새 것으로 교체한다(관리자 리뉴얼)."""
        ids = ','.join(str(g.game_id) for g in queryset)
        out = io.StringIO()
        try:
            call_command('backfill_videos', ids=ids, stdout=out)
            self.message_user(
                request, f'{queryset.count()}개 게임의 유튜브 영상을 새로 받았습니다.',
                level=messages.SUCCESS,
            )
        except Exception as e:
            self.message_user(
                request, f'영상 갱신 실패: {e}', level=messages.ERROR,
            )

    def fill_missing_videos(self, request):
        """영상이 없는(새로 추가된) 게임에만 영상을 채운다. 한 번에 최대 25개."""
        out = io.StringIO()
        try:
            call_command('backfill_videos', only_empty=True, limit=25, stdout=out)
            from django.db.models import Count
            remaining = (Game.objects.annotate(v=Count('videos'))
                         .filter(v=0).count())
            msg = '빠진 영상을 채웠습니다.'
            if remaining:
                msg += f' 아직 영상 없는 게임 {remaining}개 — 더 채우려면 다시 클릭하세요.'
            self.message_user(request, msg, level=messages.SUCCESS)
        except Exception as e:
            self.message_user(
                request, f'영상 채우기 실패: {e}', level=messages.ERROR,
            )
        return redirect('admin:games_game_changelist')

    def add_more_games(self, request):
        from datetime import timedelta
        from django.utils import timezone

        target = 10
        today = timezone.localdate()
        start_date = today - timedelta(days=90)
        date_range = f'{start_date.isoformat()},{today.isoformat()}'

        before_ids = set(
            Game.objects.values_list('game_id', flat=True)
        )

        out = io.StringIO()
        errors = io.StringIO()

        try:
            call_command(
                'load_games',
                start_page=1,
                page_size=20,
                ordering='-released',
                dates=date_range,
                only_new=True,
                target_new=target,
                max_pages=10,
                no_youtube=True,
                stdout=out,
                stderr=errors,
            )
        except Exception as exc:
            self.message_user(
                request,
                f'게임 수집이 중단되었습니다: {type(exc).__name__}. '
                '일부 게임은 이미 저장됐을 수 있습니다.',
                level=messages.ERROR,
            )
            return redirect('admin:games_game_changelist')

        new_ids = list(
            Game.objects.exclude(game_id__in=before_ids)
            .values_list('game_id', flat=True)
        )

        output_lines = out.getvalue().strip().splitlines()
        summary = (
            output_lines[-1]
            if output_lines
            else f'신규 게임 {len(new_ids)}개가 저장되었습니다.'
        )

        error_lines = [
            line.strip()
            for line in errors.getvalue().splitlines()
            if line.strip()
        ]

        if error_lines:
            preview = ' / '.join(error_lines[:3])
            self.message_user(
                request,
                f'{summary} 오류·경고: {preview}',
                level=messages.WARNING,
            )
        else:
            self.message_user(
                request,
                summary,
                level=(
                    messages.SUCCESS
                    if len(new_ids) >= target
                    else messages.WARNING
                ),
            )

        if not new_ids:
            return redirect('admin:games_game_changelist')

        translation_out = io.StringIO()
        translation_errors = io.StringIO()

        try:
            call_command(
                'translate_games',
                ids=','.join(str(game_id) for game_id in new_ids),
                titles=True,
                stdout=translation_out,
                stderr=translation_errors,
                no_color=True,
            )
        except Exception as exc:
            self.message_user(
                request,
                f'신규 게임 {len(new_ids)}개는 저장되었습니다. '
                f'번역 작업은 {type(exc).__name__}로 중단되었습니다. '
                '게임을 다시 적재할 필요는 없습니다.',
                level=messages.WARNING,
            )
        else:
            warning_text = translation_errors.getvalue().strip()

            if warning_text:
                self.message_user(
                    request,
                    f'신규 게임 {len(new_ids)}개는 저장되었습니다. '
                    '일부 번역이 완료되지 않았습니다. '
                    '게임 상세에서 번역 상태를 확인하고, '
                    '미번역 게임만 나중에 번역하세요.',
                    level=messages.WARNING,
                )
            else:
                self.message_user(
                    request,
                    f'신규 게임 {len(new_ids)}개를 저장하고 '
                    '번역 작업을 실행했습니다. '
                    '게임 상세에서 결과를 확인하세요.',
                    level=messages.INFO,
                )

        return redirect('admin:games_game_changelist')


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ['tag_id', 'genre_name']
    search_fields = ['genre_name']


@admin.register(Platform)
class PlatformAdmin(admin.ModelAdmin):
    list_display = ['platform_id', 'platform_name']
    search_fields = ['platform_name']


@admin.register(Mood)
class MoodAdmin(admin.ModelAdmin):
    list_display = ['mood_id', 'mood_name']
    search_fields = ['mood_name']


admin.site.register(Screenshot)
admin.site.register(GameVideo)


@admin.register(SearchLog)
class SearchLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'user', 'keyword', 'result_count', 'created_at']
    list_filter = ['created_at']
    search_fields = ['user__username', 'keyword']
    readonly_fields = ['user', 'keyword', 'result_game_ids', 'created_at']

    @admin.display(description='결과 수')
    def result_count(self, obj):
        return len(obj.result_game_ids or [])