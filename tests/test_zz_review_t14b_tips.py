import shiboken6
from ui.controls import binding
O="/tmp/claude-0/s/590469379016/scratchpad/review-t14b/tips_app.txt"
seen={}
orig=binding.Binder._refresh_one
def patched(self,bound):
    w=bound.widget; before=w.toolTip(); mine=w.property("_zzset")
    orig(self,bound)
    after=w.toolTip()
    if before and before!=after and before!=mine: seen[bound.spec.id]=(before[:160],after[:80],type(w).__name__)
    w.setProperty("_zzset",after)
binding.Binder._refresh_one=patched
from tests.test_app_smoke import *  # noqa
import gc
def test_zz_tips(loaded_app):
    pass
    import tests.test_app_smoke as s
    app=loaded_app
    try:
        app._drain_pending_centre_builders()
    except Exception as e: print("drain",repr(e))
    from PySide6.QtWidgets import QApplication
    for _ in range(30): QApplication.processEvents()
    n=0
    for b in [o for o in gc.get_objects() if isinstance(o,binding.Binder)]:
        n+=1
        try: b.refresh()
        except Exception as e: print("refresh",repr(e))
    open(O,"w").write(f"{n} binders\n"+"\n".join(f"{k}: {v}" for k,v in seen.items()))
