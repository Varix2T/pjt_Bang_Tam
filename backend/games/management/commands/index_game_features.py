"""Resumable feature indexing; database writes stay on the main thread."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from games.models import Game
from games.services.search_features import fingerprint
from games.services.feature_index import extract_features

class Command(BaseCommand):
    help = '기존 분류 연결 --seed / GMS 분석 --run. 완료된 최신 자료는 건너뜁니다.'
    def add_arguments(self, parser):
        parser.add_argument('--seed', action='store_true')
        parser.add_argument('--run', action='store_true')
        parser.add_argument('--limit', type=int, default=10)
        parser.add_argument('--workers', type=int, default=3)

    def handle(self, *args, **options):
        if options['limit'] < 1 or not 1 <= options['workers'] <= 6:
            raise CommandError('limit 양수, workers 1~6 필요')
        pending = []
        for game in Game.objects.prefetch_related('genres', 'moods').order_by('game_id'):
            if options['seed'] and not game.source_tags:
                game.source_tags = [{'name': g.genre_name, 'origin': 'existing_genre'} for g in game.genres.all()] + [{'name': m.mood_name, 'origin': 'existing_mood'} for m in game.moods.all()]
                game.save(update_fields=['source_tags'])
            profile = game.search_features or {}
            if profile.get('source_hash') == fingerprint(game) and profile.get('index_complete'):
                continue
            game._search_moods = [m.mood_name for m in game.moods.all()]
            pending.append(game)
        self.stdout.write(f'Pending {len(pending)} / selected {min(len(pending), options["limit"])}', ending='\n')
        if not options['run']:
            return
        selected = pending[:options['limit']]
        report = {'total_pending': len(pending), 'success': [], 'failed': []}
        output = Path(settings.BASE_DIR) / 'evaluation_reports' / 'feature_index_progress.json'
        output.parent.mkdir(exist_ok=True)
        def work(game):
            try:
                return game, extract_features(game), None
            except Exception as exc:
                return game, None, f'{type(exc).__name__}: {str(exc)[:200]}'
        with ThreadPoolExecutor(max_workers=options['workers']) as pool:
            for index, (game, features, error) in enumerate(pool.map(work, selected), 1):
                if error is None:
                    changed = Game.objects.filter(pk=game.pk, description=game.description, description_ko=game.description_ko, source_tags=game.source_tags).update(search_features={'version': 1, 'index_complete': True, 'source_hash': fingerprint(game), 'features': features})
                    if not changed:
                        error = 'Source changed during analysis'
                if error:
                    report['failed'].append({'id': game.pk, 'error': error})
                    self.stdout.write(f'FAILED {game.pk}: {error}')
                else:
                    report['success'].append(game.pk)
                output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                if index % 10 == 0 or index == len(selected):
                    self.stdout.write(f'Progress {index}/{len(selected)} success={len(report["success"])} failed={len(report["failed"])}')
                    self.stdout.flush()
        if report['failed']:
            raise CommandError(f'{len(report["failed"])} failed; successful profiles preserved. See {output}')
