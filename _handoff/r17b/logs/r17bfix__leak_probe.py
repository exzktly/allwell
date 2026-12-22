"""Build the Playground in a minimal shell, close it, and print what still refers to the window."""
import gc, sys, types, weakref
sys.path.insert(0, ".")
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget
app = QApplication.instance() or QApplication([])
import tests.test_a_closed_shell_is_freed as T
from tests._minimal_shell import load_dataset, minimal_shell
from pathlib import Path
import tests.conftest as C
ds = Path(sys.argv[1])
from review.features.image_browser.playground.tab_view import build_playground_tab
ctx, window = minimal_shell(T._NoBot())
load_dataset(ctx, ds)
frame = QWidget(); QHBoxLayout(frame); window.setCentralWidget(frame)
build_playground_tab(ctx, frame)
app.processEvents()
ref = weakref.ref(window); cref = weakref.ref(ctx)
window.close(); window.deleteLater()
del ctx, window, frame
T._flush(app); gc.collect(); T._flush(app); gc.collect()
print("window alive:", ref() is not None, "ctx alive:", cref() is not None)
obj = cref()
if obj is not None:
    for r in gc.get_referrers(obj):
        if r is globals(): continue
        print(type(r).__name__, repr(r)[:200])
        if isinstance(r, (dict, types.CellType)):
            for rr in gc.get_referrers(r):
                if type(rr).__name__ == "tuple":
                    for f in gc.get_referrers(rr):
                        if type(f).__name__ == "function":
                            print("   <- closure of", f.__qualname__, f.__code__.co_filename, f.__code__.co_firstlineno)
                            for h in gc.get_referrers(f):
                                try: print("        held by", type(h).__name__, str(h)[:150])
                                except Exception as e: print("        held by", type(h).__name__, "(repr failed)")
