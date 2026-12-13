import importlib.util
import pathlib
p = pathlib.Path(__file__).parents[1] / "functions/moderation/index.py"
s = importlib.util.spec_from_file_location("mod", p)
mod = importlib.util.module_from_spec(s)
s.loader.exec_module(mod)

def test_decide():
    assert mod.decide({"adult": 0.01, "gruesome": 0.0}) == "approved"
    assert mod.decide({"adult": 0.5, "gruesome": 0.0}) == "manual_review"
    assert mod.decide({"adult": 0.0, "gruesome": 0.9}) == "rejected"

def test_missing_scores_never_approve():
    assert mod.decide({}) == "rejected"
