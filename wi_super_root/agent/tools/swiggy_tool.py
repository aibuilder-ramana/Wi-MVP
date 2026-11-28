"""Swiggy food ordering - live search/menu/cart reads, plus
place_food_order gated behind an explicit draft/confirm handshake
(same shape as email_tool.py/calendar_tool.py), since it spends real
money on the user's real Swiggy account the moment it's called.

Off by default everywhere (FeatureFlags.swiggy_connectors_enabled +
swiggy_phone_allowlist) - see wi_common/config/__init__.py.

Field-name uncertainty: Swiggy's published tool reference nests some
tools' real payload under a "data" key inside structuredContent,
inconsistently and only documented, never confirmed against a live
call (search_restaurants/get_food_cart/update_food_cart/
track_food_order each nest; get_restaurant_menu/place_food_order appear
not to). _unwrap/_cart_fields below tolerate either shape defensively,
but this needs verifying against one real connected account before
relying on it for the demo video - see scripts/register_swiggy_client.py.

Every tool is wrapped in _safe(): a first real run hit an unhandled
exception (the swiggy_connections table missing mid-rollout) that
propagated out of the tool node entirely, which left that turn's
AIMessage(tool_calls=[...]) with no matching ToolMessage ever written -
LangGraph's checkpoint persists that half-finished state, so EVERY
later turn for that conversation then fails its own history validation
before even reaching the model, permanently (confirmed live
2026-11-19; recovered only by clearing that thread's saved checkpoint
rows directly in Postgres). _safe() exists so any future failure here -
Swiggy being down, a token refresh glitch, a real bug - turns into an
ordinary ToolMessage reply instead of a corrupted conversation.
"""
import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Dict, List, Literal, Optional, ParamSpec, Tuple, overload

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import PendingActionStatus
from wi_common.db.session import db_manager
from wi_super_root.config import get_settings
from wi_super_root.drafts.pending import create_pending_action, other_write_kinds, resolve_pending
from wi_super_root.user.connections.swiggy import SwiggyCaller, authed_swiggy, not_connected_message

logger = logging.getLogger("wi_super_root.agent.tools.swiggy_tool")

_SAFE_MESSAGE = "Sorry, something went wrong talking to Swiggy - please try again in a moment."


_P = ParamSpec("_P")
# What a response_format="content_and_artifact" tool here returns: the
# reply text and an artifact (always None today).
_ArtifactReply = tuple[str, dict[str, Any] | None]


@overload
def _safe(
    as_artifact: Literal[True],
) -> Callable[[Callable[_P, Awaitable[_ArtifactReply]]], Callable[_P, Awaitable[_ArtifactReply]]]: ...
@overload
def _safe(
    as_artifact: Literal[False] = False,
) -> Callable[[Callable[_P, Awaitable[str]]], Callable[_P, Awaitable[str]]]: ...
def _safe(as_artifact: bool = False) -> Callable[[Callable[_P, Awaitable[Any]]], Callable[_P, Awaitable[Any]]]:
    """Catches any exception a wrapped tool raises and turns it into a
    normal reply instead - see this module's own docstring for why that
    matters here specifically. Applied innermost, under @tool, so
    @tool's signature/docstring introspection still sees the real
    function (functools.wraps keeps __wrapped__ pointing at it).
    """
    def decorator(fn: Callable[_P, Awaitable[Any]]) -> Callable[_P, Awaitable[Any]]:
        @functools.wraps(fn)
        async def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> Any:
            try:
                return await fn(*args, **kwargs)
            except Exception:
                logger.exception("swiggy tool %s failed", fn.__name__)
                return (_SAFE_MESSAGE, None) if as_artifact else _SAFE_MESSAGE
        return wrapper
    return decorator


_KIND = "place_food_order"
_OTHER_KINDS = other_write_kinds(_KIND)

# Builders Club's own documented cap on orders placed through it (its
# order-food recipe throws past this) - enforced here too so a user
# never gets a confirmed draft that Swiggy's own API would then reject.
_ORDER_CAP_RUPEES = 1000


def _unwrap(result: Any) -> dict[str, Any]:
    if isinstance(result, dict) and isinstance(result.get("data"), dict):
        data: dict[str, Any] = result["data"]
        return data
    return result if isinstance(result, dict) else {}


def _cart_fields(result: Any) -> dict[str, Any]:
    return _unwrap(_unwrap(result))


def _not_enabled(config: RunnableConfig) -> bool:
    from_number = str(config["configurable"].get("from_number") or "")
    return not get_data_access_settings().feature_flags.swiggy_enabled_for(from_number)


async def _default_address(call_tool: SwiggyCaller) -> tuple[str | None, str | None]:
    result = await call_tool("food", "get_addresses", {})
    data = _unwrap(result)
    addresses = data.get("addresses", [])
    default_id = (data.get("resolution") or {}).get("defaultAddressId")
    if not default_id and addresses:
        default_id = addresses[0].get("id")
    if not default_id:
        return None, None
    line = next((a.get("addressLine") for a in addresses if a.get("id") == default_id), None)
    return default_id, line


@tool(response_format="content_and_artifact")
@_safe(as_artifact=True)
async def search_food(query: str, config: RunnableConfig) -> _ArtifactReply:
    """Search Swiggy for restaurants or dishes matching a free-text query
    (e.g. "biryani", "healthy under 250"). Returns open restaurants and/or
    matching dishes with their ids, for get_food_menu/add_to_food_cart to
    use afterwards.
    """
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet.", None
    user_id = config["configurable"]["user_id"]
    call_tool, connection = await authed_swiggy(user_id)
    if call_tool is None:
        return await not_connected_message(user_id, connection), None

    address_id, _ = await _default_address(call_tool)
    if address_id is None:
        return "Couldn't find a saved delivery address on your Swiggy account - add one in the Swiggy app first.", None

    result = await call_tool("food", "search_restaurants", {"query": query, "addressId": address_id})
    data = _unwrap(result)
    restaurants = [r for r in data.get("restaurants", []) if r.get("availabilityStatus", "OPEN") == "OPEN"]
    dishes = data.get("dishes", [])
    if not restaurants and not dishes:
        return f"No open restaurants or dishes found for '{query}'.", None

    lines = []
    for r in restaurants[:8]:
        lines.append(
            f"- {r.get('name')} (restaurantId: {r.get('id')}) - "
            f"{', '.join(r.get('cuisines', []))} - {r.get('costForTwo', '?')} for two, "
            f"{r.get('deliveryTimeMinutes', '?')} min"
        )
    for d in dishes[:8]:
        lines.append(
            f"- Dish: {d.get('name')} (menu_item_id: {d.get('id')}, "
            f"restaurant: {d.get('restaurantName')}, restaurantId: {d.get('restaurantId')}) - "
            f"₹{d.get('price', '?')}"
        )
    return "\n".join(lines), None


@tool(response_format="content_and_artifact")
@_safe(as_artifact=True)
async def get_food_menu(restaurant_id: str, config: RunnableConfig) -> _ArtifactReply:
    """Get a restaurant's menu (in-stock items with their menu_item_id and
    price) - call this after search_food to see what's actually orderable
    before add_to_food_cart.
    """
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet.", None
    user_id = config["configurable"]["user_id"]
    call_tool, connection = await authed_swiggy(user_id)
    if call_tool is None:
        return await not_connected_message(user_id, connection), None

    address_id, _ = await _default_address(call_tool)
    if address_id is None:
        return "Couldn't find a saved delivery address on your Swiggy account.", None

    result = await call_tool("food", "get_restaurant_menu", {"restaurantId": restaurant_id, "addressId": address_id})
    data = _unwrap(result)
    restaurant = data.get("restaurant", {})
    lines = [f"{restaurant.get('name', restaurant_id)} - {'OPEN' if restaurant.get('isOpen') else 'CLOSED'}"]

    def _item_line(item: dict[str, Any]) -> str | None:
        if not item.get("inStock", True):
            return None
        return f"  {item.get('name')} (menu_item_id: {item.get('id')}) - ₹{item.get('price', '?')}"

    for category in data.get("categories", [])[:10]:
        if "items" in category:
            lines.append(f"-- {category.get('title')}")
            lines.extend(filter(None, (_item_line(item) for item in category.get("items", [])[:10])))
        else:
            for sub in category.get("subcategories", [])[:5]:
                lines.append(f"-- {sub.get('title')}")
                lines.extend(filter(None, (_item_line(item) for item in sub.get("items", [])[:10])))
    return "\n".join(lines), None


@tool(response_format="content_and_artifact")
@_safe(as_artifact=True)
async def add_to_food_cart(
    restaurant_id: str, restaurant_name: str, items: list[dict[str, Any]], config: RunnableConfig,
) -> _ArtifactReply:
    """Add items to the real Swiggy cart for this restaurant - no money is
    spent by this call, only draft_place_food_order/confirm_place_food_order
    do that. `items` is a list of {"menu_item_id": str, "quantity": int}
    from get_food_menu's output. Switching restaurants flushes any
    existing cart (Swiggy only allows one restaurant's items at a time).
    """
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet.", None
    user_id = config["configurable"]["user_id"]
    call_tool, connection = await authed_swiggy(user_id)
    if call_tool is None:
        return await not_connected_message(user_id, connection), None

    address_id, _ = await _default_address(call_tool)
    if address_id is None:
        return "Couldn't find a saved delivery address on your Swiggy account.", None

    cart_items = [{"menu_item_id": item["menu_item_id"], "quantity": item.get("quantity", 1)} for item in items]
    await call_tool("food", "update_food_cart", {
        "restaurantId": restaurant_id, "restaurantName": restaurant_name,
        "addressId": address_id, "cartItems": cart_items,
    })
    cart = await call_tool("food", "get_food_cart", {"addressId": address_id, "restaurantName": restaurant_name})
    fields = _cart_fields(cart)
    pricing = fields.get("pricing", {})
    lines = [f"{it.get('name')} x{it.get('quantity')} - ₹{it.get('total', '?')}" for it in fields.get("items", [])]
    lines.append(f"To pay: ₹{pricing.get('to_pay', '?')}")
    return "\n".join(lines), None


@tool
@_safe()
async def draft_place_food_order(config: RunnableConfig) -> str:
    """Draft placing the current Swiggy cart as a real order. This does
    NOT place it - it only reads the cart, checks it against a safety
    cap, and asks the user to confirm. Only call confirm_place_food_order
    after the user has explicitly confirmed (e.g. replied "yes") in their
    very next message.
    """
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet."
    user_id = config["configurable"]["user_id"]
    call_tool, connection = await authed_swiggy(user_id)
    if call_tool is None:
        return await not_connected_message(user_id, connection)

    address_id, _ = await _default_address(call_tool)
    if address_id is None:
        return "Couldn't find a delivery address to check out with."

    cart = await call_tool("food", "get_food_cart", {"addressId": address_id})
    fields = _cart_fields(cart)
    items = fields.get("items") or []
    pricing = fields.get("pricing")
    if not items or not pricing:
        return "Your Swiggy cart is empty - add something with add_to_food_cart first."

    to_pay = pricing.get("to_pay")
    if to_pay is not None and to_pay > _ORDER_CAP_RUPEES:
        return (
            f"This order totals ₹{to_pay}, which is over the ₹{_ORDER_CAP_RUPEES} limit "
            f"I can place for you - check out in the Swiggy app directly for an order this size."
        )

    restaurant_name = (fields.get("restaurant") or {}).get("name", "the restaurant")
    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _KIND, {
        "addressId": address_id, "restaurant_name": restaurant_name,
        "to_pay": to_pay, "payment_method": "Cash",
    }, ttl)

    items_desc = ", ".join(f"{it.get('name')} x{it.get('quantity')}" for it in items)
    return (
        f"Ready to order from {restaurant_name}: {items_desc}. "
        f"Total: ₹{to_pay} (Cash on delivery).\n"
        f"Reply 'yes' to place it, or tell me what to change."
    )


@tool(response_format="content_and_artifact")
@_safe(as_artifact=True)
async def confirm_place_food_order(config: RunnableConfig) -> _ArtifactReply:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, place it, go ahead) to a food order you just drafted with
    draft_place_food_order. Actually places the real order - not
    retried automatically on failure, since Swiggy does not de-duplicate
    this call.
    """
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet.", None
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "food order", "calendar event", "confirm", check_expiry=True,
        )
        if isinstance(action, str):
            return action, None

        call_tool, connection = await authed_swiggy(user_id)
        if call_tool is None:
            return await not_connected_message(user_id, connection), None

        result = await call_tool("food", "place_food_order", {
            "addressId": action.payload["addressId"],
            "paymentMethod": action.payload.get("payment_method", "Cash"),
        }, retryable=False)
        order = _unwrap(result)

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"orderId": order.get("orderId")}
        restaurant_name = action.payload["restaurant_name"]
        to_pay = action.payload.get("to_pay")
        await session.commit()

    status = order.get("normalizedStatus", order.get("status"))
    if status == "pending":
        return "Payment is pending - complete it in the Swiggy app, then ask me to track the order.", None
    return f"Order placed at {restaurant_name} - total ₹{to_pay}. Ask me to track it any time.", None


@tool
@_safe()
async def cancel_place_food_order(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted food order
    (no, cancel, don't order it)."""
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet."
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "food order", "calendar event", "cancel", check_expiry=False,
        )
        if isinstance(action, str):
            return action
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the order was not placed."


@tool(response_format="content_and_artifact")
@_safe(as_artifact=True)
async def track_my_food_order(config: RunnableConfig, order_id: str | None = None) -> _ArtifactReply:
    """Track the status of a placed Swiggy order. Omit order_id to see
    all currently-active orders."""
    if _not_enabled(config):
        return "Food ordering isn't turned on for this number yet.", None
    user_id = config["configurable"]["user_id"]
    call_tool, connection = await authed_swiggy(user_id)
    if call_tool is None:
        return await not_connected_message(user_id, connection), None

    args = {"orderId": order_id} if order_id else {}
    result = await call_tool("food", "track_food_order", args)
    data = _unwrap(result)
    orders = data.get("orders", [])
    if not orders:
        return "No active Swiggy orders found.", None
    lines = [
        f"{o.get('title', 'Order')}: {o.get('orderStatus', '?')} - {o.get('subtitle', '')} {o.get('etaText', '')}".strip()
        for o in orders
    ]
    return "\n".join(lines), None
