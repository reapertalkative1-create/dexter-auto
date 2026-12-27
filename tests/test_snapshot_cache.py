"""The panel poll must not re-read the same lists when nothing changed.

The panel refreshes every second. At tens of thousands of accounts, rebuilding
the label list, the proxy rows, the bindings and the per-state counts on every
poll costs more than the page of rows the user actually looks at. Each of those
is memoised on db.total_changes, which rises on every INSERT/UPDATE/DELETE, so
the cache can never go stale, whatever path wrote.
"""
import sys, tempfile, unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "login" / "control"), str(root / "monitor")]
import backend

KEY = "abcdef0123456789abcdef0123456789"


class User:
    first_name, last_name, username, deleted = "a", "", "", False


class SnapshotCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "telegram"
        self.folder.mkdir(parents=True)
        backend.atomic(self.folder / "app.cfg", f"12345 {KEY}".encode("ascii"))
        self.b = backend.Backend(self.folder)
        for n in range(1, 4):
            self.b.registry.save(n, User())
        self.b.registry.annotate(1, "Alias", "Nhóm A")
        self.b.registry.proxy_add([("socks5", "1.2.3.4", 1080, "", "", "p1")])
        self.b.registry.proxy_bind(1, self.b.registry.proxy_rows()[0]["id"])

    def tearDown(self):
        self.b.db.close()
        self.tmp.cleanup()

    def test_a_repeated_poll_reuses_the_cached_lists(self):
        # A hit and a miss both call the method, so the only honest counter is
        # the memo itself: nothing may be rebuilt when nothing was written.
        hits, misses = [], []
        original = backend.Registry._cached
        def spy(registry, name, build):
            stamp = registry.db.total_changes
            hit = registry._memo.get(name)
            (hits if hit is not None and hit[0] == stamp else misses).append(name)
            return original(registry, name, build)
        backend.Registry._cached = spy
        try:
            self.b.snapshot()
            del misses[:]
            view = self.b.snapshot()
        finally:
            backend.Registry._cached = original

        self.assertEqual(misses, [])
        self.assertEqual(sorted(set(hits)),
                         ["counts", "groups", "health_summary", "labels", "proxy_bindings",
                          "proxy_count", "proxy_rows"])
        self.assertEqual(view["total"], 3)
        self.assertEqual(view["labels"], ["Nhóm A"])
        self.assertEqual(view["proxy"]["total"], 1)
        self.assertEqual(view["proxy"]["bound"], 1)
        self.assertEqual(view["accounts"][0]["proxy"], "socks5://1.2.3.4:1080")

    def test_a_write_brings_the_cache_back_in_sync(self):
        self.assertEqual(self.b.snapshot()["total"], 3)
        self.b.registry.save(4, User())
        self.b.registry.annotate(1, "Alias", "Nhóm B")
        self.b.registry.proxy_add([("socks5", "5.6.7.8", 1080, "", "", "p2")])

        view = self.b.snapshot()

        self.assertEqual(view["total"], 4)
        self.assertEqual(view["labels"], ["Nhóm B"])
        self.assertEqual(view["proxy"]["total"], 2)

    def test_a_binding_alone_invalidates_the_bindings_cache(self):
        self.b.snapshot()
        self.b.registry.proxy_bind(2, self.b.registry.proxy_rows()[0]["id"])

        view = self.b.snapshot()

        self.assertEqual(view["proxy"]["bound"], 2)
        self.assertEqual(view["accounts"][1]["proxy"], "socks5://1.2.3.4:1080")

    def test_a_wiped_pool_is_not_remembered(self):
        self.b.snapshot()
        self.b.registry.proxy_clear()
        self.assertEqual(self.b.snapshot()["proxy"]["total"], 0)

    def test_a_new_health_verdict_shows_up_at_once(self):
        self.b.snapshot()
        self.b.registry.health(1, "ok", "")
        self.assertEqual(self.b.snapshot()["health_counts"]["ok"], 1)


if __name__ == "__main__":
    unittest.main()
