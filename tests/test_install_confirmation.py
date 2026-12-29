import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin"))
import main


class Host:
    def __init__(self, package, next_package):
        self.queue = asyncio.Queue()
        self.queue.put_nowait({"op": "config", "data": {"game_package": package}})
        self.next_package = next_package
        self.confirmed = False
        self.deferred = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def recv(self):
        return '{"accepted":true}'

    def __aiter__(self):
        return self

    async def __anext__(self):
        return json.dumps(await self.queue.get())

    async def send(self, raw):
        message = json.loads(raw)
        if message["op"] == "status":
            steps = message["fields"]["startup_check"]["steps"]
            detail = next(step["detail"] for step in steps if step["key"] == "bridge_install")
            if detail == "ready" and not self.confirmed:
                self.confirmed = True
                self.queue.put_nowait({"op": "config_changed", "key": "install_bridge_now", "value": True})
            if detail == "deferred" and not self.deferred:
                self.deferred = True
                self.queue.put_nowait({"op": "config_changed", "key": "game_package",
                                       "value": self.next_package})
        if message["op"] == "set_config" and message["key"] == "install_bridge_now":
            self.queue.put_nowait({"op": "stop"})


class InstallConfirmationTest(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, target, next_version="1.0"):
        with tempfile.TemporaryDirectory() as temp:
            first, second = str(Path(temp) / "A"), str(Path(temp) / target)
            host = Host(first, second)
            writes = []

            def inspect(root, package, detect):
                return dict(package=package, state="warn", detail="ready" if package else "pending",
                            needs_update=True, available_version=next_version if host.deferred else "1.0")

            def install(root, package, detect, approved):
                if host.deferred:
                    writes.append(package)
                    return dict(package=package, state="ok", detail="done")
                return dict(package=package, state="warn", detail="deferred", game_running=True)

            env = dict(DGHUB_HOST="localhost", DGHUB_PORT="1", DGHUB_TOKEN="dummy",
                       DGHUB_PLUGIN_ROOT=str(ROOT / "plugin"), MAIMAI_LINK_DISABLE_UPDATE_CHECK="1")
            with patch.dict(os.environ, env), patch.object(main, "SseClient"), \
                 patch.object(main.websockets, "connect", return_value=host), \
                 patch.object(main, "inspect_bridge_installation", inspect), \
                 patch.object(main, "ensure_bridge_installed", install):
                await asyncio.wait_for(main.main(), timeout=8)
            self.assertTrue(host.deferred)
            return [Path(p).name for p in writes]

    async def test_switch_requires_new_confirmation(self):
        self.assertEqual(await self.exercise("B"), [])

    async def test_version_change_requires_new_confirmation(self):
        self.assertEqual(await self.exercise("A", "2.0"), [])

    async def test_same_target_can_finish_after_exit(self):
        self.assertEqual(await self.exercise("A"), ["A"])
