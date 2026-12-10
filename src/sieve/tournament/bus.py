"""In-process live event bus. Anything a viewer watches (text as it is written, scores, match changes) is
published here and read by the stream endpoint; anything that must last is saved to the database as well."""
import threading


class Bus:
    def __init__(self):
        self._events: dict[str, list[dict]] = {}
        self._cond = threading.Condition()

    def publish(self, tid: str, event: dict) -> int:
        with self._cond:
            log = self._events.setdefault(tid, [])
            log.append({**event, "seq": len(log) + 1})
            self._cond.notify_all()
            return len(log)

    def seq(self, tid: str) -> int:
        with self._cond:
            return len(self._events.get(tid, []))

    def since(self, tid: str, after: int) -> list[dict]:
        with self._cond:
            return self._events.get(tid, [])[after:]

    def wait(self, tid: str, after: int, timeout: float = 15.0) -> list[dict]:
        """Blocks until something newer than `after` exists (or the timeout), then returns it."""
        with self._cond:
            if len(self._events.get(tid, [])) <= after:
                self._cond.wait(timeout)
            return self._events.get(tid, [])[after:]

    def live_turns(self, tid: str) -> dict[str, dict]:
        """Turns still being written: id -> {meta, text so far}. Lets a viewer who arrives late catch up."""
        live: dict[str, dict] = {}
        for e in self.since(tid, 0):
            if e["type"] == "turn_start":
                live[e["turn"]["id"]] = {**e["turn"], "text": ""}
            elif e["type"] == "delta" and e["turn_id"] in live:
                live[e["turn_id"]]["text"] += e["text"]
            elif e["type"] == "turn_end":
                live.pop(e["turn"]["id"], None)
        return live

    def forget(self, tid: str) -> None:
        with self._cond:
            self._events.pop(tid, None)
            self._cond.notify_all()


bus = Bus()
