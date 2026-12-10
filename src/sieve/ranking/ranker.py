"""Deterministic ranker: (values, rules) -> score, tier, trace. No model, no I/O, so it is cheap to re-run
and every number can be explained rule by rule."""

OP_TEXT = {">=": "is at least", "<=": "is at most", "==": "equals", "contains_any": "includes any of",
           "contains_all": "includes all of"}
KIND_TEXT = {"must_have": "Must have", "weight": "Adds points", "tiebreaker": "Breaks ties"}
TIER_TEXT = {"strong": "Strong fit", "possible": "Possible fit", "unlikely": "Unlikely fit"}


def _num(x):
    try:
        return None if isinstance(x, bool) else float(x)
    except (TypeError, ValueError):
        return None


def matches(op: str, have, want) -> bool | None:
    """True / False, or None when there is no usable value (missing, or not comparable)."""
    if have is None or have == [] or have == "":
        return None
    if op in (">=", "<=", "=="):
        h, w = _num(have), _num(want)
        if h is not None and w is not None:
            return {">=": h >= w, "<=": h <= w, "==": h == w}[op]
        if op == "==":
            return str(have).casefold() == str(want).casefold()
        return None
    items = [str(i).casefold() for i in (have if isinstance(have, list) else [have])]
    wants = [str(w).casefold() for w in (want if isinstance(want, list) else [want])]
    hit = [any(w in i for i in items) for w in wants]
    return any(hit) if op == "contains_any" else all(hit)


def _show(v) -> str:
    one = lambda x: f"{x:g}" if isinstance(x, float) else str(x)
    return ", ".join(map(one, v)) if isinstance(v, list) else one(v)


def rank_one(values: dict, rules: list[dict], names: dict, strong: float, possible: float) -> dict:
    """values: {param_key: {"value", "quote", "uncertain"}}; rules: [{kind, condition, effect}]."""
    trace, score, top, gate_ok, tiebreak = [], 0.0, 0.0, True, []
    for r in rules:
        c = r["condition"]
        v = values.get(c["param"]) or {}
        res = matches(c["op"], v.get("value"), c["value"])
        fired = res is True
        pts = float(r["effect"].get("score") or 1) if r["kind"] == "weight" else 0.0
        if r["kind"] == "weight":
            top += pts
            score += pts if fired else 0.0
        elif r["kind"] == "must_have":
            gate_ok = gate_ok and fired
        else:
            tiebreak.append(fired)
        outcome = {"must_have": "requirement met" if fired else "requirement NOT met",
                   "weight": f"+{pts:g}" if fired else "+0",
                   "tiebreaker": "counts in its favour" if fired else "no effect"}[r["kind"]]
        trace.append({
            "kind": r["kind"], "label": KIND_TEXT[r["kind"]],
            "rule": f"{names.get(c['param'], c['param'])} {OP_TEXT[c['op']]} {_show(c['value'])}",
            "fired": fired, "outcome": outcome, "missing": res is None, "value": v.get("value"),
            "quote": v.get("quote"), "uncertain": bool(v.get("uncertain")),
        })
    ratio = score / top if top else 1.0
    tier = "unlikely" if not gate_ok else "strong" if ratio >= strong else "possible" if ratio >= possible else "unlikely"
    return {"score": score, "max": top, "tier": tier, "gate_ok": gate_ok, "tiebreak": tiebreak, "trace": trace}


def sort_key(rank: dict, name: str):
    """Gate passers first, then points, then tiebreakers in rule order, then name (stable, explainable)."""
    return (not rank["gate_ok"], -rank["score"], tuple(not t for t in rank["tiebreak"]), (name or "").casefold())
