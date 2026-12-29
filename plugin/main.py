"""DGHub plugin for the local XiaoLanMaiBrdge maimai DX event stream."""

import asyncio
import json
import math
import os
import socket
import sys
import threading
import time
import urllib.request
from datetime import datetime

from installer import ensure_bridge_installed, inspect_bridge_installation
from update_checker import check_for_updates
try:
    import websockets
except ImportError:
    print("websockets is required by this DGHub plugin", file=sys.stderr)
    raise


DEFAULT_CONFIG = {
    "game_package": "",
    "auto_detect_game": True,
    "install_bridge_now": False,
    "endpoint": "http://127.0.0.1:8891/events",
    "debug": False,
    "p1_enabled": True,
    "p2_enabled": False,
    "judge_duration": 1.0,
    "judge_preset": "CS2-\u53d7\u4f24",
    "channel": "both",
    "stack_by_count": False,
    "miss_enabled": True,
    "miss_strength": 40,
    "good_enabled": False,
    "good_strength": 25,
    "great_enabled": False,
    "great_strength": 15,
    "perfect_enabled": False,
    "perfect_strength": 8,
    "critical_enabled": False,
    "critical_strength": 5,
    "settle_enabled": False,
    "settle_no_miss_only": False,
    "settle_strength": 25,
    "settle_duration": 2.0,
    "settle_preset": "CS2-\u53d7\u4f24",
}


def as_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_float(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


class SseClient:
    def __init__(self, loop, output_queue):
        self._loop = loop
        self._output_queue = output_queue
        self._lock = threading.Lock()
        self._stop = None
        self._thread = None
        self._response = None
        self._generation = 0
        self.endpoint = None

    @property
    def generation(self):
        return self._generation

    def start(self, endpoint):
        self.stop()
        self._generation += 1
        generation = self._generation
        self.endpoint = endpoint
        stop_event = threading.Event()
        self._stop = stop_event
        thread = threading.Thread(
            target=self._run,
            args=(endpoint, generation, stop_event),
            daemon=True,
            name="maimai-link-sse",
        )
        self._thread = thread
        thread.start()

    def stop(self):
        stop_event = self._stop
        if stop_event is not None:
            stop_event.set()
        with self._lock:
            response = self._response
            self._response = None
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        self._thread = None
        self._stop = None

    def _emit(self, generation, event):
        self._loop.call_soon_threadsafe(
            self._output_queue.put_nowait, (generation, event)
        )

    def _run(self, endpoint, generation, stop_event):
        while not stop_event.is_set():
            try:
                self._read_once(endpoint, generation, stop_event)
                if not stop_event.is_set():
                    self._emit(generation, {"_error": "stream closed"})
            except Exception as exc:
                if not stop_event.is_set():
                    self._emit(generation, {"_error": str(exc)})
            finally:
                with self._lock:
                    response = self._response
                    self._response = None
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass

            if stop_event.wait(3):
                return

    def _read_once(self, endpoint, generation, stop_event):
        request = urllib.request.Request(endpoint)
        request.add_header("Accept", "text/event-stream")
        request.add_header("Cache-Control", "no-cache")
        response = urllib.request.urlopen(request, timeout=15)
        with self._lock:
            self._response = response

        sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass

        self._emit(generation, {"_connected": endpoint})
        data_lines = []
        while not stop_event.is_set():
            raw = response.readline()
            if not raw:
                return
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if not line:
                if data_lines:
                    payload = "\n".join(data_lines)
                    data_lines = []
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict):
                        self._emit(generation, event)
                continue
            if line.startswith(":"):
                continue
            if line.startswith("data:"):
                value = line[5:]
                if value.startswith(" "):
                    value = value[1:]
                data_lines.append(value)


async def main():
    host = os.environ["DGHUB_HOST"]
    port = os.environ["DGHUB_PORT"]
    token = os.environ["DGHUB_TOKEN"]
    plugin_root = os.environ.get(
        "DGHUB_PLUGIN_ROOT", os.path.dirname(os.path.abspath(__file__))
    )
    manifest_path = os.path.join(plugin_root, "manifest.json")
    with open(manifest_path, encoding="utf-8") as manifest_file:
        manifest = json.load(manifest_file)
    plugin_version = str(manifest.get("version", ""))
    cfg = dict(DEFAULT_CONFIG)
    loop = asyncio.get_running_loop()
    event_queue = asyncio.Queue()
    source = SseClient(loop, event_queue)
    last_counts = {1: None, 2: None}
    install_wakeup = asyncio.Event()
    inspected_target = None
    approved_target = None

    def apply_install_confirmation(enabled):
        nonlocal approved_target
        if not enabled:
            approved_target = None
        elif not cfg["install_bridge_now"]:
            # Only the last target shown to this host can be approved. A stale
            # saved flag on startup is not proof of confirmation for a new path.
            approved_target = inspected_target
        cfg["install_bridge_now"] = bool(enabled)

    install_state = {
        "state": "pending",
        "detail": "等待识别游戏目录",
        "hint": "启动一次游戏即可自动识别，或在配置中填写 Package 目录",
        "path_state": "pending",
        "path_detail": "尚未找到游戏目录",
        "package": "",
        "detected": False,
        "game_running": False,
        "restart_required": False,
        "backup": "",
    }
    stream_state = {
        "state": "pending",
        "detail": "等待 XiaoLanMaiBrdge 数据流",
        "hint": "安装桥接后启动游戏；插件会自动重连",
    }
    restart_notice = [False]
    last_status = [None]
    last_checked_at = [""]
    update_state = {
        "state": "pending",
        "detail": "正在从 GitHub 检查插件更新",
        "hint": "",
    }

    async def report(ws):
        bridge_state = dict(install_state)
        if restart_notice[0] and bridge_state.get("game_running"):
            bridge_state.update({
                "state": "warn",
                "detail": "桥接已安装，需要重启游戏后生效",
                "hint": "退出并重新启动一次游戏；之后无需重复安装",
            })

        if stream_state["state"] == "ok":
            display = "已连接，等待游戏判定"
        elif restart_notice[0]:
            display = "桥接已安装，请重启游戏"
        elif bridge_state.get("state") == "fail":
            display = "桥接安装失败"
        elif not bridge_state.get("package"):
            display = "等待识别游戏目录"
        else:
            display = "等待游戏"

        fields = {
            "display_status": display,
            "startup_check": {
                "title": "maimai DX 桥接检查",
                "updated_at": last_checked_at[0],
                "steps": [
                    {
                        "key": "plugin",
                        "title": "DGHub 插件进程",
                        "state": "ok",
                        "detail": "已连接 DGHub",
                    },
                    {
                        "key": "plugin_update",
                        "title": "DGHub 插件版本",
                        "state": update_state["state"],
                        "detail": update_state["detail"],
                        "hint": update_state["hint"],
                    },
                    {
                        "key": "game_path",
                        "title": "当前游戏包体",
                        "state": bridge_state.get("path_state", "pending"),
                        "detail": bridge_state.get("path_detail", "尚未找到游戏目录"),
                        "hint": "可在插件配置中填写包含 Sinmai.exe 的 Package 目录",
                    },
                    {
                        "key": "bridge_install",
                        "title": "XiaoLanMaiBrdge DLL 检测",
                        "state": bridge_state.get("state", "pending"),
                        "detail": bridge_state.get("detail", "等待检测"),
                        "hint": bridge_state.get("hint", ""),
                    },
                    {
                        "key": "bridge_stream",
                        "title": "游戏判定数据",
                        "state": stream_state["state"],
                        "detail": stream_state["detail"],
                        "hint": stream_state["hint"],
                    },
                ],
            },
        }
        signature = json.dumps(fields, ensure_ascii=False, sort_keys=True)
        if signature == last_status[0]:
            return
        last_status[0] = signature
        await ws.send(json.dumps({
            "op": "status",
            "fields": fields,
        }, ensure_ascii=False))

    async def log(ws, level, message):
        await ws.send(json.dumps({
            "op": "log",
            "level": level,
            "message": message,
        }, ensure_ascii=False))

    async def installer_loop(ws):
        nonlocal install_state, inspected_target
        logged_backup = ""
        while True:
            install_wakeup.clear()
            try:
                options = (cfg["game_package"], bool(cfg["auto_detect_game"]))
                inspection = await asyncio.to_thread(
                    inspect_bridge_installation, plugin_root, *options
                )
                if options != (cfg["game_package"], bool(cfg["auto_detect_game"])):
                    continue  # Discard a stale inspection after a settings change.
                result = inspection
                package = inspection.get("package")
                version = inspection.get("available_version")
                inspected_target = (
                    (os.path.normcase(os.path.realpath(package)), version)
                    if package and version and inspection.get("needs_update") else None
                )
                approved = bool(cfg["install_bridge_now"])
                if approved and (not approved_target or approved_target != inspected_target):
                    apply_install_confirmation(False)
                    await ws.send(json.dumps({
                        "op": "set_config", "key": "install_bridge_now", "value": False,
                    }))
                    if inspection.get("needs_update"):
                        result["hint"] = "安装目录或版本已变更或尚未确认，请核对后重新确认"
                elif approved:
                    result = await asyncio.to_thread(
                        ensure_bridge_installed,
                        plugin_root,
                        inspection.get("package") or cfg["game_package"],
                        False,
                        True,
                    )
                    if result.get("state") in ("ok", "fail"):
                        apply_install_confirmation(False)
                        await ws.send(json.dumps({
                            "op": "set_config",
                            "key": "install_bridge_now",
                            "value": False,
                        }, ensure_ascii=False))
            except Exception as exc:
                result = {
                    "state": "fail",
                    "detail": "桥接检测失败：" + str(exc),
                    "hint": "重新启用插件；若问题持续，请重新导入官方 ZIP",
                    "path_state": "pending",
                    "path_detail": "桥接检测异常",
                    "package": "",
                    "detected": False,
                    "game_running": False,
                    "restart_required": False,
                    "backup": "",
                }
                if cfg.get("install_bridge_now"):
                    apply_install_confirmation(False)
                    await ws.send(json.dumps({
                        "op": "set_config",
                        "key": "install_bridge_now",
                        "value": False,
                    }, ensure_ascii=False))
            install_state = result
            last_checked_at[0] = datetime.now().isoformat(timespec="seconds")
            if result.get("restart_required"):
                restart_notice[0] = True
            elif restart_notice[0] and not result.get("game_running"):
                restart_notice[0] = False

            detected_package = result.get("package", "")
            if result.get("detected") and detected_package != cfg["game_package"]:
                cfg["game_package"] = detected_package
                await ws.send(json.dumps({
                    "op": "set_config",
                    "key": "game_package",
                    "value": detected_package,
                }, ensure_ascii=False))

            backup = result.get("backup", "")
            if backup and backup != logged_backup:
                logged_backup = backup
                await log(ws, "info", "桥接旧文件已备份到 " + backup)
            await report(ws)

            try:
                await asyncio.wait_for(install_wakeup.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                pass

    async def update_loop(ws):
        while True:
            if os.environ.get("MAIMAI_LINK_DISABLE_UPDATE_CHECK") == "1":
                update_state.update({
                    "state": "pending",
                    "detail": "测试环境未执行更新检查",
                    "hint": "",
                })
                await report(ws)
                return
            try:
                result = await asyncio.to_thread(check_for_updates, plugin_version)
                if result["state"] == "update":
                    update_state.update({
                        "state": "warn",
                        "detail": "发现新版本 {0}（当前 {1}）".format(
                            result["latest_version"], plugin_version
                        ),
                        "hint": "下载：" + result["release_url"],
                    })
                else:
                    update_state.update({
                        "state": "ok",
                        "detail": "当前 {0} 已是最新版".format(plugin_version),
                        "hint": "更新来源：GitHub / XiaoLan9999/maimai-dghub-link",
                    })
            except Exception as exc:
                update_state.update({
                    "state": "warn",
                    "detail": "暂时无法检查插件更新",
                    "hint": "GitHub 检查失败：" + str(exc),
                })
            await report(ws)
            await asyncio.sleep(6 * 60 * 60)

    async def trigger(ws, strength, duration, preset, label):
        strength = max(-100, min(100, as_int(strength)))
        if strength <= 0:
            return
        try:
            duration = max(0.0, min(300.0, float(duration)))
        except (TypeError, ValueError):
            duration = 0.0
        await ws.send(json.dumps({
            "op": "trigger",
            "action": "both",
            "delta_pct": strength,
            "strength_mode": "rollback",
            "duration_s": duration,
            "preset": str(preset),
            "channel": cfg["channel"],
            "label": label,
        }, ensure_ascii=False))
        if cfg["debug"]:
            await log(
                ws,
                "debug",
                "TRIGGER {0} | {1}% {2}s {3} ch={4}".format(
                    label, strength, duration, preset, cfg["channel"]
                ),
            )

    def player_enabled(player):
        return bool(cfg["p1_enabled"] if player == 1 else cfg["p2_enabled"])

    async def on_counts(ws, event):
        player = as_int(event.get("player"), 1)
        if player not in (1, 2):
            return
        if event.get("status") != "PLAYING":
            last_counts[player] = None
            return

        if not player_enabled(player):
            return

        previous = last_counts[player]
        last_counts[player] = event
        if previous is None:
            return

        track = as_int(event.get("track"))
        if track != as_int(previous.get("track")):
            return

        judgement_order = ("miss", "good", "great", "perfect", "critical")
        deltas = {}
        for judgement in judgement_order:
            current_value = as_int(event.get(judgement))
            previous_value = as_int(previous.get(judgement))
            if current_value < previous_value:
                return
            deltas[judgement] = current_value - previous_value

        for judgement in judgement_order:
            count = deltas[judgement]
            if count <= 0 or not cfg[judgement + "_enabled"]:
                continue
            strength = as_int(cfg[judgement + "_strength"])
            if cfg["stack_by_count"]:
                strength *= count
            label = "P{0} {1} x{2} T{3}".format(
                player, judgement.upper(), count, track
            )
            await trigger(
                ws,
                strength,
                cfg["judge_duration"],
                cfg["judge_preset"],
                label,
            )

    async def on_settle(ws, event):
        player = as_int(event.get("player"), 1)
        if player not in (1, 2):
            return
        last_counts[player] = None
        if not player_enabled(player):
            return
        miss = as_int(event.get("miss"))
        if not cfg["settle_enabled"]:
            return
        if cfg["settle_no_miss_only"] and miss != 0:
            return
        label = "P{0} RESULT {1:.4f}% M{2} T{3}".format(
            player,
            as_float(event.get("achievement")),
            miss,
            as_int(event.get("track")),
        )
        await trigger(
            ws,
            cfg["settle_strength"],
            cfg["settle_duration"],
            cfg["settle_preset"],
            label,
        )

    async def process_events(ws):
        while True:
            generation, event = await event_queue.get()
            if generation != source.generation:
                continue
            if "_connected" in event:
                last_counts[1] = None
                last_counts[2] = None
                restart_notice[0] = False
                stream_state.update({
                    "state": "ok",
                    "detail": "已连接 " + event["_connected"],
                    "hint": "已就绪；开始歌曲后会接收实时判定",
                })
                install_wakeup.set()
                await report(ws)
            elif "_error" in event:
                last_counts[1] = None
                last_counts[2] = None
                stream_state.update({
                    "state": "pending",
                    "detail": "尚未连接；正在重试（{0}）".format(event["_error"]),
                    "hint": "确认桥接已安装并启动游戏",
                })
                install_wakeup.set()
                await report(ws)
            elif event.get("event") == "settle":
                await on_settle(ws, event)
            elif event.get("event") == "state":
                if event.get("status") != "PLAYING":
                    last_counts[1] = None
                    last_counts[2] = None
            elif event.get("event") == "counts":
                await on_counts(ws, event)

    uri = "ws://{0}:{1}/ws/plugin?token={2}".format(host, port, token)
    async with websockets.connect(uri) as ws:
        await ws.send(json.dumps({
            "op": "hello",
            "token": token,
            "manifest": manifest,
        }, ensure_ascii=False))
        acknowledgement = json.loads(await ws.recv())
        if not acknowledgement.get("accepted"):
            raise RuntimeError(acknowledgement.get("reason", "hello rejected"))

        await report(ws)
        processor = asyncio.create_task(process_events(ws))
        installer = asyncio.create_task(installer_loop(ws))
        updater = asyncio.create_task(update_loop(ws))
        try:
            async for raw in ws:
                message = json.loads(raw)
                operation = message.get("op")
                if operation == "stop":
                    break
                if operation == "config":
                    data = message.get("data", {})
                    for key in cfg:
                        if key == "install_bridge_now" and key in data:
                            apply_install_confirmation(data[key])
                        elif key in data:
                            cfg[key] = data[key]
                    source.start(str(cfg["endpoint"]))
                    install_wakeup.set()
                    await report(ws)
                elif operation == "config_changed":
                    key = message.get("key")
                    if key in cfg:
                        if key == "install_bridge_now":
                            apply_install_confirmation(message.get("value"))
                        else:
                            cfg[key] = message.get("value")
                        if key == "endpoint":
                            source.start(str(cfg["endpoint"]))
                        elif key in (
                            "game_package",
                            "auto_detect_game",
                            "install_bridge_now",
                        ):
                            install_wakeup.set()
                        elif key in ("p1_enabled", "p2_enabled"):
                            last_counts[1] = None
                            last_counts[2] = None
                elif operation == "ping":
                    await ws.send(json.dumps({"op": "pong", "t": message.get("t")}))
        finally:
            source.stop()
            processor.cancel()
            installer.cancel()
            updater.cancel()
            try:
                await processor
            except asyncio.CancelledError:
                pass
            try:
                await installer
            except asyncio.CancelledError:
                pass
            try:
                await updater
            except asyncio.CancelledError:
                pass


if __name__ == "__main__":
    asyncio.run(main())
