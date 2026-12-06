import threading
import time

from app.research import parallel


def test_results_keep_input_order_and_failures_are_isolated():
    def work(n):
        time.sleep(0.02 * (5 - n))  # later items finish first
        if n == 2:
            raise ValueError("boom")
        return n * 10

    results = parallel.map_parallel("test", [0, 1, 2, 3, 4], work)
    assert [ok for ok, _ in results] == [True, True, False, True, True]
    assert [v for ok, v in results if ok] == [0, 10, 30, 40]
    assert isinstance(results[2][1], ValueError)


def test_at_most_the_requested_number_run_at_once():
    running, peak, lock = 0, 0, threading.Lock()

    def work(_):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1

    parallel.map_parallel("test", list(range(9)), work, workers=3)
    assert 1 < peak <= 3


def test_progress_counts_finished_items_and_clears():
    seen = []
    parallel.map_parallel("Reading", [1, 2, 3], lambda n: seen.append(parallel.snapshot()["stage"]))
    snap = parallel.snapshot()
    assert snap == {"stage": "Reading", "done": 3, "total": 3}
    assert set(seen) == {"Reading"}
    parallel.clear()
    assert parallel.snapshot() == {"stage": "", "done": 0, "total": 0}


def test_empty_input_is_fine():
    assert parallel.map_parallel("none", [], lambda x: x) == []
