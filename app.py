import base64
from datetime import datetime, timedelta

import streamlit as st

from poolit.costs import allocate_delivery
from poolit.db import (
    MENU_CATEGORIES,
    PAYMENT_WINDOW_MINUTES,
    authenticate_chat_member,
    change_pool_status,
    continue_waiting,
    convert_to_solo_order,
    create_pool,
    get_cart_details,
    get_chat_snapshot,
    get_member_cart,
    get_member_menu_lines,
    get_menu_items,
    get_pool,
    get_solo_order_offer,
    get_solo_order_items,
    get_restaurant,
    get_restaurants,
    init_db,
    join_pool,
    leave_pool,
    list_member_orders,
    list_chat_pools,
    list_pools,
    mark_payment_complete,
    process_expired_participants,
    remove_order,
    save_member_cart,
    send_chat_message,
)
from poolit.recommendations import recommend


LOCALITY_CENTERS = {
    "Central": (12.9718, 77.5948),
    "South Campus": (12.9355, 77.6245),
    "North Park": (13.0150, 77.5920),
}

SHOWCASE_POOLS = [
    {"name": "Lunch Around the Corner", "restaurant": "Green Bowl", "model": "Same restaurant", "members": 3, "total": 985, "delivery_share": 16, "eta": 32, "food": "Paneer bowls, dum dum biryani", "art": "🥗"},
    {"name": "Friday Pizza Table", "restaurant": "Pizza Corner", "model": "Same restaurant", "members": 2, "total": 740, "delivery_share": 24, "eta": 38, "food": "Farmhouse pizza, garlic knots", "art": "🍕"},
    {"name": "Campus Dinner Group", "restaurant": "Spice Route", "model": "Multi-restaurant", "members": 4, "total": 1460, "delivery_share": 15, "eta": 45, "food": "Biryani, curries and drinks", "art": "🍛"},
]


def participation_label(row):
    participation = row["participation_status"]
    payment = row["payment_status"]
    if participation == "Solo Order" and payment == "Refund Pending":
        return "Solo Order · group refund pending"
    if participation == "Cancelled" and payment == "Refund Pending":
        return "Refund Pending"
    if participation != "Joined":
        return participation
    return f"Joined · {payment}"


def normalize_pool_search(saved_search, fallback_arrival_time=None):
    """Upgrade a prior Streamlit session search to the current discovery shape."""
    if not isinstance(saved_search, dict):
        return None
    search = dict(saved_search)
    profile = search.get("profile")
    if not isinstance(profile, dict):
        profile = {}
    else:
        profile = dict(profile)

    locality = search.get("locality") or search.get("area")
    if locality not in LOCALITY_CENTERS:
        try:
            coordinates = (float(profile["latitude"]), float(profile["longitude"]))
        except (KeyError, TypeError, ValueError):
            coordinates = None
        if coordinates:
            nearest = min(LOCALITY_CENTERS.items(), key=lambda item:
                          (item[1][0] - coordinates[0]) ** 2 + (item[1][1] - coordinates[1]) ** 2)
            distance_squared = ((nearest[1][0] - coordinates[0]) ** 2
                                + (nearest[1][1] - coordinates[1]) ** 2)
            locality = nearest[0] if distance_squared <= 0.0025 else None
    if locality not in LOCALITY_CENTERS:
        return None

    max_arrival_time = search.get("max_arrival_time") or profile.get("max_arrival_time") or fallback_arrival_time
    if isinstance(max_arrival_time, str):
        try:
            max_arrival_time = datetime.fromisoformat(max_arrival_time)
        except ValueError:
            return None
    required_profile = ("latitude", "longitude", "budget", "restaurant", "model")
    if max_arrival_time is None or any(key not in profile for key in required_profile):
        return None
    profile["max_arrival_time"] = max_arrival_time
    search.update({
        "locality": locality,
        "name": search.get("name") or profile.get("name") or "You",
        "address": search.get("address") or "",
        "max_arrival_time": max_arrival_time,
        "profile": profile,
    })
    return search


def _at_or_after(selected_time, reference=None):
    reference = reference or datetime.now()
    candidate = datetime.combine(reference.date(), selected_time)
    while candidate <= reference:
        candidate += timedelta(days=1)
    return candidate


def _artwork_data(emoji, background="#fff0e3"):
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">
    <defs><linearGradient id="g" x1="0" x2="1" y1="0" y2="1"><stop stop-color="{background}"/><stop offset="1" stop-color="#fffaf2"/></linearGradient></defs>
    <rect width="640" height="360" rx="34" fill="url(#g)"/><circle cx="520" cy="85" r="48" fill="#ffffff" opacity=".55"/>
    <circle cx="112" cy="286" r="68" fill="#ffffff" opacity=".42"/><text x="320" y="222" text-anchor="middle" font-size="154">{emoji}</text></svg>'''
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def render_art(emoji, background="#fff0e3", alt="Food image"):
    uri = _artwork_data(emoji, background)
    st.markdown(f'<img class="poolit-art" src="{uri}" alt="{alt}">', unsafe_allow_html=True)


def render_menu_picker(restaurant, cart_key, instance_key):
    """Render catalog-backed category tabs; cart contains only menu IDs and quantities."""
    cart = st.session_state.setdefault(cart_key, {})
    category_tabs = st.tabs(MENU_CATEGORIES)
    for category, tab in zip(MENU_CATEGORIES, category_tabs):
        with tab:
            menu_items = get_menu_items(restaurant["id"], category)
            if not menu_items:
                st.info(f"No {category.lower()} on this restaurant's menu yet.")
                continue
            columns = st.columns(2)
            category_key = category.lower().replace(" ", "_")
            for index, item in enumerate(menu_items):
                with columns[index % 2].container(border=True):
                    render_art(item["artwork"], "#fff0e3" if index % 2 == 0 else "#f4f0df", item["name"])
                    st.markdown(f"#### {item['name']}")
                    st.caption(item["description"])
                    st.markdown(f"**₹{item['price']:.0f}**")
                    widget_context = f"{instance_key}_{cart_key}_restaurant_{restaurant['id']}_{category_key}_item_{item['id']}"
                    quantity = st.number_input("Quantity", min_value=1, max_value=20, value=1, step=1, key=f"{widget_context}_quantity")
                    if st.button("Add to cart", key=f"{widget_context}_add", type="primary", use_container_width=True):
                        cart[item["id"]] = min(20, int(cart.get(item["id"], 0)) + int(quantity))
    return cart


def render_cart(cart_key, *, instance_key, removable=True):
    cart = st.session_state.setdefault(cart_key, {})
    details = get_cart_details(cart)
    st.markdown("#### Your order")
    if not details:
        st.caption("Your cart is empty. Add a menu item to get started.")
        return 0.0
    total = 0.0
    for item in details:
        name_col, quantity_col, price_col, remove_col = st.columns([2.2, .7, .8, .7])
        name_col.write(item["name"])
        quantity_col.write(f"× {item['quantity']}")
        price_col.write(f"₹{item['line_total']:.2f}")
        total += item["line_total"]
        if removable and remove_col.button("Remove", key=f"{instance_key}_{cart_key}_remove_item_{item['id']}"):
            cart.pop(item["id"], None)
            st.rerun()
    st.markdown(f"**Food total · ₹{total:.2f}**")
    return total

st.set_page_config(page_title="PoolIt | Order together", page_icon="🍊", layout="wide")
init_db()

st.markdown("""
<style>
:root { --cream:#fffaf2; --paper:#ffffff; --ink:#28231f; --muted:#71685f; --orange:#e76d27; --orange-dark:#b94d13; --peach:#fff0e3; --line:#efe4d7; --green:#32694b; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stMainBlockContainer"] { background:var(--cream)!important; color:var(--ink)!important; }
.stApp { font-family:Inter,'Segoe UI',Arial,sans-serif; }
.stSidebar, [data-testid="stSidebar"] > div { background:#fff7ed!important; color:var(--ink)!important; }
.block-container { max-width:1280px; padding:1.6rem 2rem 3rem; }
h1,h2,h3 { color:var(--ink)!important; font-family:Inter,'Segoe UI',Arial,sans-serif!important; letter-spacing:-.035em; }
p, label, .stMarkdown, [data-testid="stCaptionContainer"] { color:var(--ink); }
[data-testid="stCaptionContainer"] { color:var(--muted)!important; }
.poolit-hero { display:flex; align-items:center; justify-content:space-between; gap:1.5rem; padding:1.35rem 1.6rem; margin-bottom:1rem; border:1px solid #f1dfcc; border-radius:22px; background:linear-gradient(115deg,#fff4e7 0%,#fffaf2 55%,#ffe6d1 100%); }
.poolit-brand { font-family:Inter,'Segoe UI',Arial,sans-serif; font-size:2.05rem; font-weight:800; letter-spacing:-.06em; color:#27211c; line-height:1; }
.poolit-brand span { color:var(--orange); }
.poolit-tag { color:#65594e; font-size:.95rem; margin-top:.45rem; }
.poolit-art { display:block; width:100%; aspect-ratio:16 / 9; object-fit:cover; border-radius:14px; margin:.15rem 0 .6rem; }
.poolit-hero-note { color:#75340e; background:#fff; border:1px solid #f6d4b7; border-radius:999px; padding:.55rem .9rem; font-weight:700; white-space:nowrap; }
[data-testid="stTabs"] [role="tablist"] { gap:.45rem; border-bottom:1px solid var(--line); }
[data-testid="stTabs"] button[role="tab"] { color:#65594e; font-weight:700; border-radius:11px 11px 0 0; padding:.8rem 1rem; }
[data-testid="stTabs"] button[role="tab"][aria-selected="true"] { color:var(--orange-dark); background:#fff1e5; border-bottom:3px solid var(--orange); }
[data-testid="stVerticalBlockBorderWrapper"] { background:var(--paper); border:1px solid var(--line); border-radius:18px; box-shadow:0 5px 18px rgba(70,48,26,.045); }
[data-testid="stMetric"] { background:#fff7ed; border:1px solid #f3e5d6; border-radius:14px; padding:.72rem .85rem; }
[data-testid="stMetricLabel"] { color:#65594e!important; }
[data-testid="stMetricValue"] { color:#2d261f!important; font-family:Inter,'Segoe UI',Arial,sans-serif; font-size:1.45rem!important; }
.stButton button, .stFormSubmitButton button { border-radius:11px; font-weight:700; min-height:2.65rem; }
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primary"] { background:var(--orange); border-color:var(--orange); color:#fff; }
.stButton button[kind="primary"]:hover, .stFormSubmitButton button[kind="primary"]:hover { background:var(--orange-dark); border-color:var(--orange-dark); color:#fff; }
input, textarea, [data-baseweb="select"], [data-baseweb="select"] > div { border-radius:10px!important; background-color:#fff!important; color:var(--ink)!important; border-color:#dfd2c4!important; }
input::placeholder, textarea::placeholder { color:#71685f!important; opacity:1; }
[data-testid="stAlert"], [data-testid="stAlert"] > div { background:#fff7ed!important; color:var(--ink)!important; border-color:#f0dfcd!important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] span { color:var(--ink)!important; }
[data-baseweb="popover"], [data-baseweb="popover"] > div, [data-baseweb="menu"], [role="listbox"] { background:#fff!important; color:var(--ink)!important; }
[role="option"], [role="option"] *, [role="listbox"] * { background-color:#fff!important; color:var(--ink)!important; }
[role="option"][aria-selected="true"], [role="option"][aria-selected="true"] * { background-color:#fff1e5!important; color:var(--ink)!important; }
[data-testid="stExpander"] { background:#fffdf9; border:1px solid var(--line); border-radius:13px; }
.eyebrow { color:var(--orange-dark); text-transform:uppercase; letter-spacing:.11em; font-size:.72rem; font-weight:800; }
.section-note { color:var(--muted); margin-top:-.55rem; margin-bottom:1rem; }
@media (max-width: 720px) { .block-container{padding:1rem .8rem 2rem}.poolit-hero{align-items:flex-start;flex-direction:column}.poolit-hero-note{white-space:normal} [data-testid="stTabs"] button[role="tab"]{padding:.65rem .45rem;font-size:.82rem} }
</style>
<div class="poolit-hero">
  <div><div class="poolit-brand">🍊 pool<span>it</span></div><div class="poolit-tag">Order together. Save together. Good food, shared delivery.</div></div>
  <div class="poolit-hero-note">Your neighborhood, around the table</div>
</div>
""", unsafe_allow_html=True)

if st.session_state.get("poolit_notice"):
    st.success(st.session_state.pop("poolit_notice"))
if st.session_state.get("poolit_key_notice"):
    st.warning("Save this private chat access key now. It is shown once, cannot be recovered, and must not be posted in chat.")
    st.code(st.session_state.pop("poolit_key_notice"), language=None)


@st.fragment(run_every="15s")
def render_participant_commitment_prompts():
    """Poll persisted deadlines and show wait choices only to the local member session."""
    process_expired_participants()
    memberships = list(st.session_state.get("poolit_memberships", {}).values())
    for member in memberships:
        try:
            offer = get_solo_order_offer(member["pool_id"], member["member_id"], member["access_key"])
        except PermissionError:
            st.session_state.get("poolit_memberships", {}).pop(member["pool_id"], None)
            if (st.session_state.get("poolit_active_chat") or {}).get("member_id") == member["member_id"]:
                st.session_state.pop("poolit_active_chat", None)
            continue
        if not offer["due"]:
            continue
        with st.container(border=True):
            st.subheader("Still waiting for your group order?")
            if offer["eligible"]:
                st.write("You have waited 10 minutes since joining without a confirmed group arrangement. Your restaurant and selected food are available for a solo order.")
                st.caption(f"Current solo estimate · food ₹{offer['food_subtotal']:.2f} + delivery ₹{offer['delivery_fee']:.2f} = ₹{offer['food_subtotal'] + offer['delivery_fee']:.2f}")
            else:
                st.info(offer["reason"])
            wait_col, solo_col, cancel_col = st.columns(3)
            if wait_col.button("Continue Waiting · 5 min", key=f"commit_wait_{member['pool_id']}_{member['member_id']}", use_container_width=True):
                try:
                    continue_waiting(member["pool_id"], member["member_id"], member["access_key"])
                    st.rerun()
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
            if offer["eligible"] and solo_col.button("Switch to Solo Order", key=f"commit_solo_{member['pool_id']}_{member['member_id']}", type="primary", use_container_width=True):
                try:
                    solo_id = convert_to_solo_order(member["pool_id"], member["member_id"], member["access_key"])
                    st.session_state["poolit_notice"] = f"Solo order #{solo_id} created. Your group reservation was released; see its cost breakdown in My Orders."
                    st.session_state.get("poolit_memberships", {}).pop(member["pool_id"], None)
                    if (st.session_state.get("poolit_active_chat") or {}).get("member_id") == member["member_id"]:
                        st.session_state.pop("poolit_active_chat", None)
                    st.rerun()
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
            if cancel_col.button("Cancel Participation", key=f"commit_cancel_{member['pool_id']}_{member['member_id']}", use_container_width=True):
                try:
                    leave_pool(member["pool_id"], member["member_id"], member["access_key"])
                    st.session_state.get("poolit_memberships", {}).pop(member["pool_id"], None)
                    if (st.session_state.get("poolit_active_chat") or {}).get("member_id") == member["member_id"]:
                        st.session_state.pop("poolit_active_chat", None)
                    st.session_state["poolit_notice"] = "Participation cancelled. No monetary penalty was applied; any demo payment is marked Refund Pending."
                    st.rerun()
                except PermissionError as error:
                    st.error(str(error))


render_participant_commitment_prompts()


@st.fragment(run_every="5s")
def render_pool_chat(pool_id: int, member_id: int, access_key: str, instance_key: str):
    """Poll an authenticated pool room and provide its member-only actions."""
    try:
        pool, members, messages = get_chat_snapshot(pool_id, member_id, access_key)
    except PermissionError as error:
        st.error(str(error))
        return
    if not pool:
        st.error("This pool no longer exists.")
        return

    deadline = datetime.fromisoformat(pool["deadline"])
    arrival_time = datetime.fromisoformat(pool["arrival_time"])
    left, side = st.columns([1.8, 1], gap="large")
    with left:
        st.subheader(f"💬 {pool['name']}")
        st.caption(f"{pool['model']} · {pool['restaurant']} · {pool['area']} · join by {deadline.strftime('%b %d, %I:%M %p')} · expected arrival {arrival_time.strftime('%b %d, %I:%M %p')}")
        with st.container(border=True):
            st.markdown("**Pool conversation** · refreshes every 5 seconds")
            for message in messages:
                timestamp = datetime.fromisoformat(message["created_at"]).strftime("%b %d · %I:%M %p")
                if message["kind"] == "system":
                    with st.chat_message("assistant", avatar="🔔"):
                        st.caption(f"PoolIt system · {timestamp}")
                        st.text(message["content"])
                else:
                    role = "user" if message["member_id"] == member_id else "assistant"
                    with st.chat_message(role):
                        st.caption(f"{message['sender_name']} · {timestamp}")
                        st.text(message["content"])
            with st.form(f"chat_send_{instance_key}_{pool_id}", clear_on_submit=True):
                text = st.text_area("Message", max_chars=1200, height=78, placeholder="Talk about menu choices, timing, or delivery instructions. Don't share payment credentials.", key=f"{instance_key}_chat_message_{pool_id}")
                send = st.form_submit_button("Send message", type="primary", use_container_width=True, key=f"{instance_key}_chat_submit_{pool_id}")
            if send:
                try:
                    send_chat_message(pool_id, member_id, access_key, text)
                    st.rerun()
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
    with side:
        st.markdown("#### Pool details")
        st.metric("Combined food total", f"₹{sum(float(m['subtotal']) for m in members):.2f}")
        st.metric("Delivery estimate", f"₹{pool['delivery_fee']:.2f}")
        st.metric("Order status", pool["status"].title())
        active_members = [m for m in members if m["participation_status"] == "Joined"]
        paid_count = sum(m["payment_status"] == "Paid" for m in active_members)
        pending_count = sum(m["payment_status"] == "Payment Pending" for m in active_members)
        st.caption(f"Participants · {paid_count} paid · {pending_count} payment pending")
        st.markdown("**Members and orders**")
        for person in members:
            order_text = person["items"] or "No food selection yet"
            st.caption(f"👤 {person['name']} · {participation_label(person)} · {order_text} · ₹{person['subtotal']:.2f}")
        st.caption("Delivery instructions and restaurant choices are fine to discuss here. Never post card numbers, passwords, or payment credentials.")
        my_status = next((m for m in members if m["id"] == member_id), None)
        if my_status and my_status["payment_status"] == "Payment Pending":
            due_at = datetime.fromisoformat(my_status["payment_due_at"])
            st.caption(f"Payment confirmation deadline · {due_at.strftime('%I:%M:%S %p')} (within {PAYMENT_WINDOW_MINUTES} minutes of joining). Demo only; no money is charged.")
            if st.button("Mark my payment complete · demo", key=f"{instance_key}_paid_{pool_id}", use_container_width=True):
                try:
                    mark_payment_complete(pool_id, member_id, access_key)
                    st.rerun()
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
        elif my_status and my_status["payment_status"] == "Paid":
            st.success("Paid · demo simulation. No money was charged.")
        if pool["status"] != "closed" and my_status:
            status_options = ["confirmed", "preparing", "ready", "delivered"]
            new_status = st.selectbox("Update order status", status_options, key=f"{instance_key}_status_select_{pool_id}")
            if st.button("Post status update", key=f"{instance_key}_status_post_{pool_id}", use_container_width=True):
                try:
                    change_pool_status(pool_id, member_id, access_key, new_status)
                    st.rerun()
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
            menu_restaurants = get_restaurants(pool["area"])
            if pool["model"] == "Same restaurant":
                menu_restaurants = [row for row in get_restaurants() if row["name"] == pool["restaurant"]]
            if pool["status"] == "open" and menu_restaurants:
                with st.expander("Add food from this pool's menu"):
                    chat_restaurant = st.selectbox("Restaurant", [r["id"] for r in menu_restaurants], format_func=lambda rid: next(r["name"] for r in menu_restaurants if r["id"] == rid), key=f"{instance_key}_chat_restaurant_{pool_id}")
                    category = st.selectbox("Menu category", MENU_CATEGORIES, key=f"{instance_key}_chat_category_{pool_id}")
                    menu = get_menu_items(chat_restaurant, category)
                    if menu:
                        chosen_item = st.selectbox("Food item", [row["id"] for row in menu], format_func=lambda item_id: next(f"{row['name']} · ₹{row['price']:.0f}" for row in menu if row["id"] == item_id), key=f"{instance_key}_chat_item_{pool_id}")
                        quantity = st.number_input("Quantity", min_value=1, max_value=20, value=1, key=f"{instance_key}_chat_qty_{pool_id}")
                        if st.button("Add selected food", key=f"{instance_key}_chat_add_food_{pool_id}", type="primary"):
                            try:
                                cart = get_member_cart(pool_id, member_id, access_key)
                                cart[chosen_item] = min(20, cart.get(chosen_item, 0) + quantity)
                                save_member_cart(pool_id, member_id, access_key, cart)
                                st.rerun()
                            except (PermissionError, ValueError) as error:
                                st.error(str(error))
                    else:
                        st.info("No menu items in this category.")
                    for line in get_member_menu_lines(pool_id, member_id, access_key):
                        line_col, remove_col = st.columns([2, 1])
                        line_col.caption(f"{line['name']} × {line['quantity']} · ₹{line['unit_price'] * line['quantity']:.2f}")
                        if remove_col.button("Remove item", key=f"{instance_key}_chat_remove_{pool_id}_{line['menu_item_id']}"):
                            try:
                                cart = get_member_cart(pool_id, member_id, access_key)
                                cart.pop(line["menu_item_id"], None)
                                save_member_cart(pool_id, member_id, access_key, cart)
                                st.rerun()
                            except (PermissionError, ValueError) as error:
                                st.error(str(error))
            if pool["status"] == "open" and any(person["id"] == member_id and (person["items"] or person["subtotal"]) for person in members):
                if st.button("Remove my food selection", key=f"{instance_key}_remove_order_{pool_id}", use_container_width=True):
                    try:
                        remove_order(pool_id, member_id, access_key)
                        st.rerun()
                    except (PermissionError, ValueError) as error:
                        st.error(str(error))
            if st.button("Cancel / leave this pool", key=f"{instance_key}_leave_{pool_id}", use_container_width=True):
                try:
                    leave_pool(pool_id, member_id, access_key)
                    st.session_state.pop("poolit_active_chat", None)
                    st.session_state.get("poolit_memberships", {}).pop(pool_id, None)
                    st.session_state["poolit_notice"] = f"You cancelled your participation in {pool['name']}. Any demo payment is marked Refund Pending; no real refund or payment was processed."
                    st.rerun()
                except PermissionError as error:
                    st.error(str(error))
        elif my_status and st.button("Cancel / leave this pool", key=f"{instance_key}_leave_closed_{pool_id}", use_container_width=True):
            try:
                leave_pool(pool_id, member_id, access_key)
                st.session_state.pop("poolit_active_chat", None)
                st.session_state.get("poolit_memberships", {}).pop(pool_id, None)
                st.session_state["poolit_notice"] = f"You cancelled your participation in {pool['name']}. Any demo payment is marked Refund Pending; no real refund or payment was processed."
                st.rerun()
            except PermissionError as error:
                st.error(str(error))

pools = list_pools()
discover_tab, create_tab, orders_tab, chat_tab, how_tab = st.tabs(
    ["Discover", "Create Pool", "My Orders", "Pool Chat", "How It Works"]
)

with discover_tab:
    st.markdown('<div class="eyebrow">Good food travels better together</div>', unsafe_allow_html=True)
    st.title("Find a pool that fits your plans")
    st.markdown('<div class="section-note">Explore active neighborhood orders, compare the shared costs, and add your meal.</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.subheader("Get matched to a pool")
        with st.form("match_form"):
            a, b, c = st.columns([1, 1, 1.2])
            user_name = a.text_input("Your name", "You")
            model_choice = b.selectbox("Pooling style", ["Same restaurant", "Multi-restaurant"])
            locality = c.selectbox("Your locality", list(LOCALITY_CENTERS))
            address = st.text_input("Street, building or nearby landmark (optional)")
            restaurant_choices = get_restaurants()
            restaurant = st.selectbox("Restaurant preference", [r["name"] for r in restaurant_choices])
            d, e, f = st.columns([1, 1, 1])
            budget = d.number_input("Food budget (₹)", min_value=0.0, value=250.0, step=25.0)
            latest_time = e.time_input("Latest arrival", value=(datetime.now() + timedelta(hours=1)).time().replace(second=0, microsecond=0))
            find = st.form_submit_button("Show recommended pools", type="primary", use_container_width=True)
    if find:
        max_arrival_time = _at_or_after(latest_time)
        latitude, longitude = LOCALITY_CENTERS[locality]
        st.session_state["my_orders_name"] = user_name
        st.session_state["poolit_search"] = {
            "name": user_name,
            "address": address,
            "locality": locality,
            "max_arrival_time": max_arrival_time,
            "profile": {"latitude": latitude, "longitude": longitude, "budget": budget, "restaurant": restaurant, "model": model_choice, "max_arrival_time": max_arrival_time},
        }
    saved_search = st.session_state.get("poolit_search")
    search = normalize_pool_search(saved_search, _at_or_after(latest_time)) if saved_search else None
    if saved_search and search is None:
        st.info("Your saved pool search needs refreshing. Submit the discovery form again to continue.")
    if search:
        st.session_state["poolit_search"] = search
        current_pools = list_pools()
        recs = recommend(search["profile"], current_pools)
        st.subheader(f"Pools near {search['locality']}")
        if not recs:
            st.info("No pools arrive by your latest acceptable time and match the other preferences. Try a later time or create a pool.")
            st.markdown("### Sample pools for the team demo")
            st.caption("Display-only examples to show how shared orders look. These sample pools are not live and cannot be joined.")
            preview_columns = st.columns(len(SHOWCASE_POOLS))
            for preview_col, preview in zip(preview_columns, SHOWCASE_POOLS):
                with preview_col.container(border=True):
                    render_art(preview["art"], "#fff0e3", preview["restaurant"])
                    st.markdown(f"#### {preview['name']}")
                    st.caption(f"{preview['restaurant']} · {search['locality']} · {preview['model']}")
                    count_col, value_col = st.columns(2)
                    count_col.metric("Members", preview["members"])
                    value_col.metric("Food total", f"₹{preview['total']:.0f}")
                    st.write(f"{preview['food']} · around {preview['eta']} min")
                    st.caption(f"Example delivery share · ₹{preview['delivery_share']} · Demo preview")
        for rec in recs:
            p = rec["pool"]
            with st.container(border=True):
                title_col, members_col, value_col, time_col = st.columns([2.2, .8, 1, 1])
                title_col.markdown(f"### {p['name']}")
                title_col.caption(f"{p['restaurant']} · {p['area']}")
                members_col.metric("Members", p["member_count"])
                value_col.metric("Food total", f"₹{p['total_subtotal']:.0f}")
                arrival = datetime.fromisoformat(p["arrival_time"])
                time_col.metric("Expected arrival", arrival.strftime("%b %d · %I:%M %p"))
                badge = "🍽️ Same restaurant" if p["model"] == "Same restaurant" else "🧭 Multi-restaurant · shared area"
                st.markdown(f"**{badge}**  ·  Join by {datetime.fromisoformat(p['deadline']).strftime('%b %d, %I:%M %p')}  ·  Delivery ₹{p['delivery_fee']:.0f}")
                st.caption(f"{rec['reason']} · compatible with your latest arrival of {search['max_arrival_time'].strftime('%I:%M %p')}")
                with st.expander("View member shares and order from the menu"):
                    _, members = get_pool(p["id"])
                    split = allocate_delivery(members, p["delivery_fee"])
                    st.markdown("**Who's in**")
                    for member, row in zip(members, split):
                        st.write(f"{row['name']} · {participation_label(member)} · {row['items'] or 'Still choosing'} · food ₹{row['subtotal']:.2f} · delivery ₹{row['delivery_share']:.2f} · total ₹{row['total']:.2f}")
                    st.caption("Delivery is split by each person's food subtotal. Savings estimate compares your share with paying the full delivery fee alone.")
                    if p["model"] == "Same restaurant":
                        join_restaurant = next((r for r in get_restaurants() if r["name"] == p["restaurant"]), None)
                        if join_restaurant is None:
                            st.warning("This restaurant is not currently listed in the menu.")
                        else:
                            st.markdown(f"**Order from {join_restaurant['name']}**")
                            render_menu_picker(join_restaurant, f"join_cart_{p['id']}", f"discover_same_pool_{p['id']}_restaurant_{join_restaurant['id']}")
                    else:
                        join_restaurants = get_restaurants(p["area"])
                        if not join_restaurants:
                            st.info("No restaurants are listed for this fulfilment area yet.")
                            continue
                        restaurant_id = st.selectbox("Choose a restaurant", [r["id"] for r in join_restaurants], format_func=lambda rid: next(r["name"] for r in join_restaurants if r["id"] == rid), key=f"join_restaurant_{p['id']}")
                        join_restaurant = get_restaurant(restaurant_id)
                        render_menu_picker(join_restaurant, f"join_cart_{p['id']}", f"discover_multi_pool_{p['id']}_restaurant_{join_restaurant['id']}")
                    cart_key = f"join_cart_{p['id']}"
                    cart_context = f"discover_pool_{p['id']}"
                    cart_total = render_cart(cart_key, instance_key=cart_context)
                    if st.button(f"Join {p['name']}", key=f"join_pool_{p['id']}", type="primary", use_container_width=True):
                        if not search["name"].strip():
                            st.error("Enter your name to join this pool.")
                        elif cart_total <= 0:
                            st.error("Add at least one menu item before joining.")
                        else:
                            try:
                                member_id, access_key = join_pool(p["id"], search["name"], st.session_state.get(cart_key, {}), search["address"], search["max_arrival_time"])
                                active_member = {"pool_id": p["id"], "member_id": member_id, "name": search["name"], "access_key": access_key}
                                st.session_state["poolit_active_chat"] = active_member
                                st.session_state.setdefault("poolit_memberships", {})[p["id"]] = active_member
                                st.session_state["my_orders_name"] = search["name"]
                                st.session_state["poolit_key_notice"] = access_key
                                st.session_state["poolit_notice"] = f"You joined {p['name']}. Your menu order is in the pool."
                                st.rerun()
                            except (PermissionError, ValueError) as error:
                                st.error(str(error))
    else:
        st.info("Set your locality and latest acceptable arrival above to see compatible pools.")

with create_tab:
    st.markdown('<div class="eyebrow">A simple three-step setup</div>', unsafe_allow_html=True)
    st.title("Create your PoolIt order")
    st.markdown('<div class="section-note">Choose a neighborhood, pick a restaurant, add menu items, then publish the pool.</div>', unsafe_allow_html=True)
    area = st.selectbox("Where should this order meet?", list(LOCALITY_CENTERS), key="create_locality")
    address = st.text_input("Address or delivery landmark", placeholder="Street, building or nearby landmark (optional)", key="create_address")
    model = st.radio("Pooling style", ["Same restaurant", "Multi-restaurant"], horizontal=True, key="create_model")
    if model == "Same restaurant":
        st.caption("Everyone orders from the restaurant you select below.")
    else:
        st.caption("Members may choose other restaurants in this fulfilment area. Shared fulfilment is simulated.")
    restaurant_rows = get_restaurants(area)
    st.subheader("1 · Choose a restaurant")
    if not restaurant_rows:
        st.warning("There are no restaurants listed for this locality yet.")
    else:
        columns = st.columns(min(3, len(restaurant_rows)))
        for index, restaurant_row in enumerate(restaurant_rows):
            with columns[index % len(columns)].container(border=True):
                render_art(restaurant_row["artwork"], "#fff0e3", restaurant_row["name"])
                st.markdown(f"### {restaurant_row['name']}")
                st.caption(f"{restaurant_row['cuisine']} · {restaurant_row['description']}")
                st.markdown(f"⭐ {restaurant_row['rating']:.1f}  ·  about {restaurant_row['eta_minutes']} min")
                if st.button("Browse menu", key=f"create_restaurant_{restaurant_row['id']}", type="primary", use_container_width=True):
                    st.session_state["create_restaurant_id"] = restaurant_row["id"]
    selected_id = st.session_state.get("create_restaurant_id")
    if selected_id not in [r["id"] for r in restaurant_rows]:
        selected_id = None
    if selected_id:
        chosen_restaurant = get_restaurant(selected_id)
        st.subheader(f"2 · Choose food from {chosen_restaurant['name']}")
        create_cart_key = f"create_cart_{selected_id}"
        create_context = f"create_pool_restaurant_{selected_id}"
        render_menu_picker(chosen_restaurant, create_cart_key, create_context)
        cart_total = render_cart(create_cart_key, instance_key=create_context)
        st.subheader("3 · Set your pool details")
        n1, n2 = st.columns(2)
        pool_name = n1.text_input("Pool name", "Neighborhood lunch", key="create_pool_name")
        creator = n2.text_input("Your name", st.session_state.get("poolit_search", {}).get("name", "You"), key="create_pool_creator")
        t1, t2 = st.columns(2)
        join_cutoff_time = t1.time_input("Joining deadline", value=(datetime.now() + timedelta(minutes=30)).time().replace(second=0, microsecond=0), key="create_join_cutoff")
        arrival_time_input = t2.time_input("Expected food arrival", value=(datetime.now() + timedelta(minutes=65)).time().replace(second=0, microsecond=0), key="create_arrival")
        join_preview = _at_or_after(join_cutoff_time)
        arrival_preview = _at_or_after(arrival_time_input, join_preview)
        st.caption(f"Joining closes {join_preview.strftime('%b %d · %I:%M %p')} · expected arrival {arrival_preview.strftime('%b %d · %I:%M %p')}")
        fee_col, target_col = st.columns(2)
        fee = fee_col.number_input("Estimated shared delivery fee (₹)", min_value=0.0, value=50.0, step=5.0, key="create_delivery_fee")
        minimum = target_col.number_input("Target combined food total (₹)", min_value=0.0, value=300.0, step=25.0, key="create_target")
        st.caption("Joining deadline is when new members stop joining. Expected arrival is when you expect the food to reach this locality.")
        if st.button("Create Pool", type="primary", use_container_width=True, key="create_pool_submit"):
            if not pool_name.strip() or not creator.strip():
                st.error("Add a pool name and your name to continue.")
            elif cart_total <= 0:
                st.error("Choose at least one menu item before creating the pool.")
            else:
                join_deadline = _at_or_after(join_cutoff_time)
                expected_arrival = _at_or_after(arrival_time_input, join_deadline)
                latitude, longitude = LOCALITY_CENTERS[area]
                try:
                    pool_id, member_id, access_key = create_pool(
                        pool_name.strip(), creator.strip(), chosen_restaurant["name"], model,
                        latitude, longitude, area, join_deadline, fee, minimum,
                        address=address, arrival_time=expected_arrival, cart=st.session_state.get(create_cart_key, {}),
                    )
                    member_session = {"pool_id": pool_id, "member_id": member_id, "name": creator.strip(), "access_key": access_key}
                    st.session_state["poolit_active_chat"] = member_session
                    st.session_state.setdefault("poolit_memberships", {})[pool_id] = member_session
                    st.session_state["my_orders_name"] = creator.strip()
                    st.session_state["poolit_key_notice"] = access_key
                    st.session_state["poolit_notice"] = f"{pool_name} is ready. Your first order is in the pool."
                    st.rerun()
                except (ValueError, PermissionError) as error:
                    st.error(str(error))
    else:
        st.info("Choose a restaurant above to browse its categories and add your first menu items.")

with orders_tab:
    st.markdown('<div class="eyebrow">Your shared meals at a glance</div>', unsafe_allow_html=True)
    st.title("My Orders")
    st.markdown('<div class="section-note">Review your food total, shared delivery, payment status and pool conversation.</div>', unsafe_allow_html=True)
    order_name = st.text_input("Your name", value=st.session_state.get("poolit_search", {}).get("name", "You"), key="my_orders_name")
    if order_name.strip():
        my_orders = list_member_orders(order_name)
        if not my_orders:
            st.info("No orders found for that name yet. Join a pool from Discover to see it here.")
        else:
            st.caption(f"{len(my_orders)} order{'s' if len(my_orders) != 1 else ''} associated with {order_name}.")
            for order in my_orders:
                _, members = get_pool(order["pool_id"])
                split = allocate_delivery(members, order["delivery_fee"])
                my_share = next((row for member, row in zip(members, split) if member["id"] == order["member_id"]), None)
                deadline_dt = datetime.fromisoformat(order["deadline"])
                status = order["status"].replace("_", " ").title()
                if deadline_dt <= datetime.now() and status == "Open":
                    status = "Closed"
                with st.container(border=True):
                    top1, top2, top3 = st.columns([2, 1, 1])
                    top1.markdown(f"### {order['pool_name']}")
                    order_summary = order["items"] or (f"Solo order · {order['solo_restaurant']}" if order["solo_order_id"] else "Order not added")
                    top1.caption(f"{order_summary} · {order['restaurant']} · {order['area']}")
                    top2.metric("Order status", status)
                    top3.metric("Join by", deadline_dt.strftime("%b %d · %I:%M %p"))
                    st.caption(f"Your participation · {participation_label(order)}")
                    if order["arrival_time"]:
                        st.caption(f"Expected arrival · {datetime.fromisoformat(order['arrival_time']).strftime('%b %d, %I:%M %p')}")
                    if my_share:
                        m1, m2, m3 = st.columns(3)
                        m1.metric("Your food", f"₹{my_share['subtotal']:.2f}")
                        m2.metric("Your delivery", f"₹{my_share['delivery_share']:.2f}")
                        m3.metric("Est. savings", f"₹{my_share['saving']:.2f}")
                        st.caption(f"Estimated total: ₹{my_share['total']:.2f} · Savings compare your delivery share with paying the entire delivery fee alone.")
                    elif order["solo_order_id"]:
                        solo_total = float(order["solo_food_subtotal"]) + float(order["solo_delivery_fee"])
                        st.markdown("**Solo order cost breakdown · simulated**")
                        st.write(f"Food · ₹{order['solo_food_subtotal']:.2f}  +  delivery · ₹{order['solo_delivery_fee']:.2f}  =  **₹{solo_total:.2f}**")
                        for item in get_solo_order_items(order["solo_order_id"]):
                            st.caption(f"{item['item_name']} × {item['quantity']} · ₹{item['unit_price'] * item['quantity']:.2f}")
                    with st.expander("See every member's cost share"):
                        for member, row in zip(members, split):
                            st.write(f"{row['name']} · {participation_label(member)} · food ₹{row['subtotal']:.2f} · delivery ₹{row['delivery_share']:.2f} · total ₹{row['total']:.2f} · est. savings ₹{row['saving']:.2f}")
                    member_session = st.session_state.get("poolit_memberships", {}).get(order["pool_id"])
                    if member_session and member_session["member_id"] == order["member_id"] and order["participation_status"] == "Joined":
                        if order["paid"]:
                            st.success("Demo payment marked complete · no money was charged.")
                        elif order["payment_status"] == "Payment Pending":
                            st.caption(f"Complete demo payment by {datetime.fromisoformat(order['payment_due_at']).strftime('%I:%M:%S %p')} ({PAYMENT_WINDOW_MINUTES}-minute window).")
                        if not order["paid"] and order["payment_status"] == "Payment Pending" and st.button("Complete demo checkout · simulated", key=f"checkout_{order['member_id']}", type="primary"):
                            try:
                                mark_payment_complete(order["pool_id"], order["member_id"], member_session["access_key"])
                                st.session_state["poolit_notice"] = "Demo checkout complete. No payment was processed."
                                st.rerun()
                            except (PermissionError, ValueError) as error:
                                st.error(str(error))
                        if st.button("Open this pool and its chat", key=f"open_pool_{order['member_id']}"):
                            st.session_state["poolit_open_member"] = (order["pool_id"], order["member_id"])
                            st.rerun()
                        if st.session_state.get("poolit_open_member") == (order["pool_id"], order["member_id"]):
                            render_pool_chat(order["pool_id"], member_session["member_id"], member_session["access_key"], f"my_orders_member_{member_session['member_id']}")
                    elif order["participation_status"] == "Joined":
                        st.caption("Join this pool in the current session to enable demo checkout and open its chat here.")

with chat_tab:
    st.markdown('<div class="eyebrow">Private conversation for pool members</div>', unsafe_allow_html=True)
    st.title("Pool Chat")
    st.markdown('<div class="section-note">Each room is scoped to one pool. A member access key is required to read or send messages.</div>', unsafe_allow_html=True)
    chat_pools = list_chat_pools()
    if not chat_pools:
        st.info("Create or join a pool before opening its chat.")
    else:
        active = st.session_state.get("poolit_active_chat")
        default_index = next((i for i, p in enumerate(chat_pools) if active and p["id"] == active["pool_id"]), 0)
        selected_id = st.selectbox("Choose a pool room", [p["id"] for p in chat_pools], index=default_index,
                                   format_func=lambda pid: next((f"{p['name']} · {p['status']}" for p in chat_pools if p["id"] == pid), str(pid)))
        if active and active["pool_id"] == selected_id:
            st.caption(f"Signed in to this room as {active['name']}.")
            render_pool_chat(selected_id, active["member_id"], active["access_key"], "pool_chat_tab")
            if st.button("Switch member or enter another pool key", key="switch_chat"):
                st.session_state.pop("poolit_active_chat", None)
                st.rerun()
        else:
            st.info("Enter the name and private access key issued when you joined or created this pool. The name alone does not grant access.")
            with st.form("chat_login"):
                chat_name = st.text_input("Member name")
                chat_key = st.text_input("Private pool access key", type="password")
                login = st.form_submit_button("Open private chat", type="primary")
            if login:
                member_id = authenticate_chat_member(selected_id, chat_name, chat_key)
                if member_id is None:
                    st.error("That name and access key do not match a member in this pool.")
                else:
                    st.session_state["poolit_active_chat"] = {"pool_id": selected_id, "member_id": member_id, "name": chat_name.strip(), "access_key": chat_key}
                    st.session_state.setdefault("poolit_memberships", {})[selected_id] = st.session_state["poolit_active_chat"]
                    st.rerun()

with chat_tab:
    st.markdown('<div class="eyebrow">Private conversation for pool members</div>', unsafe_allow_html=True)
    st.title("Pool Chat")
    st.markdown('<div class="section-note">Each room is scoped to one pool. A member access key is required to read or send messages.</div>', unsafe_allow_html=True)
    chat_pools = list_chat_pools()
    if not chat_pools:
        st.info("Create or join a pool before opening its chat.")
    else:
        active = st.session_state.get("poolit_active_chat")
        default_index = next((i for i, p in enumerate(chat_pools) if active and p["id"] == active["pool_id"]), 0)
        selected_id = st.selectbox("Choose a pool room", [p["id"] for p in chat_pools], index=default_index,
                                   format_func=lambda pid: next((f"{p['name']} · {p['status']}" for p in chat_pools if p["id"] == pid), str(pid)))
        if active and active["pool_id"] == selected_id:
            st.caption(f"Signed in to this room as {active['name']}.")
            render_pool_chat(selected_id, active["member_id"], active["access_key"])
            if st.button("Switch member or enter another pool key", key="switch_chat"):
                st.session_state.pop("poolit_active_chat", None)
                st.rerun()
        else:
            st.info("Enter the name and private access key issued when you joined or created this pool. The name alone does not grant access.")
            with st.form("chat_login"):
                chat_name = st.text_input("Member name")
                chat_key = st.text_input("Private pool access key", type="password")
                login = st.form_submit_button("Open private chat", type="primary")
            if login:
                member_id = authenticate_chat_member(selected_id, chat_name, chat_key)
                if member_id is None:
                    st.error("That name and access key do not match a member in this pool.")
                else:
                    st.session_state["poolit_active_chat"] = {"pool_id": selected_id, "member_id": member_id, "name": chat_name.strip(), "access_key": chat_key}
                    st.rerun()

with how_tab:
    st.markdown('<div class="eyebrow">A clearer way to share delivery</div>', unsafe_allow_html=True)
    st.title("How PoolIt works")
    st.markdown('<div class="section-note">A clear guide to shared orders, delivery timing and your member chat.</div>', unsafe_allow_html=True)
    h1, h2 = st.columns(2)
    with h1, st.container(border=True):
        st.subheader("🍽️ Same-restaurant pooling")
        st.write("Everyone in the pool chooses from one restaurant's menu. Menu prices and your cart total update automatically as you add or remove items.")
        st.subheader("🧭 Multi-restaurant pooling")
        st.write("Members may choose different restaurants in the same fulfilment area. That shared delivery arrangement is simulated for this prototype.")
    with h2, st.container(border=True):
        st.subheader("🧾 Transparent cost split")
        st.write("Delivery is divided by each member's food subtotal. Your order card shows your share, the estimated saving and each member's payment status.")
        st.subheader("✨ Estimated savings")
        st.write("Demo checkout marks a member as paid inside the sample app. No money or payment credentials are collected.")
    with st.container(border=True):
        st.subheader("Joining deadline and expected arrival")
        st.write("A pool's joining deadline is when new members stop joining. Its expected arrival is the time the food is expected to reach the locality. Recommendations and joining both check that the expected arrival is no later than your maximum acceptable time.")
        st.subheader("Participant commitment and solo orders")
        st.write(f"Demo payment is due within {PAYMENT_WINDOW_MINUTES} minutes. Unpaid reservations expire and release their menu quantities. After 10 minutes without an orderable group, the participant can wait five more minutes, switch an available single-restaurant selection to a solo order, or cancel. Paid cancellations and group-to-solo conversions show Refund Pending as a simulation only.")
        st.subheader("Location and chat")
        st.write("Localities use approximate neighborhood centers for matching; the optional street or landmark is saved with the order but is not geocoded. Each pool has its own private chat. Keep the access key you receive when joining; the app has no account recovery. Sample menus and restaurant details are for demonstration, and no live ordering, courier or payment service is connected.")
