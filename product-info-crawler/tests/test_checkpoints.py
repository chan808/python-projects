import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crawler_core.checkpoints import CheckpointStore, ConcurrentRunError


class CheckpointStoreTest(unittest.TestCase):
    def test_round_trip_and_restore_only_completed_products(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            products = [
                {
                    "name": "완료",
                    "reference": "A-1",
                    "url": "https://example.com/a",
                    "description": "상세",
                    "_detail_status": "complete",
                },
                {
                    "name": "실패",
                    "reference": "B-1",
                    "url": "https://example.com/b",
                    "_detail_status": "failed",
                    "_detail_error": "timeout",
                },
            ]

            path = store.save("brand", "가방/여성", "https://example.com/list", products)
            self.assertTrue(path.exists())

            checkpoint = store.load("brand", "가방/여성", "https://example.com/list")
            self.assertIsNotNone(checkpoint)
            self.assertEqual(checkpoint.completed_identities, frozenset({"ref:A-1"}))

            current = [
                {"name": "완료 새 이름", "reference": "A-1", "url": "https://example.com/a"},
                {"name": "실패", "reference": "B-1", "url": "https://example.com/b"},
            ]
            restored = store.restore_completed(
                "brand", "가방/여성", "https://example.com/list", current
            )
            self.assertEqual(restored, 1)
            self.assertEqual(current[0]["description"], "상세")
            self.assertEqual(current[0]["name"], "완료 새 이름")
            self.assertNotIn("_detail_done", current[1])

    def test_url_change_invalidates_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            store.save("brand", "cat", "https://example.com/old", [])
            self.assertIsNone(store.load("brand", "cat", "https://example.com/new"))

    def test_corrupt_checkpoint_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            path = store.path_for("brand", "cat")
            path.parent.mkdir(parents=True)
            path.write_text("{broken", encoding="utf-8")
            self.assertIsNone(store.load("brand", "cat"))

    def test_valid_json_with_wrong_root_type_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            path = store.path_for("brand", "cat")
            path.parent.mkdir(parents=True)
            path.write_text("[]", encoding="utf-8")

            self.assertIsNone(store.load("brand", "cat"))
            self.assertEqual(store.list_checkpoints(), [])

    def test_invalid_completed_identity_shape_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            path = store.save("brand", "cat", "https://example.com", [])
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["completed_identities"] = {"unexpected": True}
            path.write_text(json.dumps(payload), encoding="utf-8")

            self.assertIsNone(store.load("brand", "cat"))

    def test_explicit_failed_status_wins_over_stale_done_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            store.save(
                "brand",
                "cat",
                "https://example.com",
                [{
                    "reference": "A1",
                    "url": "https://example.com/a1",
                    "_detail_status": "failed",
                    "_detail_done": True,
                }],
            )

            checkpoint = store.load("brand", "cat")
            self.assertEqual(checkpoint.completed_identities, frozenset())
            current = [{"reference": "A1", "url": "https://example.com/a1"}]
            self.assertEqual(
                store.restore_completed("brand", "cat", "https://example.com", current),
                0,
            )
            self.assertEqual(current[0]["_detail_status"], "failed")
            self.assertNotIn("_detail_done", current[0])

    def test_clear_removes_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            store.save("brand", "cat", "https://example.com", [])
            store.clear("brand", "cat")
            self.assertIsNone(store.load("brand", "cat"))

    def test_serialized_checkpoint_never_uses_unsafe_category_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            path = store.save("../brand", "../../cat", "https://example.com", [])
            self.assertTrue(path.resolve().is_relative_to(Path(temp_dir).resolve()))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["category_name"], "../../cat")

    def test_concurrent_saves_use_independent_temps_and_valid_last_writer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))
            barrier = threading.Barrier(8)

            def save(index: int):
                barrier.wait()
                return store.save(
                    "brand",
                    "cat",
                    "https://example.com",
                    [{
                        "reference": f"R{index}",
                        "_detail_status": "complete",
                    }],
                )

            with ThreadPoolExecutor(max_workers=8) as executor:
                paths = list(executor.map(save, range(8)))

            self.assertTrue(all(path.exists() for path in paths))
            checkpoint = store.load("brand", "cat")
            self.assertIsNotNone(checkpoint)
            self.assertEqual(len(checkpoint.products), 1)
            self.assertIn(
                checkpoint.products[0]["reference"],
                {f"R{index}" for index in range(8)},
            )
            self.assertEqual(list(Path(temp_dir).glob("**/*.tmp")), [])

    def test_category_lock_rejects_overlapping_run(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = CheckpointStore(Path(temp_dir))

            def try_second_lock():
                with store.category_lock("brand", "cat"):
                    return True

            with store.category_lock("brand", "cat"):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(try_second_lock)
                    with self.assertRaises(ConcurrentRunError):
                        future.result()


if __name__ == "__main__":
    unittest.main()
