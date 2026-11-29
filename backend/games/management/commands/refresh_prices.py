"""Steam 가격 갱신 및 결과 집계."""

import math
import time

from django.core.management.base import BaseCommand, CommandError
from django.db.models import F
from django.utils import timezone

from games.models import Game
from games.services import steam_price


class Command(BaseCommand):
    help = (
        'Steam 가격을 갱신합니다. '
        '유효한 가격을 받은 경우에만 가격과 갱신 시각을 저장합니다.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--limit',
            type=int,
            default=None,
            help='최대 처리 게임 수',
        )
        parser.add_argument(
            '--ids',
            type=str,
            default=None,
            help='처리할 game_id 목록. 예: 12,45',
        )
        parser.add_argument(
            '--sleep',
            type=float,
            default=2.0,
            help='게임별 요청 사이 대기 시간(초)',
        )

    def handle(self, *args, **opts):
        limit = opts['limit']
        delay = opts['sleep']

        if limit is not None and limit < 1:
            raise CommandError('--limit은 1 이상이어야 합니다.')

        if not math.isfinite(delay) or delay < 0:
            raise CommandError('--sleep은 유한한 0 이상의 숫자여야 합니다.')

        qs = Game.objects.filter(steam_id__gt=0)

        if opts['ids'] is not None:
            parts = [
                part.strip()
                for part in opts['ids'].split(',')
            ]

            if not parts or any(not part for part in parts):
                raise CommandError(
                    '--ids에 게임 ID를 입력하세요. 예: --ids 12,45'
                )

            try:
                ids = [int(part) for part in parts]
            except ValueError as exc:
                raise CommandError(
                    '--ids에는 정수 ID만 입력하세요.'
                ) from exc

            if any(game_id <= 0 for game_id in ids):
                raise CommandError('게임 ID는 양수여야 합니다.')

            ids = sorted(set(ids))
            qs = qs.filter(game_id__in=ids)

            eligible_ids = set(
                qs.values_list('game_id', flat=True)
            )
            excluded_ids = sorted(set(ids) - eligible_ids)

            if excluded_ids:
                self.stderr.write(
                    '제외된 ID: '
                    + ', '.join(str(game_id) for game_id in excluded_ids)
                    + ' — 게임이 없거나 유효한 Steam ID가 없습니다.'
                )

        qs = qs.order_by(
            F('price_updated_at').asc(nulls_first=True),
            'game_id',
        )

        if limit is not None:
            qs = qs[:limit]

        games = list(qs)

        self.stdout.write(
            f'가격 수집 대상 {len(games)}개 '
            '(갱신 시각이 없는 게임, 오래된 게임 순)'
        )

        changed = 0
        unchanged = 0
        unavailable = 0
        failed = 0

        for index, game in enumerate(games):
            if index > 0:
                time.sleep(delay)

            label = f'ID {game.game_id} / {game.title}'

            try:
                details = steam_price.fetch_app_details(game.steam_id)
                status = details.get('status')

                if status == 'unavailable':
                    unavailable += 1
                    self.stderr.write(
                        f'[가격 미제공] {label}: '
                        f'{details.get("reason", "가격을 확인할 수 없습니다.")} '
                        '기존 가격과 갱신 시각을 유지합니다.'
                    )
                    continue

                if status != 'ok':
                    failed += 1
                    self.stderr.write(
                        f'[실패] {label}: '
                        f'{details.get("error", "알 수 없는 응답입니다.")} '
                        '기존 가격과 갱신 시각을 유지합니다.'
                    )
                    continue

                initial = details.get('initial_price')
                final = details.get('final_price')

                if initial is None or final is None:
                    failed += 1
                    self.stderr.write(
                        f'[실패] {label}: 가격 필드가 누락되었습니다. '
                        '기존 가격과 갱신 시각을 유지합니다.'
                    )
                    continue

                price_changed = (
                    game.initial_price != initial
                    or game.final_price != final
                )

                game.initial_price = initial
                game.final_price = final
                game.price_updated_at = timezone.now()

                update_fields = [
                    'initial_price',
                    'final_price',
                    'price_updated_at',
                ]

                if 'is_korean' in details:
                    game.is_korean = details['is_korean']
                    update_fields.append('is_korean')

                game.save(update_fields=update_fields)

                if price_changed:
                    changed += 1
                    self.stdout.write(
                        f'[가격 변경] {label}: '
                        f'정가 {initial:,.0f}원 / 현재가 {final:,.0f}원'
                    )
                else:
                    unchanged += 1
                    self.stdout.write(
                        f'[변동 없음] {label}: 현재가 {final:,.0f}원'
                    )

            except Exception as exc:
                failed += 1
                self.stderr.write(
                    f'[실패] {label}: {type(exc).__name__}'
                )

        self.stdout.write(
            f'처리 결과: 대상 {len(games)}개 / '
            f'가격 변경 {changed}개 / '
            f'변동 없음 {unchanged}개 / '
            f'가격 미제공 {unavailable}개 / '
            f'실패 {failed}개'
        )