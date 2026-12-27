"""Bounded exploration of reviewed, read-only menu transitions."""
from collections import deque
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect


from .contracts import write
from .executor import locator


def discover(page, origin, entry, target, allowed, folder, depth=3, view=None):
    """Replay approved prefixes from the same entry and preserve failed paths."""


    queue = deque([[]])
    visited = set()
    attempts = []
    deadline = monotonic() + 30
    actions = 0
    while queue and actions < 24 and monotonic() < deadline:
        path = queue.popleft()
        if actions + len(path) > 24:
            break
        attempt = {"path": path, "status": "BLOCKED"}
        attempts.append(attempt)
        try:
            page.goto(origin + entry, timeout=2500)
            for item in path:
                actions += 1
                if view:
                    view.click(page, locator(page, item), "Exploring " + item.split(":", 1)[1])
                else:
                    locator(page, item).click(timeout=1500)
            if not page.url.startswith(origin + "/"):
                raise ValueError("Origin changed")
            if path:
                expect(locator(page, allowed[path[-1]])).to_be_visible(timeout=1500)
            visible = [name for name in allowed if locator(page, name).count() == 1
                       and locator(page, name).is_visible() and locator(page, name).is_enabled()]
            route = urlsplit(page.url).path
            attempt.update(status="OBSERVED", route=route, available=visible)
            image = f"navigation-{len(attempts)}.png"
            page.screenshot(path=folder / image, timeout=2000)
            attempt["screenshot"] = image
            if locator(page, target).count() == 1 and locator(page, target).is_visible():
                attempt["status"] = "REACHED"
                break
            state = (route, tuple(visible))
            if state not in visited and len(path) < depth:
                visited.add(state)
                queue.extend(path + [name] for name in visible if name not in path)
        except (Error, AssertionError):
            attempt["reason"] = "Missing or ambiguous transition"
    result = {"target": target, "attempts": attempts, "action_count": actions,
              "depth_limit": depth, "unexplored": list(queue),
              "reached": attempts[-1]["status"] == "REACHED"}
    write(folder / "navigation.json", result)
    return result
