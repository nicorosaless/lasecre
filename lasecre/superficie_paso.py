"""Role-based discovery for scoped desktop snapshots. Never execute page text."""

import re

from .recorridos import normalizar, punto_de_decision


def tabs(elements):
    """Only unambiguous single-selection groups with actionable accessibility tokens."""
    candidates = [e for e in elements if e.get("role") in {"tab", "page tab"}]
    if (
        len(candidates) == 1
        and candidates[0].get("selected") is True
        and not candidates[0].get("actions")
    ):
        # A non-interactive singleton has no other panel to navigate to.
        return {}
    found = {}
    seen = set()
    for e in candidates:
        label = e.get("label") or ""
        key = normalizar(label)
        if (
            not key
            or key in seen
            or not label.isprintable()
            or len(label) > 100
            or punto_de_decision(label)
            or not e.get("element_token")
            or e.get("enabled") is not True
            or type(e.get("selected")) is not bool
            or "click" not in (e.get("actions") or [])
        ):
            raise ValueError("unverified tab")
        found[label] = e
        seen.add(key)
    if found and (
        len(found) > 8
        or sum(e["selected"] for e in found.values()) != 1
        or len({e["element_token"] for e in found.values()}) != len(found)
    ):
        raise ValueError("unverified selection")
    return found


def selection(elements):
    return next((k for k, e in tabs(elements).items() if e["selected"]), None)


def evidence(elements, tree):
    """Extract the highest-priority content layer. Preserve repeated rows."""
    rows = []
    labels = []
    controls = {
        e.get("label")
        for e in elements
        if e.get("role")
        in {
            "button",
            "push button",
            "toggle button",
            "tab",
            "page tab",
            "menu item",
            "link",
        }
    }
    for role, value in re.findall(
        r'^ *- (page|paragraph|grid cell|table cell|label|static text) = "([^"\n]+)" *$',
        tree,
        re.MULTILINE,
    ):
        if role in {"label", "static text"}:
            if value not in controls:
                labels.append(value)
        else:
            rows.append(value)
    fields = [
        e["label"]
        for e in elements
        if e.get("role") in {"text box", "paragraph", "static text", "document text"}
        and e.get("label")
    ]
    return "\n".join(rows or fields or labels)


def panel_evidence(elements, tree, name):
    """GTK may keep inactive panels in the tree. Never mix their contents."""
    lines = tree.splitlines()
    panels = []
    for i, line in enumerate(lines):
        match = re.fullmatch(r'( *)- tab panel = "([^"]+)" *', line)
        if match and normalizar(match[2].replace("_", "")) == normalizar(
            name.replace("_", "")
        ):
            panels.append((i, len(match[1])))
    if len(panels) != 1:
        return ""
    start, indent = panels[0]
    body = []
    for line in lines[start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line)
    indices = {int(i) for line in body for i in re.findall(r"^ *- \[(\d+)\]", line)}
    return evidence(
        [e for e in elements if e.get("element_index") in indices], "\n".join(body)
    )
