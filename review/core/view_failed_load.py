"""What is saved of a dataset whose load failed: only what the user set since.

A load that fails part way leaves a screen holding some of the dataset's saved view and, for the rest, defaults or the
previous dataset's choices. Saved as it stands, it would replace what the user had saved: a plate that counted fields of
view as its replicates would next open counting wells, and its n, error bars and p-values would differ. So the view is
taken as the failure leaves it (:func:`hold`), and a later save writes over the saved view only what differs from that
(:func:`only_what_was_set`).
"""

from __future__ import annotations

from core.safe import swallow

_ABSENT = object()


def hold(ctx) -> None:
    """Take the screen as the failed load leaves it. From here a save of the view writes only what changes after this."""
    # heavy: would load numpy, pandas, tifffile
    from review.core import view_state_controller as view_state

    dataset = ctx.state.dataset
    # Empty until the view has been taken: nothing is written while it is, so a view that cannot be taken costs no more
    # than the changes made to it.
    dataset.view_at_failed_load = {}
    if not dataset.view_restored:
        # Still the previous dataset's: its blocks waiting for their pages, and the wells it was saved with that this one
        # does not hold.
        view_state.forget_the_last_view(ctx)
    dataset.view_at_failed_load = view_state.snapshot(ctx)


def note_page_opened(ctx, name: str) -> None:
    """A page built after the failure shows its defaults: they are how it was left, not something the user set."""
    held = ctx.state.dataset.view_at_failed_load
    if not held or name in held["tabs"]:
        return
    with swallow(f"taking the {name} page as it opened"):
        # heavy: would load numpy, pandas, tifffile
        from review.core import view_state_controller as view_state

        block = view_state.snapshot(ctx)["tabs"].get(name)
        if block:
            held["tabs"][name] = block


def _set_since(saved, held, now):
    """*saved* with what differs between *held* and *now* written over it, key by key."""
    if now == held:
        return saved
    if not (isinstance(held, dict) and isinstance(now, dict)):
        return now
    out = dict(saved) if isinstance(saved, dict) else {}
    for key in dict.fromkeys([*held, *now]):
        value = _set_since(out.get(key, _ABSENT), held.get(key, _ABSENT), now.get(key, _ABSENT))
        if value is _ABSENT:
            out.pop(key, None)
        else:
            out[key] = value
    return out


def only_what_was_set(ctx, saved, now: dict) -> dict | None:
    """The view to write over *saved* after a failed load, given the screen's view *now*; ``None`` to write nothing."""
    held = ctx.state.dataset.view_at_failed_load
    if not held:
        return None
    # A page built since that nobody opened (``note_page_opened``) holds its defaults.
    now = {**now, "tabs": {name: block for name, block in now["tabs"].items() if name in held["tabs"]}}
    if now == held:
        return None
    before = saved if isinstance(saved, dict) else {}
    out = _set_since(before, held, now)
    if not before:
        out = {"schema_version": now["schema_version"], **out}
    return None if out == before else out
