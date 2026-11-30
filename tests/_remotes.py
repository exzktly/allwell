"""Adding a remote to an Analyze form the way the app does: the state's list of configured remotes, which the *Run on*
pop-up is a spec over (``analyze.form_controls.RUN_ON``). A test never adds an item to the pop-up itself."""

from __future__ import annotations


def add_remote(tab, name: str) -> None:
    """List *name* among the form's configured remotes and show it in *Run on* (as ``_reload_remotes_combo`` does)."""
    if name not in tab._form_state.remotes:
        tab._form_state.remotes.append(name)
    tab._form_binder.refresh()
