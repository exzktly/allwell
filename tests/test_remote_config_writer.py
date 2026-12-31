"""Tests for services.remote_config.write_remote / delete_remote.

These are the v5.1.0 persistence helpers used by the "Manage Remotes"
GUI dialog. They share the surgical line-edit approach the existing
``update_bandwidth`` uses so comments and unrelated sections survive a
write — verified explicitly below.
"""

from __future__ import annotations

import contextlib
from types import SimpleNamespace

import pytest

from services.remote_config import (
    RemoteHost,
    alias_refusal,
    delete_remote,
    get_remote,
    left_out_remotes,
    load_remotes,
    update_bandwidth,
    write_remote,
)
from services.remote_transport import _rsync_ssh_transport
from services.run_spec import RunSpec, RunSpecError


def _make_host(name: str = "bigbox", **overrides) -> RemoteHost:
    base = dict(
        name=name,
        ssh_alias=name,
        remote_project_dir="~/allwell",
        remote_staging_dir="~/.allwell-staging",
        remote_python="~/miniforge3/envs/allwell/bin/python",
        cpu_only=False,
        extra_args=(),
        cache_budget_gb=200,
        measured_bandwidth_mbps=0.0,
    )
    base.update(overrides)
    return RemoteHost(**base)


# ── write_remote: brand-new section ────────────────────────────────────────


def test_write_remote_creates_file_when_missing(tmp_path):
    cfg = tmp_path / "remotes.toml"
    assert not cfg.exists()
    changed = write_remote(_make_host(), path=cfg)
    assert changed
    assert cfg.exists()
    reloaded = load_remotes(cfg)
    assert "bigbox" in reloaded
    assert reloaded["bigbox"].ssh_alias == "bigbox"


def test_write_remote_appends_to_existing_file(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "[remote.existing]\n"
        "ssh_alias = \"existing\"\n",
        encoding="utf-8",
    )
    write_remote(_make_host("newone"), path=cfg)
    reloaded = load_remotes(cfg)
    assert set(reloaded) == {"existing", "newone"}


def test_write_remote_preserves_surrounding_comments(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "# Top-of-file comment.\n"
        "[remote.keep]\n"
        "ssh_alias = \"keep\"\n"
        "# inline note on this host\n",
        encoding="utf-8",
    )
    write_remote(_make_host("added"), path=cfg)
    text = cfg.read_text(encoding="utf-8")
    assert "# Top-of-file comment." in text
    assert "# inline note on this host" in text
    assert "[remote.keep]" in text
    assert "[remote.added]" in text


# ── write_remote: replace in place ─────────────────────────────────────────


def test_write_remote_replaces_existing_section(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "[remote.host]\n"
        "ssh_alias = \"old-alias\"\n"
        "cpu_only = false\n",
        encoding="utf-8",
    )
    write_remote(_make_host("host", ssh_alias="new-alias", cpu_only=True), path=cfg)
    reloaded = load_remotes(cfg)
    assert reloaded["host"].ssh_alias == "new-alias"
    assert reloaded["host"].cpu_only is True


def test_write_remote_replace_leaves_other_sections_alone(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "[remote.a]\n"
        "ssh_alias = \"a\"\n"
        "cache_budget_gb = 99\n"
        "\n"
        "[remote.b]\n"
        "ssh_alias = \"b\"\n"
        "cache_budget_gb = 77\n",
        encoding="utf-8",
    )
    write_remote(_make_host("a", cache_budget_gb=42), path=cfg)
    reloaded = load_remotes(cfg)
    assert reloaded["a"].cache_budget_gb == 42
    # b untouched.
    assert reloaded["b"].cache_budget_gb == 77
    assert reloaded["b"].ssh_alias == "b"


def test_write_remote_returns_false_when_content_unchanged(tmp_path):
    cfg = tmp_path / "remotes.toml"
    host = _make_host("same")
    assert write_remote(host, path=cfg) is True
    # Second write of the identical block is a no-op.
    assert write_remote(host, path=cfg) is False


def test_write_remote_extra_args_round_trip(tmp_path):
    cfg = tmp_path / "remotes.toml"
    write_remote(
        _make_host("withargs", extra_args=("--workers", "16", "--force")),
        path=cfg,
    )
    reloaded = load_remotes(cfg)
    assert reloaded["withargs"].extra_args == ("--workers", "16", "--force")


def test_write_remote_ssh_key_path_round_trip(tmp_path):
    """v5.2.1: the wizard's recorded key path must survive a write
    cycle, and an empty path must NOT emit an empty ssh_key_path
    line to keep the common-case block tidy."""
    cfg = tmp_path / "remotes.toml"

    # With a key.
    write_remote(
        _make_host("keyed", ssh_key_path="~/.ssh/allwell_keyed"),
        path=cfg,
    )
    reloaded = load_remotes(cfg)
    assert reloaded["keyed"].ssh_key_path == "~/.ssh/allwell_keyed"
    assert "ssh_key_path" in cfg.read_text(encoding="utf-8")

    # Replace with empty — block stays valid but ssh_key_path line
    # disappears (terser, no empty-string noise).
    write_remote(_make_host("keyed", ssh_key_path=""), path=cfg)
    text = cfg.read_text(encoding="utf-8")
    assert "ssh_key_path" not in text
    reloaded = load_remotes(cfg)
    assert reloaded["keyed"].ssh_key_path == ""


def test_write_remote_compute_launcher_round_trip(tmp_path):
    """The scheduler command (compute_launcher) must survive a write
    cycle, default to empty when absent, and — like ssh_key_path — NOT
    emit an empty line in the common (run-on-host) case."""
    cfg = tmp_path / "remotes.toml"

    launcher = "srun --partition=gpu --gres=gpu:1 --time=4:00:00"
    write_remote(_make_host("cluster", compute_launcher=launcher), path=cfg)
    reloaded = load_remotes(cfg)
    assert reloaded["cluster"].compute_launcher == launcher
    assert "compute_launcher" in cfg.read_text(encoding="utf-8")

    # Switch back to running on the host itself — the line disappears.
    write_remote(_make_host("cluster", compute_launcher=""), path=cfg)
    text = cfg.read_text(encoding="utf-8")
    assert "compute_launcher" not in text
    reloaded = load_remotes(cfg)
    assert reloaded["cluster"].compute_launcher == ""


def test_write_remote_jupyterhub_config_path_round_trip(tmp_path):
    """jupyterhub_config_path survives a write cycle and is omitted from the
    block when empty (like ssh_key_path / compute_launcher)."""
    cfg = tmp_path / "remotes.toml"

    write_remote(
        _make_host("cluster", jupyterhub_config_path="/opt/jh/jupyterhub_config.py"),
        path=cfg,
    )
    reloaded = load_remotes(cfg)
    assert reloaded["cluster"].jupyterhub_config_path == "/opt/jh/jupyterhub_config.py"
    assert "jupyterhub_config_path" in cfg.read_text(encoding="utf-8")

    write_remote(_make_host("cluster", jupyterhub_config_path=""), path=cfg)
    text = cfg.read_text(encoding="utf-8")
    assert "jupyterhub_config_path" not in text
    assert load_remotes(cfg)["cluster"].jupyterhub_config_path == ""


def test_write_remote_queue_wait_timeout_round_trip(tmp_path):
    """queue_wait_timeout_min survives a write cycle and defaults to 30 when
    a pre-existing block omits it."""
    cfg = tmp_path / "remotes.toml"
    write_remote(_make_host("cluster", queue_wait_timeout_min=120), path=cfg)
    assert load_remotes(cfg)["cluster"].queue_wait_timeout_min == 120
    assert "queue_wait_timeout_min = 120" in cfg.read_text(encoding="utf-8")

    legacy = tmp_path / "legacy.toml"
    legacy.write_text("[remote.old]\nssh_alias = \"old\"\n", encoding="utf-8")
    assert load_remotes(legacy)["old"].queue_wait_timeout_min == 30


def test_granted_node_settings_round_trip_and_are_written_only_when_changed(tmp_path):
    """granted_time_limit_h (24) and granted_idle_release_min (30) survive a write cycle at values that differ
    from the defaults, a block that omits them loads the defaults, and a host left at the defaults writes neither
    key (so a file stays as tidy as before the settings existed)."""
    cfg = tmp_path / "remotes.toml"
    write_remote(_make_host("cluster", granted_time_limit_h=48, granted_idle_release_min=0), path=cfg)
    loaded = load_remotes(cfg)["cluster"]
    assert (loaded.granted_time_limit_h, loaded.granted_idle_release_min) == (48, 0)
    text = cfg.read_text(encoding="utf-8")
    assert "granted_time_limit_h = 48" in text and "granted_idle_release_min = 0" in text

    plain = tmp_path / "plain.toml"
    write_remote(_make_host("plain"), path=plain)
    assert "granted_" not in plain.read_text(encoding="utf-8")
    loaded = load_remotes(plain)["plain"]
    assert (loaded.granted_time_limit_h, loaded.granted_idle_release_min) == (24, 30)

    # One changed, one default: only the changed key is written.
    one = tmp_path / "one.toml"
    write_remote(_make_host("one", granted_idle_release_min=5), path=one)
    text = one.read_text(encoding="utf-8")
    assert "granted_idle_release_min = 5" in text and "granted_time_limit_h" not in text


@pytest.mark.parametrize("written, expected", [
    ("granted_time_limit_h = 0", 1),          # below the form's range: clamped up, not 0 hours
    ("granted_time_limit_h = 100000", 720),   # above it: clamped down
    ("granted_time_limit_h = \"soon\"", 24),  # not a number: the default
    ("granted_time_limit_h = true", 24),      # a bool is not 1 hour
])
def test_a_hand_edited_granted_time_limit_is_clamped_on_load(tmp_path, written, expected):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(f'[remote.old]\nssh_alias = "old"\n{written}\n', encoding="utf-8")
    assert load_remotes(cfg)["old"].granted_time_limit_h == expected


def test_a_hand_edited_granted_idle_release_is_clamped_on_load(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote.old]\nssh_alias = "old"\ngranted_idle_release_min = -5\n', encoding="utf-8")
    assert load_remotes(cfg)["old"].granted_idle_release_min == 0
    cfg.write_text('[remote.old]\nssh_alias = "old"\ngranted_idle_release_min = 999999\n', encoding="utf-8")
    assert load_remotes(cfg)["old"].granted_idle_release_min == 1440


def test_compute_launcher_defaults_empty_when_absent(tmp_path):
    """A pre-existing block with no compute_launcher key loads with the
    field defaulted to '' (runs on the SSH host, legacy behaviour)."""
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "[remote.legacy]\n"
        'ssh_alias = "legacy"\n',
        encoding="utf-8",
    )
    reloaded = load_remotes(cfg)
    assert reloaded["legacy"].compute_launcher == ""


def test_write_remote_windows_path_with_backslashes(tmp_path):
    """A Windows-style ssh_key_path with backslashes must be escaped
    so the TOML parser doesn't read ``\\U`` (from ``\\Users``) as the
    start of a ``\\Uxxxxxxxx`` Unicode escape and reject the file with
    ``invalid hex value``. The path must also round-trip verbatim."""
    cfg = tmp_path / "remotes.toml"
    win_path = r"C:\Users\me\.ssh\allwell_bigbox"
    write_remote(
        _make_host("bigbox", ssh_key_path=win_path),
        path=cfg,
    )
    # Round-trip via the real loader — this would raise
    # tomli.TOMLDecodeError under the pre-fix formatter.
    reloaded = load_remotes(cfg)
    assert reloaded["bigbox"].ssh_key_path == win_path
    # The on-disk representation must escape the backslashes.
    raw = cfg.read_text(encoding="utf-8")
    assert r"C:\\Users\\me\\.ssh\\allwell_bigbox" in raw


# ── delete_remote ──────────────────────────────────────────────────────────


def test_delete_remote_removes_the_section(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "[remote.gone]\n"
        "ssh_alias = \"gone\"\n"
        "cpu_only = true\n",
        encoding="utf-8",
    )
    assert delete_remote("gone", path=cfg) is True
    reloaded = load_remotes(cfg)
    assert reloaded == {}


def test_delete_remote_leaves_other_sections_alone(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(
        "# keep this comment\n"
        "[remote.a]\n"
        "ssh_alias = \"a\"\n"
        "\n"
        "[remote.b]\n"
        "ssh_alias = \"b\"\n"
        "cache_budget_gb = 77\n",
        encoding="utf-8",
    )
    delete_remote("a", path=cfg)
    text = cfg.read_text(encoding="utf-8")
    assert "[remote.a]" not in text
    assert "# keep this comment" in text
    reloaded = load_remotes(cfg)
    assert set(reloaded) == {"b"}
    assert reloaded["b"].cache_budget_gb == 77


def test_delete_remote_unknown_is_silent_noop(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text("[remote.x]\nssh_alias = \"x\"\n", encoding="utf-8")
    before = cfg.read_text(encoding="utf-8")
    assert delete_remote("nonexistent", path=cfg) is False
    assert cfg.read_text(encoding="utf-8") == before


def test_delete_remote_missing_file_is_silent(tmp_path):
    assert delete_remote("ghost", path=tmp_path / "nope.toml") is False


# ── update_bandwidth still works after the refactor ────────────────────────


def test_update_bandwidth_still_round_trips(tmp_path):
    cfg = tmp_path / "remotes.toml"
    write_remote(_make_host("bw", measured_bandwidth_mbps=10.0), path=cfg)
    update_bandwidth("bw", 99.5, path=cfg)
    reloaded = load_remotes(cfg)
    assert reloaded["bw"].measured_bandwidth_mbps == pytest.approx(99.5)


# ── interaction with get_remote ────────────────────────────────────────────


def test_write_then_get_remote_round_trip(tmp_path):
    cfg = tmp_path / "remotes.toml"
    write_remote(
        _make_host("rt", remote_project_dir="~/custom"),
        path=cfg,
    )
    host = get_remote("rt", path=cfg)
    assert host is not None
    assert host.remote_project_dir == "~/custom"


# ── every writer replaces the file atomically (tracker S10) ────────────────

@pytest.mark.parametrize("write", [
    lambda p: update_bandwidth("bigbox", 123.4, path=p),
    lambda p: write_remote(_make_host("bigbox", cache_budget_gb=7), path=p),
    lambda p: delete_remote("bigbox", path=p),
], ids=["update_bandwidth", "write_remote", "delete_remote"])
def test_a_write_cut_short_leaves_the_file_whole(tmp_path, monkeypatch, write):
    """``update_bandwidth`` rewrote ``remotes.toml`` in place after every
    upload; a write cut short (a full disk, the app quitting) left a truncated
    file and every configured host gone. Each writer now stages a copy and
    replaces the file with it, so a failure at that last step leaves the old
    file byte for byte."""
    import os

    cfg = tmp_path / "remotes.toml"
    write_remote(_make_host("bigbox"), path=cfg)
    write_remote(_make_host("other"), path=cfg)
    before = cfg.read_bytes()

    def no_space(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", no_space)
    # write_remote / delete_remote raise it; update_bandwidth logs it.
    with contextlib.suppress(OSError):
        write(cfg)
    assert cfg.read_bytes() == before
    assert not [p.name for p in tmp_path.iterdir() if p.name != "remotes.toml"]


# ── an ssh_alias that ssh would read as an option ──────────────────────────


@pytest.mark.parametrize("alias", ["-oX", "  -oProxyCommand=touch pwned", "lab@-oX"])
def test_write_remote_refuses_an_option_for_an_alias_and_leaves_the_file_alone(tmp_path, alias):
    cfg = tmp_path / "remotes.toml"
    write_remote(_make_host("good"), path=cfg)
    before = cfg.read_bytes()
    for name in ("good", "new"):
        with pytest.raises(ValueError, match="must not start with '-'"):
            write_remote(_make_host(name, ssh_alias=alias), path=cfg)
    assert cfg.read_bytes() == before


def test_one_refused_alias_in_the_file_does_not_take_the_other_hosts_with_it(tmp_path, caplog):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote.bad]\nssh_alias = "-oX"\n\n[remote.good]\nssh_alias = "user@big-box"\n', encoding="utf-8")
    assert {name: host.ssh_alias for name, host in load_remotes(cfg).items()} == {"good": "user@big-box"}
    assert "'remote.bad' is left out: 'ssh_alias' must not start with '-'" in caplog.text


LEFT_OUT = '[remote.bad]\nssh_alias = "-oX"\nremote_staging_dir = "/lab/x"\n'
KEPT = '[remote.good]\nssh_alias = "user@big-box"\n'
WHY = "'ssh_alias' must not start with '-' (ssh would read it as an option)."


@pytest.mark.parametrize("text", [LEFT_OUT + "\n" + KEPT, KEPT + "\n" + LEFT_OUT])
def test_an_entry_left_out_is_named_and_never_replaced(tmp_path, text):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(text, encoding="utf-8")
    assert left_out_remotes(cfg) == {"bad": WHY}
    said = f"'remote.bad' is in {cfg} but is left out: {WHY} Correct or delete that entry there."
    with pytest.raises(ValueError) as exc:
        write_remote(_make_host("bad"), path=cfg)
    assert str(exc.value) == said
    with pytest.raises(ValueError) as exc:
        get_remote("bad", cfg)
    assert str(exc.value) == said
    assert cfg.read_text(encoding="utf-8") == text
    assert get_remote("nowhere", cfg) is None and get_remote("good", cfg).ssh_alias == "user@big-box"
    assert write_remote(_make_host("good"), path=cfg) and write_remote(_make_host("new"), path=cfg)
    assert LEFT_OUT.strip() in cfg.read_text(encoding="utf-8"), "saving another server lost the entry"


def test_nothing_is_left_out_of_a_missing_file_or_a_healthy_one(tmp_path):
    cfg = tmp_path / "remotes.toml"
    assert left_out_remotes(cfg) == {}
    cfg.write_text(KEPT + '\n[remote.dashes]\nssh_alias = "my-user@my-host-"\n', encoding="utf-8")
    assert left_out_remotes(cfg) == {} and sorted(load_remotes(cfg)) == ["dashes", "good"]


def test_a_saved_job_naming_an_entry_left_out_says_so(tmp_path, monkeypatch):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(LEFT_OUT, encoding="utf-8")
    monkeypatch.setenv("ALLWELL_REMOTES", str(cfg))
    with pytest.raises(RunSpecError) as exc:
        RunSpec.resolve_remote(SimpleNamespace(remote_name="bad"))
    assert str(exc.value) == (f"Could not load remote 'bad': 'remote.bad' is in {cfg} but is left out: {WHY} "
                              "Correct or delete that entry there.")


@pytest.mark.parametrize("alias", ["-oX", "lab@-oX"])
def test_no_ssh_or_rsync_command_is_built_for_an_option(alias):
    host = _make_host("box", ssh_alias=alias)
    for build in (host.ssh_argv, lambda: _rsync_ssh_transport(host)):
        with pytest.raises(OSError, match="must not start with '-'"):
            build()
    assert _make_host("box", ssh_alias="lab@my-host").ssh_argv()[-1] == "lab@my-host"


@pytest.mark.parametrize("alias, refused", [("a@b@-oX", True), ("a@-b@host", False)])
def test_the_host_is_what_follows_the_last_at_sign(alias, refused):
    assert bool(alias_refusal(alias)) is refused


_ONE_NAME = "'ssh_alias' must name a host, and a user before the '@' when it has one."
_NO_SPACE = "'ssh_alias' must not contain a space, a tab or a line break."


@pytest.mark.parametrize("alias, why", [
    ("a b", _NO_SPACE), ("user@ -x", _NO_SPACE), ("a\n-oX", _NO_SPACE), ("a\tb", _NO_SPACE), ("a\u00a0b", _NO_SPACE),
    ("a\x00b", "'ssh_alias' must not contain an invisible character (U+0000)."),
    ("a\x07b", "'ssh_alias' must not contain an invisible character (U+0007)."),
    ("\u200bhost", "'ssh_alias' must not contain an invisible character (U+200B)."),
    ("\ufeffhost", "'ssh_alias' must not contain an invisible character (U+FEFF)."),
    ("user@", _ONE_NAME), ("@host", _ONE_NAME), ("@", _ONE_NAME), ("ssh://", _ONE_NAME), ("ssh://@host", _ONE_NAME),
    ("ssh://-oProxyCommand=x", "The host in 'ssh_alias' must not start with '-' (ssh would read it as an option)."),
])
def test_an_alias_no_host_can_have_is_refused(alias, why):
    assert alias_refusal(alias) == why


@pytest.mark.parametrize("alias", [
    "host", "lab@my-host", "user@big-box", "my-user@my-host-", "[fe80::1]", "user@[::1]", "host.example.org", "my_host.2",
    "a@b@host", "a+b@host", "ssh://u@h:22", "u@h%eth0", " host ", "",
])
def test_an_alias_ssh_takes_is_not_refused(alias):
    """A blank one is refused as missing where an entry is read, not here."""
    assert alias_refusal(alias) == ""


_ANNOTATED = """# my servers

[remote.good1]   # the lab's
ssh_alias = "one"
extra_args = [
  "--a",
  ["b"],
]

# note about bad
# and a second line

[remote."bad"]
ssh_alias = "-x"  # kept

# note about good2
[remote."good2"]
ssh_alias = "two"
# a closing note
"""


def _head_and_tail(text: str, start: str, stop: str) -> tuple[str, str]:
    return text[:text.index(start)], text[text.index(stop):] if stop else ""


@pytest.mark.parametrize("name, start, stop", [
    ("good1", "[remote.good1]", "\n# note about bad"), ("good2", '[remote."good2"]', "# a closing note"),
])
def test_a_save_changes_nothing_but_the_entry(tmp_path, name, start, stop):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(_ANNOTATED.replace('  ["b"],\n', ""), encoding="utf-8")
    before, after = _head_and_tail(cfg.read_text(encoding="utf-8"), start, stop)
    host = _make_host(name, ssh_alias="new")
    write_remote(host, cfg)
    saved = cfg.read_text(encoding="utf-8")
    assert saved.startswith(before + f"[remote.{name}]\nssh_alias = \"new\"\n") and saved.endswith(after)
    assert saved.count("[remote.") == 3 and saved.count("#") == _ANNOTATED.count("#") - (name == "good1")
    assert load_remotes(cfg)[name].ssh_alias == "new"
    assert write_remote(host, cfg) is False


@pytest.mark.parametrize("name, left", [
    ("good1", _ANNOTATED[:_ANNOTATED.index("[remote.good1]")] + _ANNOTATED[_ANNOTATED.index("# note about bad"):]),
    ("bad", _ANNOTATED[:_ANNOTATED.index('[remote."bad"]')] + _ANNOTATED[_ANNOTATED.index("# note about good2"):]),
    ("good2", _ANNOTATED[:_ANNOTATED.index('[remote."good2"]')] + "# a closing note\n"),
])
def test_a_delete_takes_the_entry_and_leaves_the_note_above_the_next(tmp_path, name, left):
    """The note above the deleted entry itself stays too."""
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(_ANNOTATED, encoding="utf-8")
    assert delete_remote(name, cfg) is True
    assert cfg.read_text(encoding="utf-8") == left


def test_a_line_of_a_list_is_not_the_next_entry(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote.a]\nssh_alias = "a"\nx = [\n["b"]\n]\n\n[remote.c]\nssh_alias = "c"\n', encoding="utf-8")
    assert delete_remote("a", cfg) is True
    assert cfg.read_text(encoding="utf-8") == '[remote.c]\nssh_alias = "c"\n'


@pytest.mark.parametrize("name, was, now", [
    ("good1", '  ["b"],\n]\n', '  ["b"],\n]\nmeasured_bandwidth_mbps = 12.50\n'),
    ("good2", 'ssh_alias = "two"\n', 'ssh_alias = "two"\nmeasured_bandwidth_mbps = 12.50\n'),
])
def test_a_measured_bandwidth_goes_into_its_entry_and_changes_no_other_line(tmp_path, name, was, now):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(_ANNOTATED, encoding="utf-8")
    update_bandwidth(name, 12.5, cfg)
    assert cfg.read_text(encoding="utf-8") == _ANNOTATED.replace(was, now)
    update_bandwidth(name, 7, cfg)
    assert cfg.read_text(encoding="utf-8") == _ANNOTATED.replace(was, now.replace("12.50", "7.00"))


def test_a_measured_bandwidth_after_a_last_line_without_a_line_break(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote.a]\nssh_alias = "a"', encoding="utf-8")
    update_bandwidth("a", 3, cfg)
    assert cfg.read_text(encoding="utf-8") == '[remote.a]\nssh_alias = "a"\nmeasured_bandwidth_mbps = 3.00\n'


def test_an_entry_of_a_file_that_is_not_toml_can_still_be_deleted(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote.a]\nssh_alias = a\n[remote.b]\nssh_alias = "b"\n', encoding="utf-8")
    assert delete_remote("a", cfg) is True
    assert list(load_remotes(cfg)) == ["b"]


def test_a_name_that_needs_quotes_is_saved_with_them_and_once(tmp_path):
    cfg = tmp_path / "remotes.toml"
    for alias in ("one", "two"):
        write_remote(_make_host("lab box.2", ssh_alias=alias), cfg)
    assert {n: h.ssh_alias for n, h in load_remotes(cfg).items()} == {"lab box.2": "two"}
    assert cfg.read_text(encoding="utf-8").count('[remote."lab box.2"]') == 1


def test_a_save_into_a_file_that_is_not_toml_names_the_file_and_leaves_it(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text("[remote.x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Cannot parse .*remotes.toml"):
        write_remote(_make_host("box"), path=cfg)
    assert cfg.read_text(encoding="utf-8") == "[remote.x\n"


def test_a_malformed_entry_does_not_stop_the_left_out_ones_being_named(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text("[remote]\nloose = 1\n\n[remote.number]\nssh_alias = 5\n\n" + LEFT_OUT, encoding="utf-8")
    assert left_out_remotes(cfg) == {"bad": WHY}


@pytest.mark.parametrize("text", [
    '[remote]\nbigbox = { ssh_alias = "bigbox" }  # keep\n',
    '[remote]\nbigbox.ssh_alias = "bigbox"\n',
    'remote = { other = { ssh_alias = "other" } }\n',
], ids=["inline-entry", "dotted-keys", "inline-remote-table"])
def test_a_save_that_would_leave_a_file_that_does_not_parse_is_refused(tmp_path, text):
    """Such an entry has no ``[remote.bigbox]`` header to replace, so a second table was appended."""
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError) as said:
        write_remote(_make_host(remote_python="/other/python"), path=cfg)
    assert str(said.value) == (
        f"'remote.bigbox' cannot be saved: {cfg} writes its remote entries in a form that a [remote.<name>] section "
        "cannot be added to (an inline table, or dotted keys). Write each entry there as a [remote.<name>] section.")
    assert cfg.read_text(encoding="utf-8") == text


def test_a_new_host_is_still_added_beside_an_inline_entry(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote]\nold = { ssh_alias = "old" }\n', encoding="utf-8")
    assert write_remote(_make_host("newbox"), path=cfg)
    assert set(load_remotes(cfg)) == {"old", "newbox"}


# ── delete_remote: an entry with no section of its own ─────────────────────

NO_SECTION = {
    "inline table": 'remote = { bigbox = { ssh_alias = "bigbox" }, good = { ssh_alias = "g" } }\n',
    "inline under [remote]": '[remote]\nbigbox = { ssh_alias = "bigbox" }\n',
    "dotted keys": 'remote.bigbox.ssh_alias = "bigbox"\n',
    "dotted under [remote]": '[remote]\nbigbox.ssh_alias = "bigbox"\n',
}


@pytest.mark.parametrize("text", NO_SECTION.values(), ids=NO_SECTION.keys())
def test_delete_says_it_cannot_remove_an_entry_with_no_section(tmp_path, text):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(text, encoding="utf-8")
    assert "bigbox" in load_remotes(cfg)
    with pytest.raises(ValueError) as said:
        delete_remote("bigbox", path=cfg)
    assert str(said.value) == (
        f"'remote.bigbox' cannot be deleted: {cfg} writes it in a form that has no [remote.<name>] section to remove "
        "(an inline table, or dotted keys). Delete it in that file, or write each entry there as a [remote.<name>] "
        "section.")
    assert cfg.read_text(encoding="utf-8") == text
    assert delete_remote("nowhere", path=cfg) is False


def test_delete_of_a_file_that_is_not_toml_and_has_no_such_section_says_so(tmp_path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text("remote = {", encoding="utf-8")
    with pytest.raises(ValueError, match="^Cannot parse "):
        delete_remote("bigbox", path=cfg)


# ── a '~user' staging or code folder ───────────────────────────────────────

def _folder_refused(key, path):
    return (f"'{key}' cannot be '{path}': '~' followed by a user name is not expanded. Write it as '~/…' (in your own "
            "home folder) or as an absolute path.")


@pytest.mark.parametrize("key, path", [("remote_project_dir", "~bo/allwell"), ("remote_staging_dir", "~bo"),
                                       ("remote_staging_dir", "~$USER/s")])
def test_a_tilde_user_folder_leaves_that_entry_out_and_no_other(tmp_path, key, path):
    cfg = tmp_path / "remotes.toml"
    text = f'[remote.bad]\nssh_alias = "b"\n{key} = "{path}"\n\n' + KEPT
    cfg.write_text(text, encoding="utf-8")
    assert sorted(load_remotes(cfg)) == ["good"]
    why = _folder_refused(key, path)
    assert left_out_remotes(cfg) == {"bad": why}
    for call in (lambda: get_remote("bad", cfg), lambda: write_remote(_make_host("bad"), path=cfg)):
        with pytest.raises(OSError) as said:
            call()
        assert str(said.value) == f"'remote.bad' is in {cfg} but is left out: {why} Correct or delete that entry there."
    assert cfg.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("path", ["~", "~/runs", "/home/bo/runs", "runs/~bo", ""])
def test_the_folders_that_work_are_kept(tmp_path, path):
    cfg = tmp_path / "remotes.toml"
    cfg.write_text(f'[remote.a]\nssh_alias = "b"\nremote_project_dir = "{path}"\nremote_staging_dir = "{path}"\n',
                   encoding="utf-8")
    assert load_remotes(cfg)["a"].remote_staging_dir == path and left_out_remotes(cfg) == {}


def test_bootstrap_refuses_a_saved_entry_left_out_for_its_folder(tmp_path, monkeypatch):
    from services.remote_bootstrap import _refused_target

    cfg = tmp_path / "remotes.toml"
    cfg.write_text('[remote.box]\nssh_alias = "box"\nremote_staging_dir = "~bo/s"\n', encoding="utf-8")
    monkeypatch.setenv("ALLWELL_REMOTES", str(cfg))
    assert _refused_target("box") == (f"'remote.box' is in {cfg} but is left out: "
                                      f"{_folder_refused('remote_staging_dir', '~bo/s')} Correct or delete that entry "
                                      "there.")
