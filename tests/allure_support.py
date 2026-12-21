"""Allure labels and steps for every test.

Nothing here is needed to RUN the tests: without `--alluredir` (run_tests.py --allure) Allure ignores it all.

- labels(item): readable title, suite tree (layer > feature > file), epic / feature / story, BR tags
- on_record(): mirrors record.expect / actual / note into Allure, so each test page shows the same
  Expected / Actual / Comment as the custom HTML report: as steps, and as a table in the description
"""
import ast
import inspect
import re
import textwrap
from html import escape

import pytest

try:
    import allure
except ImportError:                       # allure-pytest not installed: everything below is a no-op
    allure = None

LAYERS = {"api": "Unit: API & business rules", "rules": "Unit: API & business rules",
          "be": "BE: live REST API", "ui": "UI: Playwright"}

FEATURES = {   # test file -> product feature
    "test_auth": "Login & sessions", "test_01_login": "Login & sessions",
    "test_devices": "Device catalog", "test_01_devices_api": "Device catalog",
    "test_02_devices_list": "Device catalog", "test_03_add_device": "Device catalog",
    "test_checkout": "Check-out & return",
    "test_bookings": "Bookings", "test_booked_status": "Bookings",
    "test_business_rules": "Business rules (BR-1 to BR-9)",
    "test_br10_admin_only": "Roles & permissions", "test_02_permissions_api": "Roles & permissions",
    "test_04_admin_features": "Roles & permissions",
    "test_br11_csv_export": "Download CSV", "test_03_csv_export_api": "Download CSV",
    "test_05_csv_download": "Download CSV",
    "test_br12_audit": "Audit trail & report", "test_04_audit_api": "Audit trail & report",
    "test_06_audit_report": "Audit trail & report",
}
FILE_RULE = {"test_br10_admin_only": "BR-10", "test_02_permissions_api": "BR-10", "test_04_admin_features": "BR-10",
             "test_br11_csv_export": "BR-11", "test_03_csv_export_api": "BR-11", "test_05_csv_download": "BR-11",
             "test_br12_audit": "BR-12", "test_04_audit_api": "BR-12", "test_06_audit_report": "BR-12"}


def title_of(name: str, doc: str | None) -> str:
    """The docstring's first line, or the function name made readable."""
    if doc and doc.strip():
        return doc.strip().splitlines()[0].strip()
    text = re.sub(r"^test_", "", name)
    text = re.sub(r"^br0?(\d+)_", lambda m: f"BR-{m.group(1)}: ", text)
    text = text.replace("_", " ")
    return text[:1].upper() + text[1:]


def labels(item) -> None:
    if allure is None:
        return
    parts = item.nodeid.split("::")[0].split("/")              # tests/<layer>/<file>.py
    layer = LAYERS.get(parts[1], parts[1]) if len(parts) > 2 else "Other"
    module = parts[-1].removesuffix(".py")
    feature = FEATURES.get(module, module)

    allure.dynamic.parent_suite(layer)
    allure.dynamic.suite(feature)
    allure.dynamic.sub_suite(module)
    allure.dynamic.epic(layer)
    allure.dynamic.feature(feature)
    allure.dynamic.tag(layer.split(":")[0])                     # Unit / BE / UI
    rules = set(re.findall(r"br0?(\d+)", item.originalname))
    rule = FILE_RULE.get(module)
    if rules or rule:
        tags = {f"BR-{n}" for n in rules} | ({rule} if rule else set())
        for tag in sorted(tags):
            allure.dynamic.tag(tag)
        allure.dynamic.story(", ".join(sorted(tags)))


def set_title(item) -> None:
    """Called at collection: allure-pytest reads the title (and unit-test criteria) from these attributes."""
    fn = getattr(item, "obj", None)
    if fn is None or allure is None:
        return
    try:
        if not hasattr(fn, "__allure_display_name__"):
            fn.__allure_display_name__ = title_of(item.originalname, fn.__doc__)
        # unit tests record nothing, so their pass / fail criteria are their assert statements
        if "record" not in item.fixturenames:
            criteria = assert_criteria(fn)
            if criteria:          # allure-pytest reads the description from this pytest mark
                item.add_marker(pytest.mark.allure_description_html(_criteria_table(criteria)))
    except (AttributeError, TypeError):
        pass


def assert_criteria(fn) -> list[str]:
    """The checks a test makes: each `assert ...` and `pytest.raises(...)`, read from its source code."""
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError):
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            found.append((node.lineno, "assert " + ast.unparse(node.test)))
        elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith("pytest.raises"):
            found.append((node.lineno, f"raises {ast.unparse(node.args[0])}" if node.args else "raises"))
        elif isinstance(node, ast.Call) and re.match(r"_?(assert|check)", ast.unparse(node.func)):
            found.append((node.lineno, ast.unparse(node)))          # a checking helper, e.g. _assert_admin_only(r)
    return [text if len(text) <= 160 else text[:157] + "..." for _, text in sorted(found)]


def _criteria_table(criteria: list[str]) -> str:
    items = "".join(f'<li><code>{escape(c)}</code></li>' for c in criteria)
    return ('<table style="border-collapse:collapse;width:100%"><tr>'
            '<th style="text-align:left;padding:4px 8px;vertical-align:top;white-space:nowrap">'
            'Pass / fail criteria</th>'
            f'<td style="padding:4px 8px"><ol style="margin:0;padding-left:18px">{items}</ol>'
            '<span style="color:#6b7080">The test passes only if every check holds.</span></td></tr></table>')


def on_record(rec, kind: str, text: str) -> None:
    """Called by TestRecord.expect / actual / note."""
    if allure is None:
        return
    prefix = {"expect": "Pass criteria", "actual": "Actual", "note": "Comment"}[kind]
    with allure.step(f"{prefix}: {text}"):
        pass
    allure.dynamic.description_html(_table(rec))


def _table(rec) -> str:
    def cell(items):
        return "<br>".join(escape(i) for i in items) or "–"
    return ('<table style="border-collapse:collapse;width:100%">'
            '<tr><th style="text-align:left;padding:4px 8px;white-space:nowrap">Pass / fail criteria</th>'
            f'<td style="padding:4px 8px">{cell(rec.expected)}</td></tr>'
            '<tr><th style="text-align:left;padding:4px 8px">Actual</th>'
            f'<td style="padding:4px 8px">{cell(rec.actuals)}</td></tr>'
            '<tr><th style="text-align:left;padding:4px 8px">Comment</th>'
            f'<td style="padding:4px 8px">{cell(rec.comments)}</td></tr></table>')
