"""``agent/settings.py``: what an agent sees of a page's control specs, and what happens to the values it gives.

The page here is made up, and has what makes settings hard: one that reveals another, one that limits another's choices,
one that resets another, two that cannot hold together, and panels with values of their own.
"""

from __future__ import annotations

from contextlib import contextmanager
from itertools import permutations

import pytest

from agent.protocol import Refused
from agent.settings import APP, DATASET, MAX_CHOICES, REQUEST, Settings, Source
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option


class Page:
    """A store: a mode, bins that only the histogram has, a method whose choices follow the mode, a pair that excludes."""

    def __init__(self) -> None:
        self.held = {"mode": "bars", "bins": 30, "method": "mean", "tight": False, "snug": False, "limit": "", "gain": 1.0,
                     "days": [1.0, 2.0], "order": [("b", "Beta"), ("a", "Alpha"), ("c", "Gamma")], "style": "-", "shy": 3}
        self.panel = ""
        self.of_a_panel: dict[str, str] = {}
        self.writes = 0

    def read(self, path):
        return self.of_a_panel.get(self.panel, self.held[path]) if path == "limit" else self.held[path]

    def write(self, path, value):
        self.writes += 1
        if path == "limit" and self.panel:
            self.of_a_panel[self.panel] = value
            return
        if path == "limit":
            self.of_a_panel.clear()
        if path == "mode" and value != self.held["mode"]:
            self.held.update(bins=30, method="mean")        # a person's change of mode starts these again
        if path in ("tight", "snug") and value:
            self.held.update(tight=False, snug=False)
        if path == "shy":
            return                                          # a store that does not take what it is given
        self.held[path] = value

    def methods(self):
        return [Option("mean", "Mean"), Option("peak", "Highest peak", enabled=self.held["mode"] == "histogram",
                                               tip="Only a histogram has peaks.")]


class Panels:
    def __init__(self, page):
        self.page = page

    def names(self, spec):
        return {"1": "Mean", "2": "Fraction"} if spec.id == "limit" else {}

    @contextmanager
    def on(self, name):
        self.page.panel = name
        yield
        self.page.panel = ""


def _specs():
    show = k.appearance("Display")
    return [
        ControlSpec(id="bins", kind=k.NUMBER, label="Bins", place=show, bind="bins", minimum=2, maximum=200, help="How many.",
                    visible=lambda s: s.read("mode") == "histogram"),
        ControlSpec(id="method", kind=k.CHOICE, label="Method", place=show, bind="method", options=lambda s: s.methods()),
        ControlSpec(id="mode", kind=k.SEGMENTED, label="Show", place=show, bind="mode",
                    options=[Option("bars", "Bars"), Option("histogram", "Histogram")], tooltip="How cells are drawn."),
        ControlSpec(id="tight", kind=k.SWITCH, label="Tight", place=show, bind="tight"),
        ControlSpec(id="snug", kind=k.SWITCH, label="Snug", place=show, bind="snug"),
        ControlSpec(id="limit", kind=k.TEXT, label="Limit", place=k.appearance("Axes"), bind="limit",
                    extra={"problem": lambda t: "" if t.lstrip("-").replace(".", "", 1).isdigit() or not t else "it is no number."}),
        ControlSpec(id="gain", kind=k.NUMBER, label="Gain", place=k.appearance("Axes"), bind="gain", minimum=0, maximum=2,
                    decimals=1, disabled=lambda s: "Snug has no gain." if s.read("snug") else None),
        ControlSpec(id="days", kind=k.MULTI, label="Days", place=k.data("What"), bind="days",
                    options=[Option(1.0, "Day 1"), Option(2.0, "Day 2"), Option(3.0, "Day 3")]),
        ControlSpec(id="order", kind=k.TEXT, label="Order", place=k.data("What"), bind="order"),
        ControlSpec(id="style", kind=k.CHOICE, label="Line", place=k.appearance("Axes"), bind="style",
                    options=[Option("-", "Solid"), Option("--", "Dashed")]),
        ControlSpec(id="shy", kind=k.NUMBER, label="Shy", place=show, bind="shy", minimum=0, maximum=9),
        ControlSpec(id="go", kind=k.ACTION, label="Go", place=show, button=k.QUIET, on_press=lambda _s: None),
        ControlSpec(id="day", kind=k.CHOICE, label="Day", place=k.data("What"), bind="days", options=[]),
        ControlSpec(id="secret", kind=k.SWITCH, label="Secret", place=show, bind="tight"),
        ControlSpec(id="elsewhere", kind=k.SWITCH, label="Elsewhere", place=show, bind="tight"),
    ]


def _page(specs=None, **kw):
    page = Page()
    specs = specs if specs is not None else _specs()
    source = Source(lambda: specs, page, panels=Panels(page),
                    absent=lambda s: "another figure's." if s.id == "elsewhere" else "", **kw)
    return page, Settings("Test Plot", lambda: [source], {"day": "timepoints_h"}, {"secret": "it is private."})


def _refusal(settings, given) -> str:
    with pytest.raises(Refused) as said:
        settings.apply(given)
    return str(said.value)


# ── listing ────────────────────────────────────────────────────────────────

def test_the_list_is_the_specs_own_words():
    page, settings = _page()
    assert [(g["group"], [s["name"] for s in g["settings"]]) for g in settings.groups()] == [
        ("Display", ["bins", "method", "mode", "tight", "snug", "shy"]), ("Axes", ["limit", "gain", "style"]),
        ("What", ["days", "order"])]
    rows = {row["name"]: row for g in ("display", "Axes", "What") for row in settings.in_group(g, {"mode": "bars", "bins": 12})}
    assert rows["mode"] == {"name": "mode", "label": "Show", "kind": "segmented", "value": "bars", "reads": "Bars",
                            "default": "bars", "help": "How cells are drawn.",
                            "choices": [{"value": "bars", "label": "Bars"}, {"value": "histogram", "label": "Histogram"}]}
    assert rows["bins"] == {"name": "bins", "label": "Bins", "kind": "number", "value": 30, "default": 12, "help": "How many.",
                            "minimum": 2, "maximum": 200, "decimals": 0,
                            "not_now": "All-Well does not show it while mode is 'bars'."}
    assert rows["method"]["choices"][1] == {"value": "peak", "label": "Highest peak", "not_now": "Only a histogram has peaks."}
    assert rows["limit"]["panels"] == {"1": "Mean", "2": "Fraction"} and "panels" not in rows["gain"]
    assert (rows["days"]["value"], rows["order"]["value"]) == ([1.0, 2.0], ["b", "a", "c"])
    page.write("snug", True)
    assert {r["name"]: r.get("not_now") for r in settings.in_group("Axes", {})}["gain"] == "Snug has no gain."
    with pytest.raises(Refused, match="Unknown group of Test Plot settings 'Displays'. Closest: Display"):
        settings.in_group("Displays", {})


def test_a_control_a_choice_a_range_or_a_help_text_added_to_the_specs_is_offered_with_no_other_change():
    specs = _specs()
    page, settings = _page(specs)
    page.held["glow"] = "off"
    specs.append(ControlSpec(id="glow", kind=k.CHOICE, label="Glow", place=k.appearance("Light"), bind="glow", options=[Option("off", "Off"), Option("on", "On")]))
    specs[0] = ControlSpec(id="bins", kind=k.NUMBER, label="Bins", place=k.appearance("Display"), bind="bins", minimum=5,
                           maximum=900, help="Newly worded.")
    specs[2] = ControlSpec(id="mode", kind=k.SEGMENTED, label="Show", place=k.appearance("Display"), bind="mode",
                           options=[Option(m, m) for m in ("bars", "histogram", "dots")])
    assert settings.groups()[-1] == {"group": "Light", "settings": [{"name": "glow", "label": "Glow"}]}
    bins = settings.in_group("Display", {})[0]
    assert (bins["maximum"], bins["help"]) == (900, "Newly worded.")
    settings.apply({"glow": "on", "mode": "dots", "bins": 800})
    assert (page.held["glow"], page.held["mode"], page.held["bins"]) == ("on", "dots", 800)


def test_a_long_list_of_choices_is_cut_and_counted_and_every_one_is_taken():
    page, settings = _page([ControlSpec(id="style", kind=k.CHOICE, label="Line", place=k.appearance("Axes"), bind="style",
                                        options=[Option(f"s{i}", f"Style {i}") for i in range(MAX_CHOICES + 7)])])
    row = settings.in_group("Axes", {})[0]
    assert (len(row["choices"]), row["choices_not_listed"]) == (MAX_CHOICES, 7)
    settings.apply({"style": f"s{MAX_CHOICES + 6}"})
    assert page.held["style"] == f"s{MAX_CHOICES + 6}"


def test_a_range_takes_two_rising_numbers_or_none_for_automatic():
    page, settings = _page([ControlSpec(id="lut", kind=k.RANGE, label="Brightness", place=k.appearance("Pictures"), bind="lut")])
    page.held["lut"] = (None, None)
    assert settings.values() == {"lut": []}
    settings.apply({"lut": [5, 900]})
    assert page.held["lut"] == (5.0, 900.0) and settings.values() == {"lut": [5.0, 900.0]}
    assert settings.in_group("Pictures", {"lut": []})[0]["value"] == [5.0, 900.0]
    for wrong in ([9, 9], [900, 5], [1], [1, 2, 3], ["1", "2"], [False, True], [1, float("inf")], 5, "1-2", None):
        assert "two rising numbers, [low, high], or [] for automatic" in _refusal(settings, {"lut": wrong}), wrong
    settings.apply({"lut": []})
    assert page.held["lut"] == (None, None)


# ── order ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("order", list(permutations(("bins", "method", "mode"))))
def test_a_setting_that_reveals_limits_and_resets_others_works_in_any_order(order):
    page, settings = _page()
    values = {"bins": 50, "method": "Highest peak", "mode": "histogram"}
    settings.apply({name: values[name] for name in order})
    assert (page.held["mode"], page.held["bins"], page.held["method"]) == ("histogram", 50, "peak")


@pytest.mark.parametrize("order", [("tight", "snug"), ("snug", "tight")])
def test_two_that_cannot_hold_together_are_refused(order):
    _page_, settings = _page()
    said = _refusal(settings, dict.fromkeys(order, True))
    assert "they cannot hold together" in said and any(f"{n} was asked to be True and reads False" in said for n in order)


def test_a_value_for_a_panel_is_that_panels_whichever_order_it_comes_in():
    page, settings = _page()
    settings.apply({"limit": {"2": 40}})
    assert (page.held["limit"], page.of_a_panel) == ("", {"2": "40"})
    settings.apply({"limit": 7})
    assert (page.held["limit"], page.of_a_panel) == ("7", {})


def test_an_order_puts_the_names_given_first():
    page, settings = _page()
    settings.apply({"order": ["c"]})
    assert page.held["order"] == [("c", "Gamma"), ("b", "Beta"), ("a", "Alpha")]


def test_a_value_is_given_as_the_app_says_it_or_as_it_holds_it():
    page, settings = _page()
    settings.apply({"style": "dashed", "days": ["Day 3", 1], "gain": 2, "limit": 5})
    assert (page.held["style"], page.held["days"], page.held["gain"], page.held["limit"]) == ("--", [3.0, 1.0], 2.0, "5")


# ── refusals ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("given", "said"), [
    ({"bin": 3}, "Unknown setting of Test Plot 'bin'. Closest: bins"),
    ({"zzzz": 3}, "Unknown setting of Test Plot 'zzzz'. Available: bins, method,"),
    ({"go": True}, "Unknown setting of Test Plot 'go'"),
    ({"day": 1}, "day is set by the request's own timepoints_h, not in settings."),
    ({"secret": True}, "secret cannot be set here: it is private."),
    ({"elsewhere": True}, "Test Plot has no elsewhere: another figure's."),
    ({"bins": 50}, "bins (Bins) cannot be set on this figure: All-Well does not show it while mode is 'bars'."),
    ({"snug": True, "gain": 1.5}, "gain (Gain) cannot be set on this figure: Snug has no gain."),
    ({"mode": "histogram", "bins": 1}, "bins must be from 2 to 200, not 1."),
    ({"mode": "histogram", "bins": 201}, "bins must be from 2 to 200, not 201."),
    ({"mode": "histogram", "bins": 2.5}, "bins takes a whole number, not 2.5."),
    ({"mode": "histogram", "bins": True}, "bins takes a number, not True."),
    ({"gain": 0.25}, "gain takes at most 1 decimal places, not 0.25."),
    ({"method": "peak"}, "method cannot be 'peak' now. Only a histogram has peaks."),
    ({"style": "Dahsed"}, "Unknown choice of style 'Dahsed'"),
    ({"tight": "yes"}, "tight takes true or false, not 'yes'."),
    ({"tight": 1}, "tight takes true or false, not 1."),
    ({"limit": "wide"}, "limit cannot be 'wide': it is no number."),
    ({"limit": [1]}, "limit takes text, not [1]."),
    ({"limit": {"3": 1}}, "Unknown panel of limit '3'"),
    ({"gain": {"1": 1}}, "gain has one value for the whole figure, not one per panel."),
    ({"days": 1.0}, "days takes a list, not 1.0."),
    ({"days": [9]}, "Unknown choice of days 9. Available: Day 1, Day 2, Day 3."),
    ({"order": "c"}, "order takes a list of names, first to last, not 'c'."),
    ({"order": ["c", "z"]}, "Unknown name in order 'z'"),
    ({"order": ["c", "c"]}, "order names one of them twice."),
    ({"shy": 5}, "shy was asked to be 5 and reads 3, so All-Well did not take it."),
])
def test_what_is_refused_says_why(given, said):
    _page_, settings = _page()
    assert said in _refusal(settings, given)


def test_a_source_can_refuse_a_value_and_a_mode_can_have_no_use_for_a_control():
    _page_, settings = _page(refuses=lambda spec, value: "not today." if value == "--" else "",
                             no_use=lambda spec: "it is for another mode." if spec.id == "gain" else "")
    assert "style cannot be 'Dashed': not today." in _refusal(settings, {"style": "Dashed"})
    assert "cannot be set on this figure: it is for another mode." in _refusal(settings, {"gain": 1.5})


def test_text_the_app_reads_as_blank_is_refused_and_blank_itself_is_taken():
    """The Heat Map's own limits: its page clears one that is no number, which here would be a setting ignored."""
    page, settings = _page([ControlSpec(
        id="limit", kind=k.TEXT, label="vmin", place=k.appearance("Axes"), bind="limit",
        to_text=lambda v: "" if v in (None, "") else f"{v:g}", from_text=lambda t: float(t) if t.isdigit() else None)])
    assert _refusal(settings, {"limit": "low"}) == "limit cannot be 'low': All-Well reads nothing from it."
    settings.apply({"limit": "7"})
    assert page.held["limit"] == 7.0
    settings.apply({"limit": ""})
    assert page.held["limit"] is None


def test_two_controls_of_one_name_are_a_defect_and_not_a_choice():
    specs = _specs()
    _page_, settings = _page([*specs, specs[0]])
    with pytest.raises(ValueError, match="two controls are called 'bins'"):
        settings.offered()


# ── what is in force ───────────────────────────────────────────────────────

def test_what_is_not_default_says_who_set_it():
    page, settings = _page()
    defaults = settings.values()
    page.held["style"] = "--"                               # the dataset's own
    before = settings.values()
    given = {"mode": "histogram", "limit": {"1": 4}, "tight": False}
    settings.apply(given)
    page.held["gain"] = 1.5                                 # followed from what was asked
    rows = {r["name"]: r for r in settings.not_default(given, defaults, before)}
    assert {n: r["from"] for n, r in rows.items()} == {"mode": REQUEST, "limit": REQUEST, "gain": APP, "style": DATASET}
    assert rows["style"] == {"name": "style", "label": "Line", "value": "--", "reads": "Dashed", "default": "-", "from": DATASET}
    assert rows["limit"]["value"] == {"1": 4}


def test_a_setting_asked_back_to_the_default_is_said_where_the_dataset_has_another():
    page, settings = _page()
    defaults = settings.values()
    page.held["style"] = "--"
    before = settings.values()
    given = {"style": "-", "tight": False}                  # tight stands as it was
    settings.apply(given)
    assert [(r["name"], r["value"], r["from"]) for r in settings.not_default(given, defaults, before)] == [("style", "-", REQUEST)]


def test_a_range_is_a_first_and_a_last_within_what_the_page_says():
    class Store:
        held: object = None

        def read(self, _path):
            return self.held

        def write(self, _path, value):
            self.held = value

    def settings(store, bounds):
        spec = ControlSpec(id="planes", kind=k.RANGE, label="Planes", place=k.appearance("Display"), bind="planes")
        return Settings("Test Plot", lambda: [Source(lambda: [spec], store, bounds=lambda _spec: bounds)])

    store = Store()
    told = settings(store, (1, 5)).every()["planes"].described(None)
    assert (told["value"], told["minimum"], told["maximum"]) == (None, 1, 5)
    # Nothing is counted there, and nothing is set: no value and no limits, and not the empty range that means automatic.
    unset = settings(store, None).every()["planes"].described(None)
    assert unset["value"] is None and not {"minimum", "maximum"} & set(unset)
    settings(store, (1, 5)).apply({"planes": [2.0, 4]})
    assert store.held == (2, 4) and settings(store, (1, 5)).every()["planes"].described(None)["value"] == [2, 4]
    for wrong, says in (([4, 2], "between 1 and 5"), ([0, 3], "between 1 and 5"), ([2, 6], "between 1 and 5"),
                        ([2], "two whole numbers"), ([1.5, 3], "two whole numbers"), ([True, 3], "two whole numbers"),
                        ("2-4", "two whole numbers")):
        with pytest.raises(Refused, match=says):
            settings(store, (1, 5)).apply({"planes": wrong})
    assert store.held == (2, 4)
