"""``list_connections`` through an agent (``analyze/agent_connections.py``), against the file Manage Remotes reads."""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

import allwell_agent
from agent.protocol import CHANGES_SOMETHING, REFUSED, encode_request
from analyze import dialog_controls as dc
from analyze.connection_profiles import cache_key, matching_profile, read_profiles
from core import app_settings
from services.remote_config import RemoteHost, load_remotes, write_remote

SECRETS = ("hunter2-password", "tok-9f8e7d", "PRIVATE-KEY-BYTES")

SCHEDULED = RemoteHost(
    name="hpc", ssh_alias="me@hpc", ssh_key_path="", compute_launcher="srun -p gpu --mem=64G", exclusive_node=True,
    jupyterhub_config_path="/etc/jh.py", queue_wait_timeout_min=45, keep_node=False, granted_time_limit_h=8,
    granted_idle_release_min=0, cache_budget_gb=50, extra_args=("--workers", "4"), cpu_only=True,
    remote_project_dir="~/proj", remote_staging_dir="~/stage", remote_scratch_dir="/scratch/$USER",
    remote_python="~/env/bin/python")
PLAIN = RemoteHost(name="box", ssh_alias="box")


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "remotes.toml"
    monkeypatch.setenv("ALLWELL_REMOTES", str(path))
    return path


def reply() -> dict:
    """One request line through the worker's dispatch."""
    worker = allwell_agent.Worker(build=lambda: SimpleNamespace())
    methods = allwell_agent.available_methods()
    return json.loads(allwell_agent.answer(worker, methods, encode_request(1, "list_connections", {})))


def two(store) -> None:
    key = store.parent / "id_key"
    key.write_text(SECRETS[2])
    write_remote(dataclasses.replace(SCHEDULED, ssh_key_path=str(key)), store)
    write_remote(PLAIN, store)


def test_every_form_field_of_each_connection_in_the_files_order(store, qapp):
    two(store)
    app_settings.app_settings().setValue(cache_key("hpc"), json.dumps([["Small", "srun -p cpu"], ["GPU", "srun -p gpu --mem=64G "]]))
    said = reply()["result"]["connections"]
    assert [c["name"] for c in said] == ["hpc", "box"]
    assert said[0] == {
        "name": "hpc", "ssh_alias": "me@hpc", "ssh_key_path": str(store.parent / "id_key"), "compute_loc": "scheduled",
        "compute_launcher": "srun -p gpu --mem=64G", "profile": "GPU", "exclusive_node": True,
        "jupyterhub_config_path": "/etc/jh.py", "queue_wait_timeout_min": 45, "keep_node": False,
        "granted_time_limit_h": 8, "granted_idle_release_min": 0, "cache_budget_gb": 50, "extra_args": ["--workers", "4"],
        "cpu_only": True, "remote_project_dir": "~/proj", "remote_staging_dir": "~/stage",
        "remote_scratch_dir": "/scratch/$USER", "remote_python": "~/env/bin/python"}
    assert (said[1]["compute_loc"], said[1]["compute_launcher"], said[1]["profile"]) == ("local", "", None)
    assert said[1]["remote_python"] == PLAIN.remote_python and said[1]["keep_node"] is True


def test_the_answer_names_each_field_of_the_form(store):
    two(store)
    names = {f for f, _attr, _how in dc.FORM_FIELDS} | {"keep_node"}
    assert set(reply()["result"]["connections"][0]) == names | {"profile"}


def test_no_secret_in_the_file_or_the_key_is_answered(store):
    two(store)
    text = store.read_text().replace(
        "[remote.hpc]\n", f'# password: {SECRETS[0]}\n[remote.hpc]\npassword = "{SECRETS[0]}"\ntoken = "{SECRETS[1]}"\n')
    store.write_text(text)
    assert load_remotes(store)["hpc"].ssh_key_path
    said = json.dumps(reply())
    assert "hpc" in said
    assert [s for s in SECRETS if s in said] == []


def test_an_empty_store_answers_no_connections(store):
    assert reply()["result"] == {"connections": []}


def test_a_file_that_cannot_be_read_is_refused_with_why(store):
    store.write_text("[remote.hpc\n")
    error = reply()["error"]
    assert error["kind"] == REFUSED and "could not be read" in error["message"]


def test_listing_changes_nothing():
    assert "list_connections" not in CHANGES_SOMETHING


def test_a_profile_is_matched_on_the_whole_command_and_never_on_an_empty_one():
    listed = [("A", "srun -p a"), ("B", " srun -p b ")]
    assert matching_profile(listed, "srun -p b") == 1
    assert matching_profile(listed, "srun -p") is None
    assert matching_profile([("Nothing", "")], "") is None


class Settings:
    def __init__(self, value):
        self._value = value

    def value(self, key):
        return self._value if key == "remote_profiles/hpc" else None


@pytest.mark.parametrize("stored", [None, "", "not json", "[[1]]", "7"])
def test_profiles_that_were_never_fetched_or_are_garbled_are_none(stored):
    assert read_profiles(Settings(stored), "hpc") == []


def test_profiles_are_read_under_the_connections_own_name():
    stored = Settings('[["GPU", "srun -p gpu"]]')
    assert read_profiles(stored, "hpc") == [("GPU", "srun -p gpu")]
    assert read_profiles(stored, "box") == [] and read_profiles(stored, "") == []
