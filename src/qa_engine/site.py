"""URL-only checks. The page supplies observations, never instructions."""
from contextlib import nullcontext
from dataclasses import dataclass
from io import BytesIO
import re
from urllib.parse import urlsplit

from docx.shared import Inches
from playwright.sync_api import Error, TimeoutError, sync_playwright

from .handoff import ask, sensitive_fields, manual_message
from .live import live_view
from .report import make_document, save_document
from .runner import launch


class Blocked(Exception):
    """The user goal could not be verified."""


@dataclass
class Result:
    status: str
    reason: str
    path: list
    screenshot: bytes = b""


def origin(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None
            or any(c.isspace() for c in url) or "\\" in url):
        raise ValueError("Use an HTTP or HTTPS page URL without credentials")
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Remote pages require HTTPS")
    return f"{parts.scheme}://{parts.netloc.lower()}"


def frames(page, allowed):
    for frame in page.frames:
        if frame.url.startswith(allowed + "/") or frame.url == allowed:
            yield frame


def labels(page, allowed, focus=None):
    """Extract names of interactive elements and headings, never input values."""
    entries = []
    for frame in frames(page, allowed):
        controls = frame.locator("a[href], button, input, select, textarea, summary, h1, h2, h3, [role]").evaluate_all(
            """nodes => nodes.filter(n => n.getClientRects().length && !n.closest('[hidden],[aria-hidden=true]')
            && getComputedStyle(n).visibility !== 'hidden').map(n => {
                const tag = n.tagName.toLowerCase();
                const role = n.getAttribute('role') || ({a:'link',button:'button',select:'combobox',
                    summary:'button', h1:'heading',h2:'heading',h3:'heading'})[tag] ||
                    ({search:'searchbox',checkbox:'checkbox',radio:'radio',submit:'button'})[n.type] || 'textbox';
                const name = n.getAttribute('aria-label') ||
                    n.getAttribute('aria-labelledby')?.split(' ').map(id => n.ownerDocument.getElementById(id)?.innerText).join(' ') ||
                    n.labels?.[0]?.innerText || (tag === 'input' ? '' : n.innerText) ||
                    n.getAttribute('title') || n.getAttribute('placeholder') || '';
                return [role, name.replace(/\\s+/g,' ').trim().slice(0,90), n.matches(':disabled,[aria-disabled=true]')];
            }).filter(([role,name]) => name && ['heading','link','button','tab','menuitem','textbox',
                  'searchbox','checkbox','radio','combobox'].includes(role))""")
        entries.extend(f"{role}:{name}" + (" (disabled)" if disabled else "")
                       for role, name, disabled in controls)
    if focus:
        entries = [entry for entry in entries if focus.casefold() in entry.casefold()]
    return entries[:60]


def check_access(page, allowed, side):
    if not page.url.startswith(allowed + "/"):
        raise Blocked("The site redirected outside the approved origin.")
    for frame in frames(page, allowed):
        fields = sensitive_fields(frame)
        if fields:
            message = manual_message(side, fields)
            ask(message)
            raise Blocked(message)
        if frame.locator("canvas:visible").count() and not frame.locator("button:visible,a:visible").count():
            raise Blocked("The page uses a canvas. Inspect it visually in the browser tab.")


def find_control(page, allowed, spec, *, optional=False):
    role, separator, name = spec.partition(":")
    if not separator or not name.strip() or role not in ("link", "button", "tab", "menuitem", "searchbox", "textbox", "label", "placeholder"):
        raise ValueError("Use a role and visible name, such as button:Menu")
    match = re.compile(r"^\s*" + re.escape(name.strip()) + r"\s*$", re.I)
    results = []
    for frame in frames(page, allowed):
        if role == "label":
            candidates = frame.get_by_label(match)
        elif role == "placeholder":
            candidates = frame.get_by_placeholder(match)
        else:
            candidates = frame.get_by_role(role, name=match)
        results.extend(item for item in candidates.all() if item.is_visible())
    if not results and optional:
        return None
    if not results:
        raise Blocked(f"Could not find {name}. Inspect the current page for updated labels.")
    if len(results) > 1:
        raise Blocked(f"More than one visible control matches {name}. Choose a more specific path.")
    if not results[0].is_enabled():
        raise Blocked(f"{name} is disabled.")
    return results[0]


def navigate(page, allowed, name, path, view, denied, side):
    """Resolve the requested destination from the live page and one menu if necessary."""
    for attempt in range(2):
        choices = [find_control(page, allowed, f"{role}:{name}", optional=True)
                   for role in ("link", "tab", "menuitem")]
        matches = [item for item in choices if item is not None]
        if len(matches) > 1:
            raise Blocked(f"Several controls lead to {name}. Choose a specific role.")
        if matches:
            target, label = matches[0], name
        elif not attempt:
            menus = [(label, find_control(page, allowed, "button:" + label, optional=True))
                     for label in ("Menu", "Open menu", "Navigation", "Open navigation")]
            visible = [(label, item) for label, item in menus if item is not None]
            if len(visible) != 1:
                raise Blocked(f"Could not locate {name} or a unique navigation menu.")
            label, target = visible[0]
        else:
            raise Blocked(f"{name} was not visible after opening the menu.")
        if view:
            view.click(page, target, "Open " + label)
        else:
            target.click()
        path.append(label)
        page.wait_for_timeout(300)
        check_access(page, allowed, side)
        if denied:
            raise Blocked(denied[0])
        if matches:
            return


def visit(browser, url, args, side):
    allowed = origin(url)
    path = [urlsplit(url).path or "/"]
    context = browser.new_context(service_workers="block", accept_downloads=False,
                                  viewport={"width": args.width, "height": 800})
    context.set_default_timeout(3000)
    denied = []
    missing_assets = set()

    def restrict(route):
        req = route.request
        if req.url.startswith(allowed + "/") and req.method in ("GET", "HEAD"):
            route.continue_()
        else:
            if req.is_navigation_request() or req.method not in ("GET", "HEAD"):
                denied.append("A navigation or write request was blocked.")
            elif req.resource_type in ("script", "stylesheet", "xhr", "fetch"):
                missing_assets.add(urlsplit(req.url).hostname)
            route.abort()

    context.route("**/*", restrict)
    page = context.new_page()
    page.on("dialog", lambda dialog: (denied.append("A browser dialog requires a person."), dialog.dismiss()))
    page.on("download", lambda download: (denied.append("A download was requested."), download.cancel()))
    page.on("popup", lambda popup: (denied.append("A new window opened. Inspect it separately."), popup.close()))
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=12000)
        if response and response.status >= 400:
            return Result("FAIL", f"The page returned HTTP {response.status}.", path, page.screenshot())
        page.wait_for_timeout(350)
        if denied:
            raise Blocked(denied[0])
        check_access(page, allowed, side)
        preview = live_view(allowed) if args.watch else nullcontext()
        with preview as view:
            if view:
                view.capture(page, "Inspecting the page")
            for spec in args.via:
                target = find_control(page, allowed, spec)
                name = spec.split(":", 1)[1]
                if target.evaluate("e => e.matches('input,button[type=submit]') || e.closest('form') !== null && e.type === 'submit'"):
                    raise Blocked("A form submission requires a reviewed journey.")
                if view:
                    view.click(page, target, "Open " + name)
                else:
                    target.click()
                path.append(name)
                page.wait_for_timeout(250)
                check_access(page, allowed, side)
                if denied:
                    raise Blocked(denied[0])
            if args.go_to:
                navigate(page, allowed, args.go_to, path, view, denied, side)
            if args.search:
                field, text = args.search
                target = find_control(page, allowed, field)
                if not target.evaluate("e => e.matches('input[type=search],input[type=text],input:not([type]),textarea,[role=searchbox]')"):
                    raise Blocked("Choose a visible search field.")
                if view:
                    view.type(page, target, text, "Search")
                else:
                    target.fill(text)
                path.append("Search")
                page.wait_for_timeout(400)
                check_access(page, allowed, side)
            if denied:
                raise Blocked(denied[0])
            if args.command == "inspect":
                print("Visible controls and headings")
                focus = getattr(args, "focus", None)
                entries = labels(page, allowed, focus)
                for entry in entries:
                    print("  " + entry)
                if focus and not entries:
                    print("No matching controls. Inspect without --focus to see other labels.")
                if len(entries) == 60:
                    print("Showing up to 60 controls. Use --focus to narrow the list.")
                if len(list(frames(page, allowed))) != len(page.frames):
                    print("Some embedded pages require separate inspection.")
                if missing_assets:
                    print("Some external resources were outside the approved origin.")
                return Result("OBSERVED", "Page inspected.", path)
            for _ in range(15):
                check_access(page, allowed, side)
                if denied:
                    raise Blocked(denied[0])
                if any(item.is_visible() for frame in frames(page, allowed)
                       for item in frame.get_by_text(args.expect, exact=True).all()):
                    if view:
                        view.capture(page, "Expected text found")
                    return Result("PASS", "Expected text found.", path)
                page.wait_for_timeout(200)
            if missing_assets:
                raise Blocked("External resources were blocked. The expected result could not be verified.")
            if len(list(frames(page, allowed))) != len(page.frames):
                raise Blocked("The expected text may be inside a separate embedded page.")
            return Result("FAIL", f"Expected to see “{args.expect}” after following this path.",
                          path, page.screenshot())
    except (Blocked, TimeoutError, Error) as error:
        reason = str(error) if isinstance(error, Blocked) else "The page or control could not be reached."
        return Result("BLOCKED", denied[0] if denied else reason, path)
    finally:
        context.close()


def run_site(args):
    if args.command == "check" and args.output.exists():
        raise ValueError("Choose a fresh report path to preserve the previous result")
    if len(args.via) > 6:
        raise ValueError("Use no more than six reviewed navigation steps")
    if args.command == "check" and not args.expect.strip():
        raise ValueError("Provide the expected visible text")
    if args.search and (not args.search[1].strip() or len(args.search[1]) > 100):
        raise ValueError("Use a short synthetic search term")
    if args.width not in range(320, 1921):
        raise ValueError("Choose a viewport width between 320 and 1920")
    if args.go_to and not args.go_to.strip():
        raise ValueError("Give the visible name of the destination")
    urls = [args.url]
    if args.command == "check" and args.against:
        urls.insert(0, args.against)
    for url in urls:
        origin(url)
    results = []
    with sync_playwright() as p:
        browser = launch(p, args.chromium)
        try:
            for index, url in enumerate(urls):
                side = "base" if index == 0 and len(urls) == 2 else "head"
                result = visit(browser, url, args, side)
                results.append(result)
                print(f"{urlsplit(url).netloc}  {result.status}  {result.reason}")
        finally:
            browser.close()
    if args.command == "check":
        doc = make_document()
        doc.add_heading("Website check", 0)
        if len(results) == 2 and [item.status for item in results] == ["PASS", "FAIL"]:
            doc.add_paragraph("The expected result appeared on the previous page but was missing on the current page.")
        for url, result in zip(urls, results):
            doc.add_heading(urlsplit(url).netloc, 1)
            doc.add_paragraph(" → ".join(result.path))
            doc.add_paragraph(result.reason)
            if result.status == "BLOCKED":
                doc.add_paragraph("This check needs manual follow-up.")
            if result.screenshot:
                doc.add_picture(BytesIO(result.screenshot), width=Inches(6))
        save_document(doc, args.output)
        print(args.output)
    if any(item.status == "BLOCKED" for item in results):
        return 1
    return 3 if any(item.status == "FAIL" for item in results) else 0
