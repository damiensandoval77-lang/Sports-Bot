"""Browser contract for the compact DS5 app and its persistent Slip destination.

The public shell and the classic saved-record renderer have different roles.
These helpers enter the actual visible app routes; data canaries keep their
existing evidence checks after entering the one lazy Live renderer.
"""
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from playwright.sync_api import expect

VIEWS = {"today": "Today", "players": "Players", "slip": "Slip", "live": "Live", "results": "Results"}


def assert_destination(page, view):
    """Exactly one native destination is exposed, with no duplicated page."""
    assert view in VIEWS
    expect(page.locator('.simple-nav [aria-current="page"]')).to_have_count(1)
    expect(page.locator('.simple-nav [aria-current="page"]')).to_have_attribute("data-app-view",view)
    for key in VIEWS:
        panel = page.locator("#app-" + key)
        expect(panel).to_have_count(1)
        if key == view:
            expect(panel).to_be_visible()
        else:
            expect(panel).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), \
        "The app overflows the viewport horizontally"


def open_view(page, view):
    page.get_by_role("navigation", name="Main navigation", exact=True).locator(
        '[data-app-view="'+view+'"]').click()
    assert_destination(page, view)


def select_sport(page, sport):
    """Use the visible shared control and verify its actual selected state."""
    assert sport in ("NBA", "NFL")
    button = page.locator(".sport-nav").get_by_role("button", name=sport, exact=True)
    button.click()
    expect(button).to_have_attribute("aria-pressed", "true")
    page.wait_for_function("sport => window.DS5DashboardSource?.().league===sport", arg=sport)


def classic_url(url, **params):
    """Resolve the one saved-record renderer without duplicating its filename."""
    parts = urlsplit(url)
    path = parts.path
    if not path.endswith("/classic.html"):
        path = (path.rsplit("/", 1)[0]+"/" if path.endswith(".html") else path.rstrip("/")+"/")+"classic.html"
    query = {key: value[-1] for key, value in parse_qs(parts.query).items()}
    query.update({key: str(value) for key, value in params.items()})
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), ""))


def assert_simple_shell(page, view="today"):
    nav = page.get_by_role("navigation", name="Main navigation", exact=True)
    expect(nav).to_be_visible()
    expect(nav.get_by_role("button")).to_have_count(len(VIEWS))
    assert nav.get_by_role("button").evaluate_all("buttons=>buttons.map(b=>b.dataset.appView)")==list(VIEWS)
    for key,label in VIEWS.items():
        expect(nav.locator('[data-app-view="'+key+'"]')).to_contain_text(label)
    expect(page.locator(".sport-nav button")).to_have_text(["NBA", "NFL"])
    for button in nav.get_by_role("button").all():
        box = button.bounding_box()
        assert box and box["height"] >= 44, "Primary navigation needs a phone-sized tap target"
    assert_destination(page, view)
    # Every search/result/detail panel has one DOM owner. A route switch must
    # not duplicate the connected data renderer or its global IDs.
    for selector in ("#mobile-player-search", "#lab", "#ds5-official-results", "#ds5-watchlist"):
        expect(page.locator(selector)).to_have_count(1)


def open_live_frame(page):
    open_view(page, "live")
    expect(page.locator("#app-live #app-live-board")).to_be_visible(timeout=20000)
    tracker = page.locator("#app-live-tracker")
    if not tracker.evaluate("element => element.open"):
        tracker.locator(":scope > summary").click()
    expect(page.locator("#app-live #unified-workspace")).to_be_visible(timeout=20000)
    expect(page.locator("#unified-frame")).to_have_count(1)
    page.frame_locator("#unified-frame").locator('button[data-league="NBA"]').wait_for(
        state="attached", timeout=45000)
    frames = [frame for frame in page.frames if urlsplit(frame.url).path.endswith("/classic.html")]
    assert len(frames) == 1, "The app must mount one Live renderer"
    return frames[0]


def assert_route_url(page, view):
    actual = parse_qs(urlsplit(page.url).query).get("view", ["today"])[0]
    assert actual == view, (view, actual, page.url)
