"""A true ranking from head-to-head matches, for any number of participants.

Why not just count wins? A knockout or a handful of matches is an incomplete, uneven set of comparisons: wins
depend on who you happened to meet. So every match is treated as evidence about hidden strengths and the whole set
is fitted at once:

  * Bradley-Terry model: P(A beats B) = sigmoid(strength_A - strength_B + side), where `side` is a learned
    advantage (or penalty) for speaking first as Candidate A, so position bias cannot masquerade as strength.
  * Soft outcomes: a match is not just win/lose. Its weighted scores give A's share of the result
    sigmoid((a_total - b_total) / TAU), so a 9-8 squeak and a 9-2 rout say different things.
  * A ridge prior pulls every strength toward the average, so one lucky result never makes a champion and
    undefeated or winless participants stay finite. With little evidence everything stays near the middle.
  * Uncertainty is honest: the posterior covariance (Laplace approximation) gives every participant a rating
    band and a rank interval, and every adjacent pair a probability that the order is right.
  * Adaptive pairing: the next match is the unplayed pair whose result would teach the most (closest, most
    uncertain). Cached matches are free evidence, so a different set of participants only plays what is missing.

Pure numpy, no database, so it is cheap to refit after every match."""
import math
from dataclasses import dataclass

import numpy as np

TAU = 2.0            # score points: a margin of TAU points means ~73% for the leader
RIDGE = 0.3          # prior precision on strengths (shrink toward the average)
RIDGE_SIDE = 2.0     # prior precision on the side advantage (expected to be small)
ELO = 400 / math.log(10)   # strength 1.0 = 173.7 rating points; 1500 = average
CONFIDENCE = 0.85    # an adjacent pair is "settled" when the order is right with at least this probability
Z90 = 1.645


@dataclass(frozen=True)
class Game:
    a: int           # index of the participant who was Candidate A
    b: int
    y: float         # A's share of the result in [0, 1]


def outcome(a_total: float, b_total: float, tau: float = TAU) -> float:
    return 1.0 / (1.0 + math.exp(-(a_total - b_total) / tau))


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-z))


def fit(n: int, games: list[Game], ridge: float = RIDGE, ridge_side: float = RIDGE_SIDE, iters: int = 60):
    """Maximum a-posteriori strengths and side advantage by Newton's method (the problem is convex).
    Returns (strengths[n], side, covariance[(n+1)x(n+1)])."""
    prior = np.diag([ridge] * n + [ridge_side])
    p = np.zeros(n + 1)
    if games:
        x = np.zeros((len(games), n + 1))
        for k, g in enumerate(games):
            x[k, g.a], x[k, g.b], x[k, n] = 1.0, -1.0, 1.0
        y = np.array([g.y for g in games])
    for _ in range(iters):
        if not games:
            break
        s = _sigmoid(x @ p)
        grad = x.T @ (y - s) - prior @ p
        hess = x.T @ (x * (s * (1 - s))[:, None]) + prior
        step = np.linalg.solve(hess, grad)
        p += step
        if np.abs(step).max() < 1e-9:
            break
    hess = prior.copy()
    if games:
        s = _sigmoid(x @ p)
        hess = x.T @ (x * (s * (1 - s))[:, None]) + prior
    return p[:n], float(p[n]), np.linalg.inv(hess)


@dataclass
class Summary:
    order: list[int]                      # participant indices, best first
    rating: np.ndarray
    rating_lo: np.ndarray
    rating_hi: np.ndarray
    rank_lo: np.ndarray
    rank_hi: np.ndarray
    beats: np.ndarray                     # beats[i][j] = P(i is truly stronger than j)
    close_calls: list[tuple[int, int, float]]   # adjacent pairs whose order is still doubtful: (better, worse, p)
    side: float

    @property
    def resolved(self) -> bool:
        return not self.close_calls


def summarize(theta: np.ndarray, side: float, cov: np.ndarray, confidence: float = CONFIDENCE,
              samples: int = 4000, seed: int = 0) -> Summary:
    n = len(theta)
    sub = cov[:n, :n]
    rng = np.random.default_rng(seed)
    draws = rng.multivariate_normal(theta, (sub + sub.T) / 2, size=samples, method="cholesky") if n > 1 \
        else np.zeros((samples, 1)) + theta
    ranks = (-draws).argsort(axis=1).argsort(axis=1) + 1
    beats = (draws[:, :, None] > draws[:, None, :]).mean(axis=0)
    order = [int(i) for i in np.argsort(-theta, kind="stable")]
    se = np.sqrt(np.clip(np.diag(sub), 0, None))
    close = [(order[k], order[k + 1], float(beats[order[k], order[k + 1]])) for k in range(n - 1)
             if beats[order[k], order[k + 1]] < confidence]
    return Summary(order, 1500 + ELO * theta, 1500 + ELO * (theta - Z90 * se), 1500 + ELO * (theta + Z90 * se),
                   np.percentile(ranks, 5, axis=0), np.percentile(ranks, 95, axis=0), beats, close, side)


def default_budget(k: int) -> int:
    """How many NEW matches a comparison of k participants may play: about k*log2(k), never more than all pairs."""
    pairs = k * (k - 1) // 2
    return min(pairs, 1 if k == 2 else math.ceil(k * math.log2(k)))


def next_pairs(n: int, played: set[frozenset], theta: np.ndarray, cov: np.ndarray, how_many: int = 2,
               prior_order: list[int] | None = None) -> list[tuple[int, int]]:
    """The unplayed pairs worth playing next, best first. A pair is worth more the closer its contenders are and
    the less is known about their difference. Participants never met are far apart in information, so this also
    connects the comparison graph on its own. `prior_order` (a first guess of strength, best first) only breaks
    ties, so the very first matches are between similar-looking candidates."""
    sub = cov[:n, :n]
    pos = {p: r for r, p in enumerate(prior_order)} if prior_order else {}
    scored = []
    for i in range(n):
        for j in range(i + 1, n):
            if frozenset((i, j)) in played:
                continue
            p = 1 / (1 + math.exp(-(theta[i] - theta[j])))
            var = sub[i, i] + sub[j, j] - 2 * sub[i, j]
            near = 1e-6 / (1 + abs(pos.get(i, 0) - pos.get(j, 0)))
            scored.append((4 * p * (1 - p) * var + near, i, j))
    scored.sort(reverse=True)
    chosen: list[tuple[int, int]] = []
    busy: set[int] = set()
    for _, i, j in scored:                         # prefer matches that can be played side by side
        if len(chosen) < how_many and i not in busy and j not in busy:
            chosen.append((i, j))
            busy |= {i, j}
    for _, i, j in scored:                         # then fill up even if someone plays twice in this batch
        if len(chosen) < how_many and (i, j) not in chosen:
            chosen.append((i, j))
    return chosen


def who_is_a(i: int, j: int, a_count: dict[int, int], prior_pos: dict[int, int]) -> tuple[int, int]:
    """Choose the side so nobody always speaks first: the one who has been A less often takes A."""
    ci, cj = a_count.get(i, 0), a_count.get(j, 0)
    if ci != cj:
        return (i, j) if ci < cj else (j, i)
    return (i, j) if prior_pos.get(i, 0) <= prior_pos.get(j, 0) else (j, i)
