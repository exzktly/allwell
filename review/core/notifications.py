"""User-facing notification services extracted from ``ReviewApp`` (A5).

``NotificationService`` bundles the two window-shell notification surfaces the app
exposes to feature code — the status-bar line (``set_status``) and the transient
toast overlay (``toast``). It replaces the ``ctx.set_status`` / ``ctx.toast`` frozen
accessors that reached into the private ``_window``: the context now *holds* this
service (``ctx.notify``) as a collaborator instead of naming god-object methods.

The bodies stay thin because the underlying operations are genuinely Qt-shell ops
with no typed-state home: ``set_status`` writes the status label, ``toast`` calls
the ctx-native ``ui_helpers.toast`` overlay helper. The service is the enumerable
home for them, so ``ViewerContext`` no longer needs a method per surface and the
accessor-freeze set shrinks toward ``{"window"}``.
"""

from __future__ import annotations

from contextlib import contextmanager

#: Toast kinds from the least to the most pressing.
_KINDS = ("info", "success", "warn", "warning", "error", "danger")


def _pressing(kind: str) -> int:
    """How pressing a toast of *kind* is; one that is not listed is the least."""
    return _KINDS.index(kind) if kind in _KINDS else -1


class NotificationService:
    """Status-bar + toast notifications, held on the context as ``ctx.notify``."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx
        #: The centre tab (leaf) that wrote the line now showing, ``None`` when nothing does, and the line it wrote.
        self.status_owner: str | None = None
        self._owned_text: str = ""
        #: The toasts asked for inside :meth:`one_toast`, as ``(message, kind, msec)``; ``None`` outside it.
        self._held: list[tuple[str, str, int]] | None = None

    def set_status(self, message: str) -> None:
        """Show *message* in the main-window status bar (no-op if unavailable), owned by the tab on screen.

        A status line describes the tab that wrote it — "Image Table: generated 8 of 12 cells", "36 of 36 nuclei
        included" — and read on another tab it describes something not on screen. The owner is recorded so a tab
        change can clear a line that is not the new tab's (:meth:`clear_unless_owned_by`)."""
        fn = getattr(self._ctx.window, "_set_status", None)
        if callable(fn):
            fn(message)
            self.status_owner = self._current_tab() if message else None
            self._owned_text = message

    def clear_unless_owned_by(self, tab: str) -> bool:
        """Clear the status line when another tab wrote it; returns whether it was cleared."""
        if self.status_owner is None or self.status_owner == tab:
            return False
        # A line written past this service (the loader's "Loaded N well(s)", a worker's progress) belongs to no tab:
        # leave it, and forget the owner of the line it replaced.
        label = getattr(self._ctx.window, "_status_lbl", None)
        if label is not None and hasattr(label, "text") and label.text() != self._owned_text:
            self.status_owner = None
            return False
        fn = getattr(self._ctx.window, "_set_status", None)
        if callable(fn):
            fn("")
        self.status_owner = None
        return True

    def _current_tab(self) -> str | None:
        try:
            # heavy: would load PySide6
            from review.core.tab_controller import current_centre_tab

            return current_centre_tab(self._ctx) or None
        except (AttributeError, RuntimeError):
            # No notebook yet (a message during construction or a load): owned by nobody, cleared by nothing.
            return None

    def toast(self, message: str, *, kind: str = "info", msec: int = 3500, action=None) -> None:
        """Show a transient notification toast (no-op if unavailable).

        A self-dismissing popup announcing an action's outcome (import/export
        success, a failure), distinct from the persistent status line. *action*: ``(text, callback)``, one button on
        the toast — an Undo, offered where the action happened; whatever it undoes must have a way back on the page
        too, since the toast is gone in seconds."""
        if self._held is not None and action is None:
            self._held.append((message, kind, msec))
            return
        fn = getattr(self._ctx.window, "_toast", None)
        if callable(fn):
            if action is None:
                fn(message, kind=kind, msec=msec)
            else:
                fn(message, kind=kind, msec=msec, action=action)

    @contextmanager
    def one_toast(self):
        """Hold the toasts asked for inside, and show them as one when it ends, a line each.

        Every toast is placed at the same corner, so a second one covers the first. The held one takes the most pressing
        kind and the longest time. The window's toast also writes the status line, so the line on screen is put back."""
        self._held = []
        try:
            yield
        finally:
            held, self._held = self._held, None
            if held:
                messages, kinds, times = zip(*held)
                label = getattr(self._ctx.window, "_status_lbl", None)
                line = label.text() if label is not None else None
                self.toast("\n".join(messages), kind=max(kinds, key=_pressing), msec=max(times))
                if line is not None:
                    self._ctx.window._set_status(line)


def report_released_wells(ctx) -> str:
    """Say on screen that the size-class rewrite ran out of memory and dropped wells to stay consistent.

    ``population_gate.apply_population_to_cache`` rewrites the class columns of every held well or of none; when it
    cannot, it drops the held wells from memory so each is read back under the classes now in force, and leaves their
    labels on ``DatasetState.released_wells``. Nothing on a plot is wrong afterwards — that is the point of dropping
    them — but the next drawing reads those wells from disk, and the machine is short of memory, which the user
    should hear about rather than infer from a slow redraw. Called on the window's thread after every path that runs
    the rewrite (``qc.controller.finish_qc_recompute``, ``qc.controller.set_size_classes``); returns the message, or
    ``""`` when nothing was dropped.
    """
    # getattr: written for a caller that passes no context, or a partial one.
    dataset = getattr(getattr(ctx, "state", None), "dataset", None)
    take = getattr(dataset, "take_released_wells", None)
    wells = take() if callable(take) else []
    if not wells:
        return ""
    msg = (
        f"Out of memory while applying the size classes, so the {len(wells)} well(s) held in memory were dropped "
        "and are read back under the size classes now shown when next drawn. Every plot uses those classes; drawing "
        "is slower until the wells are back. Closing other programs leaves more room."
    )
    notify = getattr(ctx, "notify", None)
    if notify is None:
        return msg
    fn = getattr(notify, "set_status", None)
    if callable(fn):
        fn(msg)
    fn = getattr(notify, "toast", None)
    if callable(fn):
        fn(msg, kind="warn", msec=10000)
    return msg


def report_verdict_failures(ctx, *, layer: str, column: str,
                            failed: list[str] | None) -> str:
    """Say on screen which wells' inclusion verdict could not be computed.

    :func:`review.data.cache_projectors.project_verdict_column` returns the
    labels whose *column* it had to drop, and dropping it is the honest choice —
    every consumer reads an absent verdict as all-pass, the same as a frame that
    predates the feature. Honest, but invisible: the plate keeps drawing, the
    numbers move, and those wells are now filtered by nothing at all while the
    QC or Crop controls on screen say they are filtered by whatever the user
    just set. This is the one call that turns that into something the user can
    see.

    A module-level function rather than a :class:`NotificationService` method
    because the two callers (``qc.controller.recompute_qc_all`` and
    ``crop.controller.recompute_crop_all``) must not drift into two different
    sentences for one situation. A ``ctx`` with no notification service — a
    stub, or a headless caller — is a silent no-op; the failure is already in
    the log by the time this runs.

    **Returns the message** (empty string on a clean pass) as well as showing
    it. The status line is a single slot, and a caller that writes its own
    outcome line immediately afterwards — every crop action does — would erase
    this one within the same tick. Those callers append the returned string to
    their own message instead, so the warning survives the very actions most
    likely to produce it. The toast is raised here regardless, because it is the
    surface that cannot be overwritten by the next line of the same handler.
    """
    if not failed:
        return ""
    wells = ", ".join(sorted(str(w) for w in failed))
    msg = (
        f"WARNING — {layer}: {column} could not be computed for "
        f"{len(failed)} well(s) ({wells}). Those wells are now filtered by no "
        f"{layer} rule at all — every one of their cells counts — while the "
        "controls still show the settings you set. See the log for the reason."
    )
    # getattr: written for a caller that passes no context, or a partial one.
    notify = getattr(ctx, "notify", None)
    if notify is None:
        return msg
    fn = getattr(notify, "set_status", None)
    if callable(fn):
        fn(msg)
    fn = getattr(notify, "toast", None)
    if callable(fn):
        fn(msg, kind="error", msec=8000)
    return msg
