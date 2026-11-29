import io
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from games.models import Game
from games.services import steam_price
from games.views import GameDetailView


class SteamPriceParsingTests(TestCase):
    def fetch_with(self, info):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            '123': {
                'success': True,
                'data': info,
            }
        }

        with patch.object(
            steam_price,
            'DETAIL_URL',
            'https://example.invalid/appdetails',
        ), patch.object(
            steam_price.requests,
            'get',
            return_value=response,
        ):
            return steam_price.fetch_app_details(123)

    def test_explicit_free_game_returns_zero(self):
        result = self.fetch_with({'is_free': True})

        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['initial_price'], Decimal('0'))
        self.assertEqual(result['final_price'], Decimal('0'))

    def test_missing_price_is_not_free(self):
        result = self.fetch_with({'is_free': False})

        self.assertEqual(result['status'], 'unavailable')
        self.assertNotIn('initial_price', result)
        self.assertNotIn('final_price', result)

    def test_krw_price_is_converted(self):
        result = self.fetch_with({
            'price_overview': {
                'currency': 'KRW',
                'initial': 2000000,
                'final': 1000000,
            }
        })

        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['initial_price'], Decimal('20000'))
        self.assertEqual(result['final_price'], Decimal('10000'))

    def test_foreign_currency_is_not_saved_as_krw(self):
        result = self.fetch_with({
            'price_overview': {
                'currency': 'USD',
                'initial': 1999,
                'final': 999,
            }
        })

        self.assertEqual(result['status'], 'unavailable')
        self.assertNotIn('final_price', result)

    def test_timeout_returns_failure(self):
        with patch.object(
            steam_price,
            'DETAIL_URL',
            'https://example.invalid/appdetails',
        ), patch.object(
            steam_price.requests,
            'get',
            side_effect=requests.Timeout,
        ):
            result = steam_price.fetch_app_details(123)

        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('final_price', result)


class PriceRefreshTests(TestCase):
    def setUp(self):
        self.original_time = timezone.now() - timedelta(days=1)
        self.game = Game.objects.create(
            title='Price test game',
            steam_id=123,
            initial_price=Decimal('20000'),
            final_price=Decimal('15000'),
            price_updated_at=self.original_time,
        )

    def run_refresh(self, result):
        output = io.StringIO()
        errors = io.StringIO()

        with patch.object(
            steam_price,
            'fetch_app_details',
            return_value=result,
        ):
            call_command(
                'refresh_prices',
                ids=str(self.game.game_id),
                sleep=0,
                stdout=output,
                stderr=errors,
                no_color=True,
            )

        self.game.refresh_from_db()
        return output.getvalue(), errors.getvalue()

    def test_failed_and_unavailable_preserve_database(self):
        for status in ('failed', 'unavailable'):
            with self.subTest(status=status):
                output, errors = self.run_refresh({
                    'status': status,
                    'error': 'test failure',
                    'reason': 'test unavailable',
                })

                self.assertEqual(
                    self.game.initial_price,
                    Decimal('20000'),
                )
                self.assertEqual(
                    self.game.final_price,
                    Decimal('15000'),
                )
                self.assertEqual(
                    self.game.price_updated_at,
                    self.original_time,
                )
                self.assertTrue(errors)
                self.assertIn('가격 변경 0개', output)

    def test_free_price_is_saved(self):
        output, errors = self.run_refresh({
            'status': 'ok',
            'initial_price': Decimal('0'),
            'final_price': Decimal('0'),
        })

        self.assertEqual(self.game.final_price, Decimal('0'))
        self.assertGreater(
            self.game.price_updated_at,
            self.original_time,
        )
        self.assertIn('가격 변경 1개', output)
        self.assertEqual(errors, '')

    def test_unchanged_price_updates_timestamp(self):
        output, errors = self.run_refresh({
            'status': 'ok',
            'initial_price': Decimal('20000'),
            'final_price': Decimal('15000'),
        })

        self.assertGreater(
            self.game.price_updated_at,
            self.original_time,
        )
        self.assertIn('변동 없음 1개', output)
        self.assertEqual(errors, '')

    def test_detail_returns_and_saves_new_price(self):
        request = APIRequestFactory().get(
            f'/api/v1/games/{self.game.game_id}/'
        )

        with patch.object(
            steam_price,
            'fetch_app_details',
            return_value={
                'status': 'ok',
                'initial_price': Decimal('20000'),
                'final_price': Decimal('10000'),
            },
        ):
            response = GameDetailView.as_view()(
                request,
                game_id=self.game.game_id,
            )

        self.game.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['price_refresh_status'],
            'updated',
        )
        self.assertEqual(
            Decimal(str(response.data['final_price'])),
            Decimal('10000'),
        )
        self.assertEqual(
            self.game.final_price,
            Decimal('10000'),
        )

    def test_detail_keeps_old_price_when_unavailable(self):
        request = APIRequestFactory().get(
            f'/api/v1/games/{self.game.game_id}/'
        )

        with patch.object(
            steam_price,
            'fetch_app_details',
            return_value={'status': 'unavailable'},
        ):
            response = GameDetailView.as_view()(
                request,
                game_id=self.game.game_id,
            )

        self.game.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data['price_refresh_status'],
            'unavailable',
        )
        self.assertEqual(
            Decimal(str(response.data['final_price'])),
            Decimal('15000'),
        )
        self.assertEqual(
            self.game.price_updated_at,
            self.original_time,
        )