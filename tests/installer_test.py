import hashlib
import json
import pathlib
import sys
import tempfile


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin"))

from installer import ensure_bridge_installed, inspect_bridge_installation  # noqa: E402


def write_payload(plugin, version, content):
    payload = plugin / "payload"
    payload.mkdir(parents=True, exist_ok=True)
    dll = payload / "XiaoLanMaiBrdge.dll"
    dll.write_bytes(content)
    (payload / "XiaoLanMaiBrdge.ini").write_text(
        "Enabled=true\nPort=8891\nPublishIntervalMs=250\n", encoding="utf-8"
    )
    descriptor = {
        "plugin_version": version,
        "bridge_version": version,
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    (payload / "bridge.json").write_text(
        json.dumps(descriptor), encoding="utf-8"
    )


def main():
    with tempfile.TemporaryDirectory() as temporary:
        root = pathlib.Path(temporary)
        plugin = root / "plugin"
        package = root / "game" / "Package"
        (package / "Mods").mkdir(parents=True)
        (package / "MelonLoader").mkdir()
        (package / "Sinmai.exe").write_bytes(b"test executable")

        write_payload(plugin, "1.2.0", b"bridge version 1")
        (package / "Mods" / "MaiDGBridge.dll").write_bytes(b"legacy bridge")
        (package / "MaiDGBridge.ini").write_text(
            "Enabled=true\nPort=8891\nPublishIntervalMs=175\n", encoding="utf-8"
        )
        (package / "MaiDGBridge.dghub.json").write_text("{}", encoding="utf-8")
        legacy_inspection = inspect_bridge_installation(
            str(plugin), str(package), auto_detect=False, running_packages=[]
        )
        assert legacy_inspection["state"] == "warn", legacy_inspection
        assert legacy_inspection["needs_update"], legacy_inspection
        legacy_deferred = ensure_bridge_installed(
            str(plugin), str(package), auto_detect=False,
            running_packages=[str(package)],
        )
        assert legacy_deferred["state"] == "warn", legacy_deferred
        assert (package / "Mods" / "MaiDGBridge.dll").is_file()
        assert not (package / "Mods" / "XiaoLanMaiBrdge.dll").exists()

        first = ensure_bridge_installed(
            str(plugin), str(package), auto_detect=False, running_packages=[]
        )
        assert first["state"] == "ok", first
        assert first["installed"], first
        assert (package / "Mods" / "XiaoLanMaiBrdge.dll").read_bytes() == b"bridge version 1"
        assert (package / "XiaoLanMaiBrdge.ini").read_text(encoding="utf-8").endswith(
            "PublishIntervalMs=175\n"
        )
        assert (package / "XiaoLanMaiBrdge.dghub.json").is_file()
        assert not (package / "Mods" / "MaiDGBridge.dll").exists()
        assert not (package / "MaiDGBridge.ini").exists()
        assert not (package / "MaiDGBridge.dghub.json").exists()
        assert (
            pathlib.Path(first["backup"]) / "Mods" / "MaiDGBridge.dll"
        ).read_bytes() == b"legacy bridge"

        second = ensure_bridge_installed(
            str(plugin), str(package.parent), auto_detect=False, running_packages=[]
        )
        assert second["state"] == "ok", second
        assert not second["backup"], second
        current = inspect_bridge_installation(
            str(plugin), str(package), auto_detect=False, running_packages=[]
        )
        assert current["state"] == "ok", current
        assert not current["needs_update"], current

        (package / "Mods" / "MaiDGBridge.dll").write_bytes(b"late legacy bridge")
        conflict = ensure_bridge_installed(
            str(plugin), str(package), auto_detect=False, running_packages=[]
        )
        assert conflict["state"] == "ok", conflict
        assert not (package / "Mods" / "MaiDGBridge.dll").exists()
        assert (
            pathlib.Path(conflict["backup"]) / "Mods" / "MaiDGBridge.dll"
        ).read_bytes() == b"late legacy bridge"

        write_payload(plugin, "1.2.0", b"equivalent bridge build")
        equivalent = ensure_bridge_installed(
            str(plugin), str(package), auto_detect=False, running_packages=[]
        )
        assert equivalent["state"] == "ok", equivalent
        assert not equivalent["backup"], equivalent
        assert (package / "Mods" / "XiaoLanMaiBrdge.dll").read_bytes() == b"bridge version 1"

        write_payload(plugin, "1.2.1", b"bridge version 2")
        deferred = ensure_bridge_installed(
            str(plugin),
            str(package / "Sinmai.exe"),
            auto_detect=False,
            running_packages=[str(package)],
        )
        assert deferred["state"] == "warn", deferred
        assert not deferred["installed"], deferred
        assert (package / "Mods" / "XiaoLanMaiBrdge.dll").read_bytes() == b"bridge version 1"

        upgraded = ensure_bridge_installed(
            str(plugin), str(package), auto_detect=False, running_packages=[]
        )
        assert upgraded["state"] == "ok", upgraded
        assert pathlib.Path(upgraded["backup"]).is_dir(), upgraded
        assert (package / "Mods" / "XiaoLanMaiBrdge.dll").read_bytes() == b"bridge version 2"
        assert (
            pathlib.Path(upgraded["backup"]) / "Mods" / "XiaoLanMaiBrdge.dll"
        ).read_bytes() == b"bridge version 1"

        invalid = ensure_bridge_installed(
            str(plugin), str(root / "missing"), auto_detect=False, running_packages=[]
        )
        assert invalid["state"] == "fail", invalid

        other_package = root / "other-game" / "Package"
        (other_package / "Mods").mkdir(parents=True)
        (other_package / "MelonLoader").mkdir()
        (other_package / "Sinmai.exe").write_bytes(b"other executable")
        switched = ensure_bridge_installed(
            str(plugin),
            str(package),
            auto_detect=True,
            running_packages=[str(other_package)],
        )
        assert switched["state"] == "warn", switched
        assert switched["detected"], switched
        assert not switched["restart_required"], switched
        assert pathlib.Path(switched["package"]) == other_package, switched
        assert not (other_package / "Mods" / "XiaoLanMaiBrdge.dll").exists()
        switched_installed = ensure_bridge_installed(
            str(plugin), str(other_package), auto_detect=False, running_packages=[]
        )
        assert switched_installed["state"] == "ok", switched_installed
        assert (other_package / "Mods" / "XiaoLanMaiBrdge.dll").is_file()

        write_payload(plugin, "1.4.3", b"older bundled bridge")
        newer_dll = b"newer shared bridge"
        newer_destination = other_package / "Mods" / "XiaoLanMaiBrdge.dll"
        newer_destination.write_bytes(newer_dll)
        (other_package / "XiaoLanMaiBrdge.dghub.json").write_text(
            json.dumps({
                "plugin": "maimai_vrchat_osc_standalone",
                "bridge_version": "1.4.10",
                "dll_sha256": hashlib.sha256(newer_dll).hexdigest(),
            }),
            encoding="utf-8",
        )
        compatible_newer = ensure_bridge_installed(
            str(plugin),
            str(other_package),
            auto_detect=False,
            running_packages=[],
        )
        assert compatible_newer["state"] == "ok", compatible_newer
        assert "1.4.10" in compatible_newer["detail"], compatible_newer
        assert newer_destination.read_bytes() == newer_dll
        newer_inspection = inspect_bridge_installation(
            str(plugin), str(other_package), auto_detect=False, running_packages=[]
        )
        assert newer_inspection["state"] == "ok", newer_inspection
        assert newer_inspection["installed_version"] == "1.4.10", newer_inspection

        # A legacy file must not make an already compatible build replaceable.
        marker = other_package / "XiaoLanMaiBrdge.dghub.json"
        original_marker = marker.read_bytes()
        legacy = other_package / "Mods" / "MaiDGBridge.dll"
        legacy.write_bytes(b"old bridge")
        for running in ([str(other_package)], []):
            cleaned = ensure_bridge_installed(
                str(plugin), str(other_package), auto_detect=False, running_packages=running
            )
            assert (other_package / "Mods" / "XiaoLanMaiBrdge.dll").read_bytes() == newer_dll
            assert marker.read_bytes() == original_marker
            assert legacy.exists() == bool(running)
        assert cleaned["state"] == "ok"
        assert (pathlib.Path(cleaned["backup"]) / "Mods" / legacy.name).read_bytes() == b"old bridge"
        again = ensure_bridge_installed(
            str(plugin), str(other_package), auto_detect=False, running_packages=[]
        )
        assert again["state"] == "ok" and not again["backup"]

    print("installer ok: read-only detection, explicit install, no runtime writes, backup")


if __name__ == "__main__":
    main()
