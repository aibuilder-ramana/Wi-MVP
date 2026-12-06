"""swiggy_tool.py end to end against a fake Swiggy MCP: search, menu, cart,
the draft -> confirm / cancel order handshake (with its ₹1000 cap), tracking,
the feature flag, and _safe() turning any crash into an ordinary reply.
(The resolve_pending / connect-link regressions are in test_swiggy_tool.py.)"""
import inspect
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent.tools.food import swiggy_tool as sw
from wi_super_root.agent.waiting import drafts as drafts_tools

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER, "from_number": "+918000000001"}}

ADDRESSES = {"data": {"addresses": [{"id": "a1", "addressLine": "Home"}, {"id": "a2", "addressLine": "Work"}],
                      "resolution": {"defaultAddressId": "a2"}}}


class FakeSwiggy:
    """call_tool(server, tool, args, retryable=True): answers from `answers`
    (by tool name) and records every call."""

    def __init__(self):
        self.calls: list[tuple[str, dict, bool]] = []
        self.answers: dict = {"get_addresses": ADDRESSES}

    async def __call__(self, server, tool_name, arguments, retryable=True):
        assert server == "food"
        self.calls.append((tool_name, arguments, retryable))
        answer = self.answers.get(tool_name, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def names(self):
        return [name for name, _, _ in self.calls]


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(swiggy=FakeSwiggy(), enabled=True, connected=True, drafts=[], pending=None, commits=0)

    async def authed(_user):
        return (state.swiggy, object()) if state.connected else (None, None)

    async def not_connected(_user, _connection):
        return "Connect Swiggy first: https://link"

    async def create_pending_action(_user, kind, payload, _ttl):
        state.drafts.append((kind, payload))
        return SimpleNamespace(id=uuid.uuid4())                  # a saved item, for its [Yes] [No] ids

    async def resolve_pending(*_args, **_kwargs):
        return state.pending

    class _Session:
        async def commit(self):
            state.commits += 1

    @asynccontextmanager
    async def session():
        yield _Session()

    monkeypatch.setattr(sw, "_not_enabled", lambda _config: not state.enabled)
    monkeypatch.setattr(sw, "authed_swiggy", authed)
    monkeypatch.setattr(sw, "not_connected_message", not_connected)
    monkeypatch.setattr(sw, "create_pending_action", create_pending_action)
    monkeypatch.setattr(drafts_tools.pending, "choose", resolve_pending)
    async def claim(_session, action):      # the row lock needs Postgres (test_exactly_once_db.py)
        return action

    monkeypatch.setattr(drafts_tools.pending, "claim", claim)
    monkeypatch.setattr(sw.db_manager, "session", session)
    return state


async def run(tool, **kwargs):
    fn = getattr(tool, "coroutine", tool)                       # a tool, or drafts.carry_out / cancel
    if "state" in inspect.signature(fn).parameters:   # tools that may ask for details (clarify/missing_details.py)
        kwargs.setdefault("state", {"messages": []})
    result = await fn(config=CONFIG, **kwargs)
    return result[0] if isinstance(result, tuple) else result


_EVERY_TOOL = [
    (sw.search_food, {"query": "biryani"}),
    (sw.get_food_menu, {"restaurant_id": "r1"}),
    (sw.add_to_food_cart, {"restaurant_id": "r1", "restaurant_name": "Meghana", "items": [{"menu_item_id": "i1"}]}),
    (sw.draft_place_food_order, {}),
    (sw.track_my_food_order, {}),
]
_IDS = [tool.name for tool, _ in _EVERY_TOOL]


# --- gates every tool shares ---------------------------------------------------------

@pytest.mark.parametrize(("tool", "kwargs"), _EVERY_TOOL, ids=_IDS)
async def test_every_tool_is_off_unless_enabled_for_this_number(world, tool, kwargs):
    world.enabled = False
    assert await run(tool, **kwargs) == "Food ordering isn't turned on for this number yet."
    assert world.swiggy.calls == []


async def test_a_food_order_is_not_confirmed_unless_enabled_for_this_number(world):
    world.enabled = False
    world.pending = SimpleNamespace(kind="place_food_order", payload={"addressId": "a2"}, status=PendingActionStatus.PENDING)
    assert await run(drafts_tools.carry_out) == "Food ordering isn't turned on for this number yet."
    assert world.swiggy.calls == [] and world.pending.status == PendingActionStatus.PENDING


@pytest.mark.parametrize(("tool", "kwargs"), [*_EVERY_TOOL, (drafts_tools.carry_out, {})],
                         ids=[*_IDS, "confirm_pending"])
async def test_every_live_tool_asks_to_connect_swiggy(world, tool, kwargs):
    world.connected = False
    world.pending = SimpleNamespace(kind="place_food_order", payload={"addressId": "a2"}, status=PendingActionStatus.PENDING)
    assert await run(tool, **kwargs) == "Connect Swiggy first: https://link"
    assert world.swiggy.calls == []


@pytest.mark.parametrize(("tool", "kwargs"), _EVERY_TOOL[:4], ids=_IDS[:4])
async def test_tools_that_need_an_address_say_so(world, tool, kwargs):
    world.swiggy.answers["get_addresses"] = {"data": {"addresses": []}}
    assert "address" in (await run(tool, **kwargs)).lower()
    assert world.swiggy.names() == ["get_addresses"]


@pytest.mark.parametrize(("tool", "kwargs"), _EVERY_TOOL, ids=_IDS)
async def test_any_crash_becomes_an_ordinary_reply(world, tool, kwargs, monkeypatch):
    """A raised exception would leave a tool call with no reply in the saved
    conversation and break every later turn (see the module docstring)."""
    async def boom(*_args, **_kwargs):
        raise RuntimeError("swiggy down")

    monkeypatch.setattr(sw, "authed_swiggy", boom)
    result = await tool.coroutine(config=CONFIG, **kwargs)
    expected = (sw._SAFE_MESSAGE, None) if tool.response_format == "content_and_artifact" else sw._SAFE_MESSAGE
    assert result == expected


# --- address ------------------------------------------------------------------------

async def test_the_default_address_is_used(world):
    await run(sw.search_food, query="biryani")
    assert world.swiggy.calls[1] == ("search_restaurants", {"query": "biryani", "addressId": "a2"}, True)


async def test_without_a_marked_default_the_first_address_is_used(world):
    world.swiggy.answers["get_addresses"] = {"addresses": [{"id": "a1"}, {"id": "a2"}]}   # not nested under data
    assert await sw._default_address(world.swiggy) == ("a1", None)


# --- search, menu, cart ---------------------------------------------------------------

async def test_search_lists_open_restaurants_and_dishes(world):
    world.swiggy.answers["search_restaurants"] = {"data": {
        "restaurants": [
            {"id": "r1", "name": "Meghana", "cuisines": ["Biryani", "Andhra"], "costForTwo": "₹500", "deliveryTimeMinutes": 30},
            {"id": "r2", "name": "Closed Place", "availabilityStatus": "CLOSED"},
        ],
        "dishes": [{"id": "d1", "name": "Chicken Biryani", "restaurantName": "Meghana", "restaurantId": "r1", "price": 320}],
    }}
    text = await run(sw.search_food, query="biryani")
    assert text.splitlines() == [
        "- Meghana (restaurantId: r1) - Biryani, Andhra - ₹500 for two, 30 min",
        "- Dish: Chicken Biryani (menu_item_id: d1, restaurant: Meghana, restaurantId: r1) - ₹320",
    ]


async def test_search_with_nothing_open(world):
    world.swiggy.answers["search_restaurants"] = {"restaurants": [{"name": "Shut", "availabilityStatus": "CLOSED"}]}
    assert await run(sw.search_food, query="sushi") == "No open restaurants or dishes found for 'sushi'."


async def test_the_menu_shows_only_in_stock_items_in_both_layouts(world):
    world.swiggy.answers["get_restaurant_menu"] = {
        "restaurant": {"name": "Meghana", "isOpen": True},
        "categories": [
            {"title": "Biryani", "items": [{"id": "i1", "name": "Chicken", "price": 320}, {"id": "i2", "name": "Gone", "inStock": False}]},
            {"title": "Combos", "subcategories": [{"title": "Lunch", "items": [{"id": "i3", "name": "Thali", "price": 250}]}]},
        ],
    }
    text = await run(sw.get_food_menu, restaurant_id="r1")
    assert text.splitlines() == [
        "Meghana - OPEN", "-- Biryani", "  Chicken (menu_item_id: i1) - ₹320", "-- Lunch", "  Thali (menu_item_id: i3) - ₹250",
    ]
    assert world.swiggy.calls[1][1] == {"restaurantId": "r1", "addressId": "a2"}


async def test_adding_to_the_cart_spends_nothing_and_shows_the_total(world):
    world.swiggy.answers["get_food_cart"] = {"data": {"data": {
        "items": [{"name": "Chicken", "quantity": 2, "total": 640}], "pricing": {"to_pay": 690}}}}   # doubly nested
    text = await run(sw.add_to_food_cart, restaurant_id="r1", restaurant_name="Meghana",
                     items=[{"menu_item_id": "i1", "quantity": 2}, {"menu_item_id": "i3"}])

    _, update, _ = world.swiggy.calls[1]
    assert update["cartItems"] == [{"menu_item_id": "i1", "quantity": 2}, {"menu_item_id": "i3", "quantity": 1}]
    assert update["restaurantId"] == "r1" and update["addressId"] == "a2"
    assert text.splitlines() == ["Chicken x2 - ₹640", "To pay: ₹690"]
    assert "place_food_order" not in world.swiggy.names()


# --- ordering -----------------------------------------------------------------------

def _cart(to_pay):
    return {"data": {"restaurant": {"name": "Meghana"}, "items": [{"name": "Chicken", "quantity": 2}], "pricing": {"to_pay": to_pay}}}


async def test_drafting_an_order_places_nothing(world):
    world.swiggy.answers["get_food_cart"] = _cart(690)
    text = await run(sw.draft_place_food_order)

    assert text.startswith("Ready to order from Meghana: Chicken x2. Total: ₹690 (Cash on delivery).")
    assert world.drafts == [("place_food_order", {"addressId": "a2", "restaurant_name": "Meghana", "to_pay": 690, "payment_method": "Cash"})]
    assert "place_food_order" not in world.swiggy.names()


async def test_an_order_over_the_cap_is_never_drafted(world):
    world.swiggy.answers["get_food_cart"] = _cart(sw._ORDER_CAP_RUPEES + 1)
    text = await run(sw.draft_place_food_order)
    assert "over the ₹1000 limit" in text and world.drafts == []


async def test_an_empty_cart_is_not_drafted(world):
    world.swiggy.answers["get_food_cart"] = {"data": {"items": []}}
    assert "cart is empty" in await run(sw.draft_place_food_order) and world.drafts == []


async def test_confirming_places_the_order_exactly_once(world):
    world.pending = SimpleNamespace(kind="place_food_order", payload={"addressId": "a2", "restaurant_name": "Meghana", "to_pay": 690, "payment_method": "Cash"},
                                    status=PendingActionStatus.PENDING, executed_result=None)
    world.swiggy.answers["place_food_order"] = {"orderId": "o-77", "status": "placed"}
    text = await run(drafts_tools.carry_out)

    assert world.swiggy.calls == [("place_food_order", {"addressId": "a2", "paymentMethod": "Cash"}, False)]   # never retried
    assert text == "Order placed at Meghana - total ₹690. Ask me to track it any time."
    assert world.pending.status == PendingActionStatus.EXECUTED and world.pending.executed_result == {"orderId": "o-77"}
    assert world.commits == 1


async def test_a_pending_payment_is_explained(world):
    world.pending = SimpleNamespace(kind="place_food_order", payload={"addressId": "a2", "restaurant_name": "Meghana"}, status=None, executed_result=None)
    world.swiggy.answers["place_food_order"] = {"data": {"normalizedStatus": "pending"}}
    assert "Payment is pending" in await run(drafts_tools.carry_out)


async def test_confirming_with_nothing_pending_places_nothing(world):
    world.pending = "There's no pending draft food order to confirm."
    assert await run(drafts_tools.carry_out) == "There's no pending draft food order to confirm."
    assert world.swiggy.calls == []


async def test_cancelling_a_drafted_order(world):
    world.pending = SimpleNamespace(kind="place_food_order", payload={}, status=PendingActionStatus.PENDING)
    assert await run(drafts_tools.cancel) == "Cancelled - the order was not placed."
    assert world.pending.status == PendingActionStatus.CANCELLED and world.swiggy.calls == []


# --- tracking -----------------------------------------------------------------------

async def test_tracking_lists_active_orders(world):
    world.swiggy.answers["track_food_order"] = {"data": {"orders": [
        {"title": "Meghana", "orderStatus": "On the way", "subtitle": "Rider is 2 km away", "etaText": "10 min"},
        {"orderStatus": "Preparing"},
    ]}}
    text = await run(sw.track_my_food_order, order_id="o-77")
    assert world.swiggy.calls == [("track_food_order", {"orderId": "o-77"}, True)]
    assert text.splitlines() == ["Meghana: On the way - Rider is 2 km away 10 min", "Order: Preparing -"]


async def test_tracking_with_no_active_orders(world):
    assert await run(sw.track_my_food_order) == "No active Swiggy orders found."
    assert world.swiggy.calls == [("track_food_order", {}, True)]
