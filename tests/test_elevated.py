#!/usr/bin/env python3
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("adjutant_server", ROOT / "server.py")
mod = importlib.util.module_from_spec(spec)
sys.modules["adjutant_server"] = mod
spec.loader.exec_module(mod)


def test_parse_elevated_flag():
    args = mod.parse_args(["--elevated"])
    assert args.elevated is True
    args = mod.parse_args([])
    assert args.elevated is False


def test_relaunch_argv_inserts_flag():
    assert mod.relaunch_argv(["--web"])[0] == "--elevated"
    assert "--elevated" in mod.relaunch_argv(["--elevated", "--tui"])
    assert mod.relaunch_argv(["--elevated", "--tui"]).count("--elevated") == 1


def test_quote_win_arg():
    assert mod.quote_win_arg("plain") == "plain"
    assert mod.quote_win_arg(r"C:\Program Files\py.exe").startswith('"')
    assert '\\"' in mod.quote_win_arg('say "hi"')


def test_should_relaunch_and_replace():
    assert mod.should_relaunch_elevated(True, False) is True
    assert mod.should_relaunch_elevated(True, True) is False
    assert mod.should_relaunch_elevated(False, False) is False
    assert mod.should_relaunch_elevated(False, True) is False
    assert mod.should_replace_server(True, False) is True
    assert mod.should_replace_server(True, True) is False
    assert mod.should_replace_server(False, False) is False


def test_is_elevated_bool():
    assert mod.is_elevated() in (True, False)


if __name__ == "__main__":
    for fn in [
        test_parse_elevated_flag,
        test_relaunch_argv_inserts_flag,
        test_quote_win_arg,
        test_should_relaunch_and_replace,
        test_is_elevated_bool,
    ]:
        fn()
        print("ok", fn.__name__)
    print("all passed")
