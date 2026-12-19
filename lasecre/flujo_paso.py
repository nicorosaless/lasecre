"""Bounded exploration over host-authorized, reversible navigation."""

import json
from collections import Counter

from .recorridos import (
    firma,
    normalizar,
    punto_de_decision,
    recordar,
    recuperar,
    resolver,
)


def state(view):
    return firma(
        json.dumps(
            [
                view["pagina"],
                view["modal"],
                sorted(view["controles"]),
                sorted(view.get("seleccion", [])),
                view.get("context", ""),
            ],
            ensure_ascii=False,
        )
    )


def explore(
    initial,
    act,
    decide,
    goal,
    authorize,
    *,
    back=None,
    route=None,
    max_steps=32,
    max_calls=18,
):
    """The host vets every transition, including replay. Never retry an uncertain act."""
    view = initial
    stack = []
    path = []
    tried = set()
    exhausted = set()
    history = []
    pending = []
    calls = steps = auto = backs = 0
    saved = list(route or [])

    def finish(reason):
        r = {
            "status": "done" if reason == "verified" else "handoff",
            "reason": reason,
            "steps": steps,
            "calls": calls,
            "auto": auto,
            "backs": backs,
        }
        if reason == "verified":
            r["route"] = path
        return r

    try:
        while True:
            if not view or view.get("error"):
                return finish("unverified")
            if goal(view):
                return finish("verified")
            if view.get("fin") or steps >= min(64, max_steps):
                return finish("terminal_or_limit")
            key = state(view)
            controls = view["controles"]
            counts = Counter(map(normalizar, controls))
            choices = [
                c
                for c in controls
                if counts[normalizar(c)] == 1
                and (key, c) not in tried
                and (view["pagina"], c) not in exhausted
                and authorize(view, c, None)
            ]
            replay = False
            if saved:
                # A changed screen may still reconnect later. Never infer the
                # next action from a partial match or an ambiguous branch.
                matches = [i for i, s in enumerate(saved) if s.get("state") == key]
                if len(matches) == 1:
                    saved = saved[matches[0] :]
                step = saved[0]
                c = recuperar(view, step)
                if (
                    c in choices
                    and not punto_de_decision(c)
                    and not view["modal"]
                    and step.get("state") == key
                ):
                    pending = [[c, step["texto"]]]
                    replay = True
                    saved.pop(0)
            if not choices:
                pending = [["BACK", ""]]
            if not pending:
                if calls >= min(32, max_calls):
                    return finish("decision_limit")
                calls += 1
                pending = decide(view, choices, history[-10:])
                if not isinstance(pending, list) or not 1 <= len(pending) <= 6:
                    return finish("no_plan")
            ref, value = pending.pop(0)
            if (
                not isinstance(ref, str)
                or not isinstance(value, str)
                or not ref.strip()
                or len(value) > 120
            ):
                return finish("invalid_plan")
            if ref == "BACK":
                if not stack or not back:
                    return finish("dead_end")
                parent = stack.pop()
                steps += 1
                restored = back(view, parent)
                if (
                    not restored
                    or restored.get("error")
                    or state(restored) != state(parent)
                ):
                    return finish("back_unverified")
                backs += 1
                path.pop()
                history.append("BACK")
                pending = []
                saved = []
                view = restored
                continue
            c = resolver(choices, ref)
            if not c or resolver(controls, c) != c or not authorize(view, c, value):
                history.append("Unavailable: " + ref[:90])
                pending = []
                saved = []
                continue
            if saved and not replay and saved[0].get("state") == key:
                if recuperar(view, saved[0]) == c and saved[0]["texto"] == value:
                    saved.pop(0)
                else:
                    saved = []
            tried.add((key, c))
            steps += 1
            new = act(view, c, value)
            if not new or new.get("error"):
                return finish("unverified")
            history.append(c[:96] + (" | " + value if value else ""))
            if state(new) == key and not new.get("fin"):
                history.append("No visible change")
                saved = []
                pending = []
            else:
                # A verified dismissal exhausts the opener even if the parent
                # now has different enabled controls. Avoid reopening the dialog.
                if view["modal"] and not new["modal"] and stack:
                    parent = stack[-1]
                    if not parent["modal"] and parent["pagina"] == new["pagina"]:
                        opener = recuperar(parent, path[-1])
                        if opener:
                            exhausted.add((new["pagina"], opener))
                auto += int(replay)
                stack.append(view)
                path.append(recordar(view, c, value) | {"state": key})
                if new["modal"] != view["modal"] or new["pagina"] != view["pagina"]:
                    pending = []
            view = new
    except Exception:  # noqa: BLE001 - prevent private callback errors escaping
        return finish("adapter_failed")


def rank_plan(choices, rank):
    """Choose one unambiguous positive utility action or abstain."""
    options = []
    for c in choices:
        score, value = rank(c)
        if score > 0:
            options.append((score, c, value))
    if not options:
        return []
    best = max(s for s, _, _ in options)
    winners = [[c, t] for s, c, t in options if s == best]
    return winners if len(winners) == 1 else []
