"""Tests for the configurable topic strategy (no network)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.research import topics as T  # noqa: E402

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BuildTargetsTests(unittest.TestCase):
    def setUp(self):
        self.cfg = T.load_topic_config()

    def test_returns_finite_number_of_rounds(self):
        targets = T.build_targets(["UK Garage", "Dubstep"], rounds=2, config=self.cfg)
        self.assertEqual(len(targets), 2)

    def test_genre_query_is_specific(self):
        targets = T.build_targets(["UK Garage"], rounds=1, config=self.cfg)
        self.assertEqual(targets[0].category, "UK Garage")
        self.assertIn("garage", targets[0].query.lower())

    def test_defaults_when_no_categories(self):
        targets = T.build_targets(None, rounds=3, config=self.cfg)
        self.assertEqual(len(targets), 3)
        # Default genres come from the config, not a single generic query.
        self.assertTrue(all(t.genre for t in targets))

    def test_resource_type_only(self):
        targets = T.build_targets(["Serum Presets"], rounds=1, config=self.cfg)
        self.assertEqual(targets[0].category, "Serum Presets")
        self.assertIn("serum", targets[0].query.lower())

    def test_genre_and_resource_combine(self):
        targets = T.build_targets(["UK Garage", "Sample Packs"], rounds=1, config=self.cfg)
        self.assertEqual(len(targets), 1)
        self.assertIn("garage", targets[0].query.lower())
        self.assertIn("sample", targets[0].query.lower())
        self.assertEqual(targets[0].genre, "UK Garage")
        self.assertEqual(targets[0].resource_type, "Sample Packs")

    def test_rounds_never_exceed_available_targets(self):
        targets = T.build_targets(["UK Garage"], rounds=99, config=self.cfg)
        self.assertLessEqual(len(targets), len(self.cfg["genres"]))

    def test_duplicate_queries_collapsed(self):
        # Requesting the same genre twice must not produce duplicate rounds.
        targets = T.build_targets(["UK Garage", "UK Garage"], rounds=5, config=self.cfg)
        self.assertEqual(len(targets), 1)

    def test_session_defaults_expose_ui_choices(self):
        d = T.session_defaults(self.cfg)
        self.assertEqual(d["rounds"], 3)
        self.assertEqual(d["duration_minutes"], 15)
        self.assertIn("Dubstep", d["genres"])
        self.assertIn("Plugins", d["resource_types"])


class ConfigLoadingTests(unittest.TestCase):
    def test_default_file_loads(self):
        cfg = T.load_topic_config(os.path.join(PROJECT_ROOT, "data", "research_topics.json"))
        self.assertIn("UK Garage", cfg["genres"])
        self.assertIn("Sample Packs", cfg["resource_types"])

    def test_missing_file_falls_back_to_defaults(self):
        cfg = T.load_topic_config("/nonexistent/path/topics.json")
        self.assertIn("Dubstep", cfg["genres"])

    def test_custom_config_changes_queries_without_code_change(self):
        tmp = tempfile.mkdtemp(prefix="ss_topics_")
        path = os.path.join(tmp, "t.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "defaults": {"rounds": 1},
                "genres": {"Test Genre": {"query": "test genre", "keywords": ["x"]}},
                "resource_types": {"Test Res": {"query": "res", "keywords": ["y"]}},
            }, fh)
        cfg = T.load_topic_config(path)
        targets = T.build_targets(["Test Genre"], rounds=1, config=cfg)
        # No resource type given -> the config's default resource is used.
        self.assertEqual(targets[0].query, "test genre sample pack")

    def test_env_var_overrides_path(self):
        tmp = tempfile.mkdtemp(prefix="ss_topics_env_")
        path = os.path.join(tmp, "env.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"genres": {"Env Genre": {"query": "env", "keywords": []}}}, fh)
        old = os.environ.get(T.TOPICS_FILE_ENV)
        os.environ[T.TOPICS_FILE_ENV] = path
        try:
            cfg = T.load_topic_config()
            self.assertIn("Env Genre", cfg["genres"])
        finally:
            if old is None:
                os.environ.pop(T.TOPICS_FILE_ENV, None)
            else:
                os.environ[T.TOPICS_FILE_ENV] = old


if __name__ == "__main__":
    unittest.main()
