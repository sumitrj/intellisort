import math

import numpy as np
import pytest

from sieve.tournament import standings as st
from sieve.tournament.standings import Game


def simulate(true, pairs, side=0.0, seed=0, noise=0.8):
    """Soft results generated the way the model assumes: the logit of A's share is the true strength gap plus
    the side advantage plus noise (judges are not perfectly consistent)."""
    rng = np.random.default_rng(seed)
    return [Game(i, j, 1 / (1 + math.exp(-(true[i] - true[j] + side + rng.normal(0, noise))))) for i, j in pairs]


def rank_correlation(est, true):
    r1, r2 = np.argsort(np.argsort(-np.asarray(est))), np.argsort(np.argsort(-np.asarray(true)))
    return float(np.corrcoef(r1, r2)[0, 1])


def test_outcome_is_symmetric_and_graded():
    assert st.outcome(5, 5) == 0.5
    assert st.outcome(9, 8) < st.outcome(9, 2) < 1 and abs(st.outcome(8, 9) - (1 - st.outcome(9, 8))) < 1e-12


def test_recovers_the_true_order_from_sparse_comparisons():
    true = np.array([3.0, 1.8, 0.6, -0.6, -1.8, -3.0])
    rng = np.random.default_rng(1)
    pairs = [(i, j) for i in range(6) for j in range(i + 1, 6)]
    rng.shuffle(pairs)
    games = simulate(true, pairs[:10] * 2)             # 10 of 15 pairs, twice: sparse, not a full round robin
    theta, _, _cov = st.fit(6, games)
    assert rank_correlation(theta, true) >= 0.94 and int(np.argmax(theta)) == 0 and int(np.argmin(theta)) == 5
    assert abs(theta.mean()) < 0.3                      # centred


def test_one_result_cannot_make_a_champion_and_undefeated_stays_finite():
    theta, _, _ = st.fit(3, [Game(0, 1, 0.99), Game(0, 2, 0.99)])
    assert np.isfinite(theta).all() and theta[0] > 0 and theta[0] < 3
    theta2, _, _ = st.fit(2, [Game(0, 1, 0.8)])
    assert 0 < theta2[0] - theta2[1] < st.outcome(8, 2) * 4   # leans toward A, but far from certain


def test_no_games_means_everyone_is_equal_and_nothing_is_settled():
    theta, side, cov = st.fit(4, [])
    assert np.allclose(theta, 0) and side == 0
    s = st.summarize(theta, side, cov)
    assert not s.resolved and len(s.close_calls) == 3


def test_side_advantage_is_learned_so_it_is_not_mistaken_for_strength():
    rng = np.random.default_rng(3)
    n = 4
    games = []
    for _ in range(80):                                 # equal players; whoever speaks first (A) wins 80%
        i, j = rng.choice(n, 2, replace=False)
        games.append(Game(int(i), int(j), 0.8))
    theta, side, _ = st.fit(n, games)
    assert side > 0.8 and np.abs(theta).max() < 0.35


def test_more_evidence_narrows_the_uncertainty():
    true = np.array([1.5, 0.0, -1.5])
    few = st.summarize(*_fit(true, 1), confidence=0.85)
    many = st.summarize(*_fit(true, 14), confidence=0.85)
    assert (many.rating_hi - many.rating_lo).mean() < (few.rating_hi - few.rating_lo).mean()
    assert many.rank_hi[0] - many.rank_lo[0] <= few.rank_hi[0] - few.rank_lo[0]
    assert many.resolved and not few.resolved


def _fit(true, reps):
    pairs = [(0, 1), (1, 2), (0, 2)] * reps
    theta, side, cov = st.fit(3, simulate(true, pairs, seed=7))
    return theta, side, cov


def test_rank_intervals_and_beats_are_consistent():
    theta, side, cov = _fit(np.array([2.0, 0.0, -2.0]), 8)
    s = st.summarize(theta, side, cov)
    assert s.order == [0, 1, 2] and all(s.rank_lo <= s.rank_hi) and s.rank_lo.min() >= 1 and s.rank_hi.max() <= 3
    assert s.beats[0][2] > 0.9 and abs(s.beats[0][1] + s.beats[1][0] - 1) < 1e-9


def test_next_pairs_connect_strangers_before_replaying_known_ground():
    theta, _, cov = st.fit(4, [Game(0, 1, 0.9), Game(2, 3, 0.9)])    # two islands that never met
    played = {frozenset((0, 1)), frozenset((2, 3))}
    (i, j), = st.next_pairs(4, played, theta, cov, how_many=1)
    assert {i, j} & {0, 1} and {i, j} & {2, 3}                       # a bridge between the islands


def test_next_pairs_prefer_close_and_uncertain_and_play_side_by_side():
    theta, _, cov = st.fit(4, [])
    pairs = st.next_pairs(4, set(), theta, cov, how_many=2, prior_order=[0, 1, 2, 3])
    assert len({x for p in pairs for x in p}) == 4                   # two disjoint matches for two slots
    assert st.next_pairs(2, {frozenset((0, 1))}, *st.fit(2, [Game(0, 1, 0.7)])[::2], how_many=3) == []   # nothing unplayed


def test_budget_grows_slowly_with_the_number_of_participants():
    assert st.default_budget(2) == 1 and st.default_budget(3) == 3          # capped by the number of pairs
    assert st.default_budget(8) == 24 and st.default_budget(16) == 64 and 8 * 7 // 2 == 28
    assert st.default_budget(16) < 16 * 15 // 2                             # far fewer than a round robin (120)


def test_sides_alternate():
    assert st.who_is_a(0, 1, {0: 2, 1: 0}, {}) == (1, 0)
    assert st.who_is_a(0, 1, {}, {0: 0, 1: 1}) == (0, 1)


@pytest.mark.parametrize("k", [2, 3, 5, 9, 16])
def test_adaptive_loop_ranks_any_number_of_participants_with_few_matches(k):
    rng = np.random.default_rng(k)
    true = np.sort(rng.normal(0, 1.8, k))[::-1]
    games, played, a_count = [], set(), {}
    budget = st.default_budget(k)
    for _ in range(budget):
        theta, side, cov = st.fit(k, games)
        if st.summarize(theta, side, cov).resolved:
            break
        pairs = st.next_pairs(k, played, theta, cov, how_many=1)
        if not pairs:
            break
        i, j = st.who_is_a(*pairs[0], a_count, {})
        a_count[i] = a_count.get(i, 0) + 1
        played.add(frozenset((i, j)))
        games += simulate(true, [(i, j)], seed=len(games))
    theta, side, cov = st.fit(k, games)
    got = list(np.argsort(-theta))
    assert len(games) <= budget
    if k > 2:                                                          # near the truth with far fewer matches than all pairs
        assert rank_correlation(theta, true) >= (0.8 if k >= 5 else 0.5) and got[0] in (0, 1)
