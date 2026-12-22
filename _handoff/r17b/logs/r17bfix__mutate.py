"""Apply one named mutation in the mutation worktree (argv[1] = root, argv[2] = name), or revert all (name = reset)."""
import subprocess, sys
from pathlib import Path
root, name = Path(sys.argv[1]), sys.argv[2]
M = {
 "queue": ("review/core/side_views_load.py", "        if self.running is not None:\n            self.queued = (key, job, on_landed)       # replaces any earlier waiting request\n            return sv.READING\n", ""),
 "superseded": ("review/features/image_browser/playground/_side_views.py", "        if superseded():\n            return SUPERSEDED\n", ""),
 "ref_generation": ("review/features/image_browser/playground/controller.py", "ff_mode, bg_method), st.ref_generation)", "ff_mode, bg_method), 0)"),
 "film_bar": ("review/features/tracking/_film_side_view.py", "bar=None if bar is None else (bar[0], bar[1], side)", "bar=None"),
 "release": ("review/features/image_browser/playground/_side_views.py", "    if not active(ctx):\n        release(ctx)\n", ""),
 "csv_per_run": ("review/features/batch_export/side_views_panel.py", "            if step == len(groups) and rows and", "            if rows and"),
 "csv_per_group": ("review/features/batch_export/side_views_panel.py", "            if step == len(groups) and rows and not (isinstance(outcome, str) and not isinstance(outcome, SkippedJob)):\n                try:\n                    self._write_rows(self._out_path(write_dir, CSV_NAME), rows)", "            if rows:\n                try:\n                    self._write_rows(self._out_path(write_dir, f\"side_views_{_safe(grp.name)}_fields.csv\"), rows)"),
 "listing": ("review/features/batch_export/side_views_panel.py", "        if (well, channel) not in scan:", "        if True:"),
 "um_line": ("review/domain/side_views.py", "if plan.um_per_plane is not None else [head]", "if plan.um_per_plane is not None and plan.known else [head]"),
 "per_field": ("review/features/batch_export/side_views_panel.py", "                QApplication.processEvents()                     # the window repaints", "                pass  # "),
 "pan": ("review/features/image_browser/playground/_side_views.py", "            st.side_centre = (cx - dx / scale, cy + dy / scale)", "            st.side_centre = st.side_centre"),
 "clear_caches": ("review/features/image_browser/playground/state.py", "self.side_views = False", "self.side_views = self.side_views"),
 "tick_rule": ("review/core/side_views_figure.py", "    _pages, labels = plane_ticks(depth, plane_numbers)\n", "    _pages, labels = plane_ticks(depth, None)\n"),
 "tick_dpi": ("review/core/side_views_figure.py", "aspect, um_per_plane, phone, dpi, labels)\n\n\ndef fitted_height", "aspect, um_per_plane, phone, 100.0, labels)\n\n\ndef fitted_height"),
}
if name == "reset":
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "--", "."], check=True)
    sys.exit(0)
path, a, b = M[name]
p = root / path
s = p.read_text()
assert s.count(a) == 1, (name, s.count(a))
p.write_text(s.replace(a, b))
print("mutated", name)
