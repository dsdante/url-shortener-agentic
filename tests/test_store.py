"""Tests for shortener.store backed by real SQLite files."""

from __future__ import annotations

import multiprocessing
import sqlite3
import tempfile
import unittest
from multiprocessing.synchronize import Barrier
from pathlib import Path
from unittest import mock

from shortener.store import Store, StoreFull


def _increment_worker(path: str, code: str, times: int) -> None:
    """Child process: bump the hit count of code `times` times."""
    instance = Store(Path(path))
    try:
        for _ in range(times):
            instance.redirect(code)
    finally:
        instance.close()


def _create_worker(
    path: str,
    prefix: str,
    attempts: int,
    capacity: int,
    queue: multiprocessing.Queue[list[tuple[str, str]]],
) -> None:
    """Child process: try to create `attempts` URLs; report each (code, url)
    pair that succeeded and stop at the first StoreFull."""
    created: list[tuple[str, str]] = []
    instance = Store(Path(path), capacity=capacity)
    try:
        for index in range(attempts):
            url = f"https://{prefix}.example.com/{index}"
            try:
                created.append((instance.create(url), url))
            except StoreFull:
                break
    finally:
        instance.close()
    queue.put(created)


def _fresh_start_worker(
    path: str,
    barrier: Barrier,
    queue: multiprocessing.Queue[str],
) -> None:
    """Child process: open the same brand-new database at the same instant as
    every other worker, create one row, and report success or the error."""
    try:
        barrier.wait(timeout=30)
        instance = Store(Path(path))
        instance.create("https://example.com/fresh")
        instance.close()
    except BaseException as exc:  # reported through the queue, not exitcode
        queue.put(repr(exc))
        return
    queue.put("ok")


class StoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "urls.db"

    def _open(self, *, capacity: int = 10_000) -> Store:
        instance = Store(self.path, capacity=capacity)
        self.addCleanup(instance.close)
        return instance

    def _run_processes(self, processes: list[multiprocessing.Process]) -> None:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=60)
            self.assertEqual(process.exitcode, 0)

    def test_round_trip(self) -> None:
        store = self._open()
        url = "https://example.com/some/path?a=1#frag"
        code = store.create(url)
        self.assertEqual(len(code), 8)
        self.assertEqual(store.redirect(code), url)
        self.assertEqual(store.stats(code), 1)
        store.redirect(code)
        self.assertEqual(store.stats(code), 2)

    def test_misses_return_none(self) -> None:
        store = self._open()
        self.assertIsNone(store.redirect("nope12345678"))
        self.assertIsNone(store.stats("nope12345678"))

    def test_persistence_survives_reinstantiation(self) -> None:
        first = Store(self.path)
        url = "https://example.com/"
        code = first.create(url)
        first.redirect(code)
        first.close()

        second = self._open()
        self.assertEqual(second.redirect(code), url)
        self.assertEqual(second.stats(code), 2)

    def test_collision_retries_and_never_overwrites(self) -> None:
        store = self._open()
        first_url = "https://first.example.com/"
        second_url = "https://second.example.com/"
        codes = ["a" * 8, "a" * 8, "b" * 8]
        with mock.patch("shortener.store._generate_code", side_effect=codes) as generate:
            self.assertEqual(store.create(first_url), "a" * 8)
            # Second attempt hits the taken code, retries, and gets "b" * 8.
            self.assertEqual(store.create(second_url), "b" * 8)
        self.assertEqual(generate.call_count, 3)
        self.assertEqual(store.redirect("a" * 8), first_url)
        self.assertEqual(store.redirect("b" * 8), second_url)

    def test_code_alphabet_and_length_are_exact(self) -> None:
        # Deterministic: the generator must pick exactly 8 characters, each
        # from precisely A-Z, a-z, 0-9, using the standard-library CSPRNG.
        store = self._open()
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        with mock.patch("secrets.choice", side_effect=list("AbCd1234")) as choice:
            code = store.create("https://example.com/")
        self.assertEqual(code, "AbCd1234")
        self.assertEqual(len(code), 8)
        self.assertEqual(choice.call_count, 8)
        for call in choice.call_args_list:
            self.assertEqual(call.args, (alphabet,), f"choice called with {call.args!r}")

    def test_capacity_is_enforced(self) -> None:
        store = self._open(capacity=2)
        store.create("https://one.example.com/")
        store.create("https://two.example.com/")
        with self.assertRaises(StoreFull):
            store.create("https://three.example.com/")
        # The store still works after StoreFull; unknown codes stay misses.
        self.assertIsNone(store.redirect("missing12345"))
        self.assertIsNone(store.stats("missing12345"))

    def test_concurrent_increments_are_not_lost(self) -> None:
        seed = self._open()
        code = seed.create("https://example.com/")
        seed.close()

        workers = 4
        per_worker = 25
        processes = [
            multiprocessing.Process(
                target=_increment_worker, args=(str(self.path), code, per_worker)
            )
            for _ in range(workers)
        ]
        self._run_processes(processes)

        reader = self._open()
        self.assertEqual(reader.stats(code), workers * per_worker)

    def test_concurrent_creates_respect_capacity(self) -> None:
        capacity = 5
        workers = 4
        attempts = 10
        queue: multiprocessing.Queue[list[tuple[str, str]]] = multiprocessing.Queue()
        processes = [
            multiprocessing.Process(
                target=_create_worker,
                args=(str(self.path), f"w{index}", attempts, capacity, queue),
            )
            for index in range(workers)
        ]
        self._run_processes(processes)

        created: list[tuple[str, str]] = []
        for _ in range(workers):
            created.extend(queue.get(timeout=5))
        self.assertEqual(len(created), capacity)

        # Every successful create is retrievable and starts at zero hits.
        reader = self._open()
        for code, url in created:
            self.assertEqual(reader.redirect(code), url)
            self.assertEqual(reader.stats(code), 1)

    def test_concurrent_fresh_startup_succeeds(self) -> None:
        # Regression: processes opening the same brand-new database at the
        # same instant must all initialize without errors.
        workers = 8
        rounds = 10
        queue: multiprocessing.Queue[str] = multiprocessing.Queue()
        last_path = self.path
        for round_no in range(rounds):
            last_path = Path(self._tmp.name) / f"urls-{round_no}.db"
            barrier = multiprocessing.Barrier(workers)
            processes = [
                multiprocessing.Process(
                    target=_fresh_start_worker,
                    args=(str(last_path), barrier, queue),
                )
                for _ in range(workers)
            ]
            self._run_processes(processes)
            results = [queue.get(timeout=10) for _ in range(workers)]
            self.assertEqual(results, ["ok"] * workers, f"round {round_no} failed")

        # The last round's database holds every worker's committed row.
        with sqlite3.connect(last_path) as conn:
            (count,) = conn.execute("SELECT COUNT(*) FROM urls").fetchone()
        self.assertEqual(count, workers)
