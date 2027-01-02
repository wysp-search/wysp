"""Jan 1, 2027 outage: one shared, backed-up pool meant no search got any source."""
from tests import _offline  # noqa: F401
import threading
import time
import unittest
from unittest import mock

import blend
import core
import results
import searchtests


class Pools(unittest.TestCase):
    def test_stale_job_is_dropped_not_run(self):
        pool, gate, ran = core.WorkPool(max_workers=1), threading.Event(), []
        with mock.patch.object(core, "MAX_QUEUE", 0.05):
            pool.submit(gate.wait, 5)
            late = pool.submit(ran.append, 1)
            time.sleep(0.1)
            gate.set()
            self.assertIsInstance(late.exception(timeout=2), core.PoolBusy)
        self.assertEqual(ran, [])
        self.assertEqual(pool.submit(lambda: 7).result(timeout=2), 7)

    def test_own_index_answers_while_the_web_pool_is_full(self):
        gate = threading.Event()
        busy = [core._pool.submit(gate.wait, 10) for _ in range(40)]
        try:
            cfg = dict(core.load_config(), sources=["learn", "wikipedia"], cache_seconds=0)
            hit = [{"title": "Volcano", "url": "https://x.org/volcano", "snippet": "volcano"}]
            with mock.patch.dict(blend.SOURCES, {"learn": lambda *a, **k: hit}), mock.patch.object(blend, "TIMEOUT", 0.2):
                _res, failed, used = blend.blended_search("volcano", 1, cfg, "strict", "9-12", False, "")
            self.assertIn("learn", used)
            self.assertIn("wikipedia", failed)
            self.assertEqual(blend.SOURCE_ERRORS["wikipedia"], core.BUSY)
        finally:
            gate.set()
            for f in busy:
                f.cancel()

    def test_picture_rows_do_not_use_the_web_pool(self):
        with mock.patch.object(core._pool, "submit", side_effect=AssertionError("web pool used")), \
                mock.patch.object(results, "media_search", return_value=([], [])), mock.patch.object(results, "_mix_news", return_value=[]):
            futs = results.mix_start("volcano", core.load_config(), "9-12", False, "strict")
            self.assertEqual(set(futs), {"images", "videos", "news"})
            for f in futs.values():
                f.result(timeout=3)


class OutageReport(unittest.TestCase):
    def rows(self, n):
        cases = searchtests.CASES[:n]
        return [{"q": c["q"], "cat": c["cat"], "band": c["band"], "city": c["city"], "tab": c.get("tab", ""), "ok": False, "skipped": False,
                 "problems": [searchtests.NO_SOURCE], "top": [], "at": f"05:{i:02d}"} for i, c in enumerate(cases)]

    def check(self, n, answer):
        rows = self.rows(n)
        with mock.patch.object(searchtests, "run_case", return_value=answer), mock.patch.object(searchtests.time, "sleep"):
            return rows, searchtests.recheck_outage(None, {}, rows, False, lambda m: None)

    def test_retried_and_still_reported(self):
        rows, out = self.check(6, ([], [], []))
        self.assertEqual((out["n"], out["passed"], out["first"], out["last"]), (6, 6, "05:00", "05:05"))
        self.assertTrue(all(r["ok"] for r in rows))
        text = searchtests.report_text({"when": "", "version": "", "mode": "", "passed": 6, "total": 6, "rows": rows, "outage": out})
        self.assertIn("WYSP TROUBLE: 6 searches", text)

    def test_a_real_failure_stays_a_failure(self):
        rows, out = self.check(6, ([searchtests.NO_SOURCE], [], []))
        self.assertEqual(out["passed"], 0)
        self.assertFalse(any(r["ok"] or r["skipped"] for r in rows))

    def test_a_few_misses_are_not_an_outage(self):
        rows, out = self.check(3, ([], [], []))
        self.assertEqual(out, {})
        self.assertFalse(any(r["ok"] for r in rows))

    def test_source_errors_reach_the_report(self):
        import server
        self.assertIs(server.SOURCE_ERRORS, blend.SOURCE_ERRORS)


class CacheMemory(unittest.TestCase):
    def test_limited_by_size_oldest_first(self):
        from bytecache import ByteCache
        c = ByteCache(100_000)
        for i in range(50):
            c[i] = (time.time() + 60, [{"text": str(i) + "x" * 9_000}])
        self.assertLessEqual(c.bytes, 100_000)
        self.assertNotIn(0, c)
        self.assertIn(49, c)
        c[49] = (0, "small")
        c.pop(48, None)
        self.assertEqual(c.bytes, sum(c._sizes.values()))
        self.assertEqual(len(c), len(c._sizes))
        c["huge"] = "x" * 200_000       # never pushes everything else out
        self.assertNotIn("huge", c)
        self.assertIn(49, c)
        c.clear()
        self.assertEqual((c.bytes, c.pop("gone", None)), (0, None))

    def test_the_big_caches_are_limited(self):
        import answers
        import howto
        import places
        total = sum(c.max_bytes for c in (core._cache, answers._cache, howto._cache, places._cache, results._ia_last_good))
        self.assertLess(total, 250 * 1024 * 1024)


class WikipediaBusy(unittest.TestCase):
    """Jan 2, 2027: "jane goodall" came back without its Wikipedia article, and nothing said Wikipedia had failed."""
    BUSY = {"error": {"code": "cirrussearch-too-busy-error", "info": "Search is currently too busy. Please try again later."}}
    GOOD = {"query": {"search": [{"title": "Jane Goodall", "snippet": "Jane Goodall was an English primatologist"}]}}

    def ask(self, *replies):
        import websources
        core._cache.clear()
        with mock.patch.object(websources, "_get_json", side_effect=list(replies)):
            try:
                return core.cached_call("wikipedia", websources.src_wikipedia, ("jane goodall", 1, 10, "strict", "9-12", ""), 3600)
            finally:
                self.cached = len(core._cache)

    def test_asked_once_more(self):
        self.assertEqual([r["title"] for r in self.ask(self.BUSY, self.GOOD)], ["Jane Goodall"])

    def test_busy_twice_is_a_failure_and_not_cached(self):
        import answers
        with self.assertRaises(answers.WikiBusy):
            self.ask(self.BUSY, self.BUSY)
        self.assertEqual(self.cached, 0)

    def test_other_replies_unchanged(self):
        import answers
        for d in ({"error": {"code": "no-such-entity"}}, {"query": {}}, [1], {"error": "text"}):
            self.assertIs(answers.wiki_checked(d), d)
