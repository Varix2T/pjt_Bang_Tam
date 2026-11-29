# 외부 API를 실제 호출하지 않고 별도의 테스트 DB에서 실행하는 용도

import io
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from games.models import Game
from games.views import NewReleaseGamesView


class NewGameImportTests(TestCase):
    def test_existing_game_is_skipped_and_target_stops_import(self):
        Game.objects.create(
            title='Existing game',
            rawg_id=100,
        )

        rows = [
            {'id': 100, 'name': 'Existing game'},
            {'id': 101, 'name': 'New game'},
            {'id': 102, 'name': 'Another new game'},
        ]

        def save_game(rawg_id, opts):
            Game.objects.create(
                title=f'Game {rawg_id}',
                rawg_id=rawg_id,
            )

        output = io.StringIO()

        with patch(
            'games.management.commands.load_games.rawg.fetch_game_list',
            return_value=rows,
        ), patch(
            'games.management.commands.load_games.Command._load_one',
            side_effect=save_game,
        ) as load_one:
            call_command(
                'load_games',
                only_new=True,
                target_new=1,
                max_pages=2,
                sleep=0,
                stdout=output,
                stderr=io.StringIO(),
            )

        self.assertEqual(load_one.call_count, 1)
        self.assertTrue(Game.objects.filter(rawg_id=101).exists())
        self.assertFalse(Game.objects.filter(rawg_id=102).exists())
        self.assertIn('신규 1개', output.getvalue())
        self.assertIn('건너뜀 1개', output.getvalue())


class NewReleaseTests(TestCase):
    def test_future_game_is_excluded(self):
        today = timezone.localdate()

        released = Game.objects.create(
            title='Released game',
            rawg_id=200,
            release_date=today,
            required_age=0,
        )

        Game.objects.create(
            title='Future game',
            rawg_id=201,
            release_date=today + timedelta(days=30),
            required_age=0,
        )

        request = APIRequestFactory().get(
            '/api/v1/games/new-releases/'
        )

        with patch(
            'games.views._apply_age_filter',
            side_effect=lambda queryset, request: queryset,
        ):
            response = NewReleaseGamesView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['title'], released.title)