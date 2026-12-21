"""Keeps a Kindle on its charger in step with the clock on the wall: its board changes when the
minute does, and is drawn for the minute in which it is seen.

A Kindle cannot come at an exact second. So it is told to come a little early, and its answer waits
until the minute is about to begin. Whoever comes at any other time is answered at once.
"""

import collections.abc
import time

#: From the answer until the Kindle has loaded the board and the ink has changed.
LEAD_S = 2
#: The Kindle varies the wait by up to 5%, and comes 3 to 9 seconds later than that: it loads the
#: pictures first, and looks at its clock every 5 seconds.
VARIES = 0.05
LATE_S = 10
#: Less would mean that somebody waits with a phone in the hand (CONTRACT.md 2.2).
SOONEST_S = 11
#: Who comes so short before the next minute waits for it.
WAIT_S = 15
#: So long before the answer the sources are asked, a little longer than anybody waits for them.
READ_S = 3.5


def seen(now: float) -> int:
    """The minute in which an answer is seen that leaves now."""
    return int(now + LEAD_S) // 60 * 60


def left(now: float) -> float:
    """Seconds until the answer for the next minute has to leave."""
    return 60 - (now + LEAD_S) % 60


def next_poll_s(now: float) -> int:
    """When to ask again, to be here shortly before the next minute. If it is too late for that,
    soon after it has begun."""
    return max(SOONEST_S, int((left(now) - LATE_S) / (1 + VARIES)))


def wait(read: collections.abc.Callable[[], None]) -> None:
    """Wait for the next minute if it is close, and `read` the sources just before."""
    if left(time.time()) > WAIT_S:
        return
    leave = time.time() + left(time.time()) + 0.05  # never a moment too soon
    time.sleep(max(0, leave - READ_S - time.time()))
    read()
    time.sleep(max(0, leave - time.time()))
