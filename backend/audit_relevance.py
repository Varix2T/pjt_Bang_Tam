"""Replay fixed, previously verified evidence; never writes game data or logs.

--run authorizes actual provider calls (and their cost). Reports keep the input
evidence, not just scores, so a human can assess whether the numbers are justified.
"""
import argparse
import copy
import json
import os
import time
from pathlib import Path

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.test import override_settings
from games.models import Game
from recommendations.general_search import search_json
from recommendations.relevance_ranking import rank_results
from recommendations.search_runtime import search_scope, ranking_stage
from recommendations.services import search_recommendations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='evaluation_reports/20261125T231108_544887Z_service_run.json')
    parser.add_argument('--stage', required=True)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--service', action='store_true', help='Compare real service limits as well as scores')
    args = parser.parse_args()
    if not args.run:
        parser.error('Real GMS evaluation requires --run; credits may be used.')
    report = []
    records = json.loads(Path(args.source).read_text(encoding='utf-8'))['records']
    if args.service:
        service_audit(records, args.stage)
        return
    for record in records:
        if record['case']['number'] not in (1, 7, 17, 21, 23):
            continue
        raw = record['raw_result']
        intent = {'query': record['case']['query'], 'conditions': raw['conditions']}
        rows = raw['results']
        contexts = {g.pk: {f: (getattr(g, f) or '')[:1500] for f in ('description', 'description_ko')}
                    for g in Game.objects.filter(pk__in=[r['game_id'] for r in rows])}
        entry = {'case': record['case'], 'intent': intent, 'input': rows, 'contexts': contexts, 'runs': []}
        # Same game/evidence in a complete set, a smaller set, and reversed order.
        for name, selected in [('full', rows), ('subset', rows[-1:]), ('reversed', list(reversed(rows)))]:
            with search_scope() as budget, ranking_stage():
                started = time.perf_counter()
                ranked = rank_results(intent, copy.deepcopy(selected), search_json, contexts=contexts)
                run = {'variant': name, 'seconds': round(time.perf_counter() - started, 3),
                       'metrics': budget.snapshot(), 'results': ranked}
            entry['runs'].append(run)
            print(json.dumps({'case': record['case']['number'], 'variant': name,
                              'scores': {r['game_id']: r['match_score'] for r in ranked},
                              'calls': run['metrics']['calls']}, ensure_ascii=False), flush=True)
        initial = {r['game_id']: r['match_score'] for r in entry['runs'][0]['results']}
        entry['score_changes'] = [{'variant': run['variant'], 'game_id': r['game_id'],
                                  'before': initial[r['game_id']], 'after': r['match_score']}
                                 for run in entry['runs'][1:] for r in run['results']
                                 if r['match_score'] != initial[r['game_id']]]
        report.append(entry)
        path = Path('evaluation_reports') / ('relevance_audit_' + args.stage + '.json')
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Report:', path)


def service_audit(records, stage):
    report = []
    for record in records:
        if record['case']['number'] not in (1, 7):
            continue
        entry = {'case': record['case'], 'runs': []}
        for limit, candidates in [(10, 60), (1, 30), (10, 30), (10, 60)]:
            started = time.perf_counter()
            with override_settings(SEARCH_MAX_CANDIDATES=candidates, SEARCH_WRITE_FEATURES=False):
                result = search_recommendations(record['case']['query'], limit=limit)
            run = {'limit': limit, 'max_candidates': candidates,
                   'seconds': round(time.perf_counter() - started, 3),
                   'scores': {r['game_id']: r['match_score'] for r in result['results']},
                   'checked_count': result['checked_count'], 'metrics': result['search_metrics']}
            entry['runs'].append(run)
            print(json.dumps({'case': record['case']['number'], **run}, ensure_ascii=False), flush=True)
        seen = {}
        changes = []
        for run in entry['runs']:
            for pk, score in run['scores'].items():
                if pk in seen and seen[pk] != score:
                    changes.append({'game_id': pk, 'before': seen[pk], 'after': score})
                seen[pk] = score
        entry['score_changes'] = changes
        report.append(entry)
    path = Path('evaluation_reports') / ('service_score_audit_' + stage + '.json')
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Report:', path)


if __name__ == '__main__':
    main()
