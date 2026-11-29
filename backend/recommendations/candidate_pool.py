"""Fuse independent retrieval routes; no game IDs or query-specific rules."""


def build_pool(original, expanded, limit=100):
    # A zero-match tail is not useful merely because the database has more rows.
    original = [r for r in original if r[2][0] or r[2][1]]
    expanded = [r for r in expanded if r[2][0] or r[2][1]]
    features = sorted([r for r in expanded if r[2][1]],
                      key=lambda r: (-r[2][1], -r[2][0], -r[2][2], r[0].game_id))
    routes = {'original': original, 'expanded': expanded, 'features': features}
    rows, stats = {}, {}
    for name, route in routes.items():
        for position, row in enumerate(route, 1):
            pk = row[0].game_id
            rows[pk] = row
            info = stats.setdefault(pk, {'score': 0.0, 'routes': {}, 'required_hits': 0, 'feature_hits': 0})
            info['routes'][name] = position
            info['score'] += (1.2 if name == 'features' else 1.0) / (20 + position)
            info['required_hits'] = max(info['required_hits'], row[2][0])
            info['feature_hits'] = max(info['feature_hits'], row[2][1])
    # Protect each route's strongest candidates before filling by fused rank.
    protected = {r[0].game_id for route in routes.values() for r in route[:5]}
    ordered = sorted(rows, key=lambda pk: (pk not in protected, -stats[pk]['score'], pk))
    selected = ordered[:limit]
    return [rows[pk] for pk in selected], {
        'candidate_ids': ordered, 'pool_ids': selected,
        'route_counts': {name: len(route) for name, route in routes.items()},
        'candidates': {str(pk): stats[pk] for pk in selected},
    }


def continue_verifying(pool, metadata, checked, admitted, last_added, limit):
    """Stop on exhausted evidence, not simply because ten results were found."""
    if checked >= len(pool):
        return False, 'pool_exhausted'
    if checked < 30:
        return True, 'boundary_probe'
    remaining = metadata['candidates'][str(pool[checked][0].game_id)]
    boundary = metadata['candidates'][str(pool[checked - 1][0].game_id)]
    # Compare at the verification boundary. Comparing to rank 1 implicitly
    # recreates a fixed cutoff because reciprocal-rank scores decrease by design.
    close = remaining['score'] >= boundary['score'] * .85
    required_count = metadata.get('required_count', 1)
    strong_feature = (remaining['feature_hits'] >= required_count
                      and remaining['required_hits'] >= required_count)
    protected_unchecked = any(
        any(rank <= 5 for rank in metadata['candidates'][str(row[0].game_id)]['routes'].values())
        for row in pool[checked:])
    if protected_unchecked or (close and (strong_feature or (admitted < limit and last_added > 0))):
        return True, 'promising_unchecked_candidates'
    return False, 'low_retrieval_support_tail'
