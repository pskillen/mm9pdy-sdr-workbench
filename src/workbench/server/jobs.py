"""The `jobs` state part: one entry per lane (`analysis`, `action`), kept together so a lane never wipes another's."""

from threading import Lock


class JobsState:
    """Merges each lane's latest job into the one `jobs` part. Takes the lane's name and its job, or None."""

    def __init__(self, hub):
        self.hub = hub
        self._lock = Lock()
        self._value: dict = {}

    def set(self, lane: str, body: dict | None) -> None:
        with self._lock:
            self._value[lane] = body
            self.hub.publish_state("jobs", dict(self._value))


class LaneHub:
    """A hub for a lane that still writes `publish_state("jobs", {lane: body})` itself: those writes are merged."""

    def __init__(self, hub, jobs: JobsState):
        self._hub = hub
        self._jobs = jobs

    def publish_state(self, part: str, value: dict) -> None:
        if part != "jobs":
            self._hub.publish_state(part, value)
            return
        for lane, body in value.items():
            self._jobs.set(lane, body)

    def __getattr__(self, name):
        return getattr(self._hub, name)
