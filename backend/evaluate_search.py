"""DB 기반 검색 평가 도구.

기본 실행: 평가 기준과 DB 상태만 확인. 외부 API 호출 없음.
--run: 실제 검색 실행. GMS 크레딧을 사용할 수 있음.

--engine semantic:
    extract_general_intent -> search_general_intent
--engine service:
    현재 추천 API가 사용하는 search_recommendations

추천 API 자체를 호출하지 않으므로 추천 로그를 생성하지 않는다.
"""

import argparse
import hashlib
import json
import os
import tempfile
import time
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.conf import settings
from games.models import Game
from search_eval_cases import CASES, CASESET_VERSION, GAME_TITLES


BASE_DIR = Path(__file__).resolve().parent


def normalize_title(value):
    return unicodedata.normalize("NFKC", value).replace("’", "'").strip()


def dump_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    # Preserve the last complete report if Windows temporarily locks the destination.
    descriptor, name = tempfile.mkstemp(prefix='.evaluation-', suffix='.tmp', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(payload)
        for attempt in range(4):
            try:
                os.replace(temporary, path)
                return
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(0.2 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def parse_cases(value):
    numbers = set()

    try:
        for token in value.split(","):
            token = token.strip()
            if "-" in token:
                first, last = map(int, token.split("-", 1))
                if first > last:
                    raise ValueError
                numbers.update(range(first, last + 1))
            else:
                numbers.add(int(token))
    except ValueError:
        raise argparse.ArgumentTypeError("예: 1,4,6 또는 1-20")

    valid = {item["number"] for item in CASES}
    if not numbers or not numbers <= valid:
        raise argparse.ArgumentTypeError("등록된 검색어 번호를 지정해 주세요.")

    return numbers


def snapshot(game):
    return {
        "game_id": game.game_id,
        "title": game.title,
        "title_ko": game.title_ko,
        "description": game.description,
        "description_ko": game.description_ko,
        "final_price": game.final_price,
        "price_updated_at": game.price_updated_at,
        "is_singleplayer": game.is_singleplayer,
        "is_multiplayer": game.is_multiplayer,
        "is_coop": game.is_coop,
        "is_korean": game.is_korean,
    }


def constraint_issues(game, constraints):
    issues = []

    if constraints.get("is_singleplayer") is True:
        if game.is_singleplayer is not True:
            issues.append("싱글플레이 지원을 확인할 수 없음")

    if "price_max" in constraints:
        maximum = Decimal(str(constraints["price_max"]))
        if game.final_price is None:
            issues.append("가격 정보 없음")
        elif game.final_price > maximum:
            issues.append(f"가격 상한 초과: {game.final_price}")

    if 'mood_name' in constraints:
        tagged = game.moods.filter(mood_name=constraints['mood_name']).exists()
        # Curated gold evidence is independent of the model's current verdict.
        # Do not accept any descriptive sentence or the model's own confidence.
        evidence = constraints.get('reviewed_description_evidence', {}).get(str(game.pk), {})
        field, quote = evidence.get('field'), evidence.get('quote')
        reviewed = (field in ('description', 'description_ko') and isinstance(quote, str)
                    and bool(quote) and quote in (getattr(game, field, '') or ''))
        if not tagged and not reviewed:
            issues.append('요청한 품질의 외부 태그 또는 사람이 확인한 설명 근거를 확인할 수 없음')

    return issues


def preflight(case):
    """평가 ID가 현재 DB에서 같은 게임을 가리키는지 검사한다."""
    ids = set(case["expected"]) | set(case["forbidden"])
    games = Game.objects.in_bulk(ids)
    problems = []
    records = []

    for game_id in sorted(ids):
        game = games.get(game_id)
        if game is None:
            problems.append(f"ID {game_id}: DB에 없음")
            continue

        expected_title = GAME_TITLES[game_id]
        if normalize_title(game.title) != normalize_title(expected_title):
            problems.append(
                f"ID {game_id}: 제목 불일치 "
                f"({expected_title} / {game.title})"
            )

        records.append(snapshot(game))

        if game_id in case["expected"]:
            for issue in constraint_issues(game, case["constraints"]):
                problems.append(f"기대 게임 ID {game_id}: {issue}")

    return problems, records


def run_engine(case, args, record):
    if args.engine == "semantic":
        from recommendations.general_search import (
            extract_general_intent, search_general_intent,
        )

        from recommendations.search_runtime import search_scope
        with search_scope() as budget:
            intent = extract_general_intent(case["query"])
            record["intent"] = intent
            result = search_general_intent(intent, limit=args.limit, max_candidates=args.max_candidates)
            result['search_metrics'] = budget.snapshot()
            result['conditions'] = intent['conditions']
            return result

    from django.test import override_settings
    from recommendations.services import search_recommendations
    with override_settings(SEARCH_MAX_CANDIDATES=args.max_candidates):
        return search_recommendations(case['query'], limit=args.limit)


def assess(case, raw, limit):
    rows = raw["results"][:limit]
    ids = [int(row["game_id"]) for row in rows]
    games = Game.objects.in_bulk(ids)

    expected = set(case["expected"])
    found = set(ids)
    hits = sorted(expected & found)
    missing = sorted(expected - found)
    forbidden_hits = sorted(set(case["forbidden"]) & found)

    constraints = []
    returned_games = []

    for game_id in ids:
        game = games.get(game_id)
        if game is None:
            constraints.append({
                "game_id": game_id,
                "issues": ["검색 결과 ID가 DB에 없음"],
            })
            continue

        returned_games.append(snapshot(game))
        issues = constraint_issues(game, case["constraints"])
        if issues:
            constraints.append({
                "game_id": game_id,
                "issues": issues,
            })

    duplicates = len(ids) != len(set(ids))

    if case["expected_mode"] == "constraints":
        # Broad requests (e.g. any single-player game) do not require specific example IDs.
        expected_ok = bool(ids) and bool(case['constraints']) and not constraints
    elif case["expected_mode"] == "any":
        expected_ok = bool(hits)
    else:
        expected_ok = not missing

    if forbidden_hits or constraints or duplicates:
        status = "FAIL"
    elif expected_ok:
        status = "CHECKS_PASS"
    elif raw.get("partial") is True:
        status = "INCOMPLETE"
    else:
        status = "FAIL"

    # 목록 외 게임은 오답으로 단정하지 않고 사람이 검토한다.
    unjudged = sorted(
        found - expected - set(case["forbidden"])
    )

    candidate_evaluation = None
    retrieval = raw.get('retrieval', {})
    if 'candidate_ids' in retrieval:
        candidate_ids = retrieval['candidate_ids']
        references = set() if case['expected_mode'] == 'constraints' else expected
        checked_ids = {d['game_id'] for d in raw.get('diagnostics', [])}
        admitted_ids = {d['game_id'] for d in raw.get('diagnostics', []) if d['admitted']}
        candidate_evaluation = {
            'expected_ranks': {str(pk): candidate_ids.index(pk) + 1 if pk in candidate_ids else None for pk in sorted(references)},
            'missing_at': {str(k): sorted(references - set(candidate_ids[:k])) for k in (20, 30, 60, 100)},
            'not_checked': sorted(references - checked_ids),
            'rejected_by_verification': sorted((references & checked_ids) - admitted_ids),
            'outside_result_limit': sorted((references & admitted_ids) - found),
        }

    return {
        "status": status,
        "returned_ids": ids,
        "expected_hits": hits,
        "expected_missing": missing if case['expected_mode'] != 'constraints' else [],
        "forbidden_hits": forbidden_hits,
        "constraint_violations": constraints,
        "duplicate_results": duplicates,
        "candidate_evaluation": candidate_evaluation,
        "unjudged_ids": unjudged,
        "expected_ranks": {
            str(game_id): ids.index(game_id) + 1
            for game_id in hits
        },
        "returned_games": returned_games,
        "manual_review": {
            "state": "pending",
            "note": (
                "CHECKS_PASS는 대표 ID와 명시 필터 검사 통과만 의미한다. "
                "전체 결과의 관련성과 추천 이유의 근거는 별도 검토한다."
            ),
        },
    }


def error_status(exc):
    from recommendations.semantic_search import SearchConstraintError

    if isinstance(exc, SearchConstraintError):
        return "UNSUPPORTED"
    return "ERROR"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases",
        type=parse_cases,
        default=[case['number'] for case in CASES],
        help="예: 1,4,6 또는 1-20",
    )
    parser.add_argument(
        "--engine",
        choices=["semantic", "service"],
        default="service",
    )
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--max-candidates", type=int, default=getattr(settings, 'SEARCH_MAX_CANDIDATES', 60))
    parser.add_argument("--pause", type=float, default=1.0)
    args = parser.parse_args()

    if args.limit < 1 or args.max_candidates < 1 or args.pause < 0:
        parser.error("limit·max-candidates는 1 이상, pause는 0 이상입니다.")

    selected = [
        case for case in CASES
        if case["number"] in args.cases
    ]

    if args.run and args.limit < max(
        len(case["expected"])
        for case in selected
        if case["expected_mode"] == "all"
    ) if any(c["expected_mode"] == "all" for c in selected) else False:
        parser.error("limit이 기대 게임 수보다 작습니다.")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    output = BASE_DIR / "evaluation_reports" / (
        f"{timestamp}_{args.engine}_{'run' if args.run else 'check'}.json"
    )

    dataset_json = json.dumps(
        CASES, ensure_ascii=False, sort_keys=True
    ).encode("utf-8")

    report = {
        "search_code_sha256": hashlib.sha256(
            (BASE_DIR / 'recommendations' / 'general_search.py').read_bytes()
            + (BASE_DIR / 'recommendations' / 'db_constraints.py').read_bytes()
            + (BASE_DIR / 'recommendations' / 'evidence_review.py').read_bytes()
            + (BASE_DIR / 'recommendations' / 'relevance_ranking.py').read_bytes()
            + (BASE_DIR / 'recommendations' / 'candidate_pool.py').read_bytes()
            + (BASE_DIR / 'recommendations' / 'verification_cache.py').read_bytes()
            + (BASE_DIR / 'recommendations' / 'search_runtime.py').read_bytes()
        ).hexdigest(),
        "caseset_version": CASESET_VERSION,
        "caseset_sha256": hashlib.sha256(dataset_json).hexdigest(),
        "created_at_utc": timestamp,
        "engine": args.engine,
        "actual_search": args.run,
        "limit": args.limit,
        "max_candidates": args.max_candidates,
        "model": getattr(settings, "GMS_MODEL", None),
        "audit_model": getattr(settings, "SEARCH_AUDIT_MODEL", None),
        "intent_model": getattr(settings, "SEARCH_INTENT_MODEL", None),
        "llm_enabled": getattr(settings, "RECOMMEND_USE_LLM", False),
        "database_game_count": Game.objects.count(),
        "records": [],
    }

    print("모드:", "실제 검색 — GMS 크레딧 사용 가능" if args.run else "DB 확인만")
    print("검색 경로:", args.engine)
    print("결과 파일:", output)

    for index, case in enumerate(selected):
        print(f"\n[{case['number']:02d}] {case['query']}", flush=True)

        record = {
            "case": case,
            "status": "PENDING",
        }
        report["records"].append(record)

        problems, baseline = preflight(case)
        record["baseline_games"] = baseline

        if problems:
            record["status"] = "DATA_INVALID"
            record["problems"] = problems
        elif not args.run:
            record["status"] = "READY"
        else:
            started = time.perf_counter()

            try:
                raw = run_engine(case, args, record)
                record["raw_result"] = raw
                record.update(assess(case, raw, args.limit))
            except Exception as exc:
                record["status"] = error_status(exc)
                record["error_type"] = type(exc).__name__
                record["error"] = str(exc)
                record["continue_after_error"] = isinstance(exc, ValueError)
            finally:
                record["elapsed_seconds"] = round(
                    time.perf_counter() - started, 3
                )

        print("상태:", record["status"])
        if "returned_ids" in record:
            print("결과 ID:", record["returned_ids"])
            print("기대 게임 누락:", record["expected_missing"])
            print("제외 게임 노출:", record["forbidden_hits"])
            print("수동 검토 ID:", record["unjudged_ids"])
        if record.get("problems"):
            print("DB 기준 문제:", record["problems"])
        if record.get("error"):
            print("오류:", record["error"])

        report["counts"] = dict(Counter(
            item["status"] for item in report["records"]
        ))
        dump_json(output, report)

        # 인증·통신·파싱 등의 오류 뒤에 연속 유료 호출하지 않는다.
        # 미지원 조건은 검색 기능의 평가 결과이므로 다음 사례로 진행한다.
        if record["status"] == "ERROR" and not record.get("continue_after_error"):
            report["stopped_after_error"] = True
            report["not_run_cases"] = [
                item["number"] for item in selected[index + 1:]
            ]
            dump_json(output, report)
            print("오류로 추가 검색을 중단했습니다.")
            break

        if args.run and index < len(selected) - 1:
            time.sleep(args.pause)

    print("\n집계:", report.get("counts", {}))
    print("저장 완료:", output)
    print("CHECKS_PASS는 전체 추천 정확도나 근거 검증 완료를 뜻하지 않습니다.")

    bad = {"FAIL", "ERROR", "UNSUPPORTED", "INCOMPLETE", "DATA_INVALID"}
    return 1 if any(
        row["status"] in bad for row in report["records"]
    ) else 0


if __name__ == "__main__":
    raise SystemExit(main())
