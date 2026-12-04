from agents.loop_guard import LoopGuard


def test_code_repeat_detected():
    g = LoopGuard()
    assert not g.check("code", "print(1)")
    assert not g.check("code", "print(2)")
    assert g.check("code", "print(  1 )".replace("  ", " ").replace("( 1 )", "(1)"))
    assert g.reason


def test_code_whitespace_normalized():
    g = LoopGuard()
    g.check("code", "x = 1\n\ny = 2")
    assert g.check("code", "x = 1  y = 2")


def test_error_needs_window_identical():
    g = LoopGuard(window=3)
    assert not g.check("error", "KeyError: 'a'")
    assert not g.check("error", "KeyError: 'a'")
    assert g.check("error", "KeyError: 'a'")
    assert g.reason


def test_error_different_no_loop():
    g = LoopGuard()
    for t in ["a", "b", "a", "b"]:
        assert not g.check("critic", t)


def test_normalization_ignores_addresses_paths_lines():
    g = LoopGuard()
    g.check("error", 'File "/tmp/abc123/script.py", line 12 at 0xdeadbeef KeyError')
    g.check("error", 'File "/tmp/zzz999/script.py", line 40 at 0x1234 KeyError')
    assert g.check("error", 'File "/tmp/q/script.py", line 7 at 0xff KeyError')
