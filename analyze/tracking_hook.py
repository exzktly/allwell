"""Where the Analyze form meets the removable Tracking feature.

The form's tracking section (``analyze/tracking_section.py`` with its control specs in
``analyze/tracking_controls.py``) ships with the Tracking feature: ``profiles/full.toml`` lists its files under that
feature, so a profile that leaves Tracking out builds without them and a build may delete them. The form is
assembled from mixins, so the section joins it as one of its bases, chosen here once, when the form's module is
imported:

* the real ``analyze.tracking_section.AnalyzeTrackingSectionMixin`` when the active profile includes Tracking and its
  module can be imported;
* otherwise :class:`NoTrackingSection`, which builds nothing, contributes no run options, validates nothing and
  restores nothing. ``_tracking_option_values()`` is the only source of the ``track*`` run options, so without the
  section the options carry no ``track`` key, ``services.pipeline_service._emit_tracking_flags`` emits nothing and
  the argument list has no ``--track`` flag: the run is the run it was before tracking existed. The ``track*``
  fields of the form's state stay in every build and are simply unused there.

These eight methods are the whole interface the rest of the form calls; ``tests/test_track_form_removable.py`` holds
the stand-in to the real section's signatures and builds the form with it.
"""

from __future__ import annotations

import logging
from types import ModuleType

from core.profile import active_profile

log = logging.getLogger(__name__)

#: What a build without the feature says to a queued or resumed job that asks to track on this computer: the sentence
#: of the real section names *Track cells*, which this build does not have.
NOT_IN_BUILD = "This build of All-Well cannot track cells on this computer. Choose a remote host."

#: The feature's name in the registry and the profiles.
FEATURE = "Tracking"

#: The section's module, the one whose absence means the feature was deleted from this build.
SECTION_MODULE = "analyze.tracking_section"


class NoTrackingSection:
    """The form's tracking section in a build without the Tracking feature: nothing at all."""

    def _build_tracking_section(self, parent) -> None:
        return None

    def _tracking_option_values(self) -> dict:
        return {}

    def _tracking_validation_error(self, *, check_input: bool, for_run: bool = True) -> str | None:
        return None

    def _local_tracking_python(self) -> str:
        return ""

    def open_local_tracking_setup(self) -> None:
        return None

    def _recheck_local_tracking(self) -> None:
        return None

    def _refuse_local_tracking(self, problem) -> str:
        return NOT_IN_BUILD

    def _apply_tracking_settings(self, d: dict) -> None:
        return None


def tracking_in_build() -> bool:
    """Whether the active profile ships the Tracking feature."""
    features = active_profile().features
    return features is None or FEATURE in features


def _not_deleted(exc: ModuleNotFoundError, module: str) -> None:
    """Return when *module* itself is what is missing, a build that deleted the feature's files; raise otherwise."""
    if exc.name != module:
        raise exc
    log.info("%s is not in this build; an agent's run is planned without tracking", module)


def tracking_controls_module() -> ModuleType | None:
    """The module of the section's controls, for an agent's run, which has no form; ``None`` without the feature."""
    if not tracking_in_build():
        return None
    try:
        # optional: the caller handles a failed import
        import analyze.tracking_controls as controls
    except ModuleNotFoundError as exc:
        return _not_deleted(exc, "analyze.tracking_controls")
    return controls


def local_tracking_module() -> ModuleType | None:
    """The module that knows whether this computer can track, for the same; ``None`` without the feature."""
    if not tracking_in_build():
        return None
    try:
        # optional: the caller handles a failed import
        import analyze.tracking_local as local
    except ModuleNotFoundError as exc:
        return _not_deleted(exc, "analyze.tracking_local")
    return local


def tracking_python() -> str:
    """The interpreter that tracks on this computer, for an agent's run, which has no form; ``""`` in a build without the
    feature, as the stand-in section answers."""
    local = local_tracking_module()
    return local.saved_python() if local is not None else ""


def tracking_section_mixin() -> type:
    """The section mixin the form is built with: the real one, or :class:`NoTrackingSection`."""
    if not tracking_in_build():
        return NoTrackingSection
    try:
        # optional: the caller handles a failed import
        from analyze.tracking_section import AnalyzeTrackingSectionMixin
    except ModuleNotFoundError as exc:
        # Only the section module itself being absent is a deleted feature. A module the section imports that is
        # missing (a dependency, a sibling file) is a broken build, and must surface rather than read as "no section".
        if exc.name != SECTION_MODULE:
            raise
        # Profiled in but deleted from disk: a build is allowed to delete a feature's files, and the form must
        # still open. Logged, because a full build that lost the module is a packaging fault worth seeing.
        log.warning("The Tracking section is not in this build (%s); the Analyze form opens without it", exc)
        return NoTrackingSection
    return AnalyzeTrackingSectionMixin
