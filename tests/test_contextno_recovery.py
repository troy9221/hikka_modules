"""Offline regression tests for startup recovery (no Hikka or Telegram)."""
import ast
import asyncio
import time
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

source = Path(__file__).resolve().parents[1] / "contextno_codex.py"
tree = ast.parse(source.read_text(encoding="utf-8"))
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ContextnoCodexMod")
names = {"client_ready", "_schedule_resume", "_resume_group", "_group_rule", "_is_armed", "_is_enabled", "on_unload"}
cls.decorator_list = []
cls.bases = []
cls.body = [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
window = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "play_window_state")
ns = dict(asyncio=asyncio, time=time, datetime=datetime, timedelta=timedelta, MOSCOW_TZ=timezone(timedelta(hours=3)))
exec(compile(ast.Module(body=[window, cls], type_ignores=[]), str(source), "exec"), ns)
Module = ns["ContextnoCodexMod"]

class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        m = self.m = Module()
        m.config = {"group_rules": [], "codex_model": "auto"}
        m._window_tasks = set()
        m._resume_tasks = {}
        m._unloading = False
        m._play_timers = {}
        m._window_timers = {}
        m._rounds = {}
        m._config_hook = None
        m.get = lambda key, default=None: default
        m.set = Mock()
        m._attach_group_settings = Mock()
        m._migrate_enabled_groups = AsyncMock()
        m._group_rules_changed = Mock()
        m._resume_game = AsyncMock(return_value="ok")

    async def asyncTearDown(self):
        await self.m.on_unload()

    async def test_startup_permissions(self):
        m = self.m
        deadline = int(time.time()) + 600
        m.config["group_rules"] = ["-1 | allow | A", "-2 | deny | B",
            "-3 | allow@1 | C", f"-4 | allow@{deadline} | D"]
        await m.client_ready()
        await asyncio.gather(*m._window_tasks)
        self.assertEqual({c.args[0] for c in m._resume_game.await_args_list}, {-1, -4})
        self.assertEqual(m._resume_game.await_count, 2)
        self.assertIn(f"-4 | allow@{deadline} | D", m.config["group_rules"])

    async def test_closed_window(self):
        m = self.m
        m.config["group_rules"] = ["-1 | allow | A"]
        now = datetime.now(ns["MOSCOW_TZ"])
        minute = now.hour * 60 + now.minute
        m.get = lambda key, default=None: {"-1": [(minute+10)%1440, (minute+20)%1440]} if key == "play_windows" else default
        await m.client_ready()
        self.assertFalse(m._window_tasks)
        m._resume_game.assert_not_awaited()

    async def test_concurrent_resume_and_unload(self):
        m = self.m
        m.config["group_rules"] = ["-1 | allow | A"]
        started = asyncio.Event()
        async def blocked(*args):
            started.set()
            await asyncio.Event().wait()
        m._resume_game.side_effect = blocked
        m._schedule_resume("-1")
        await started.wait()
        m._schedule_resume("-1")
        await m._resume_group(-1)
        self.assertEqual(m._resume_game.await_count, 1)
        await m.on_unload()
        self.assertFalse(m._resume_tasks)
        self.assertFalse(m._window_tasks)

if __name__ == "__main__":
    unittest.main()
