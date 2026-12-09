from datetime import datetime, timedelta

import streamlit as st

from poolit.costs import allocate_delivery
from poolit.db import (
    add_order,
    authenticate_chat_member,
    change_pool_status,
    create_pool,
    get_chat_snapshot,
    get_pool,
    init_db,
    leave_pool,
    list_member_orders,
    list_chat_pools,
    list_pools,
    mark_payment_complete,
    remove_order,
    send_chat_message,
    update_order_selection,
)
from poolit.recommendations import recommend

st.set_page_config(page_title="PoolIt | Order together", page_icon="🍊", layout="wide")
init_db()

st.markdown("""
<style>
:root { --cream:#fffaf2; --paper:#ffffff; --ink:#28231f; --muted:#71685f; --orange:#e76d27; --orange-dark:#b94d13; --peach:#fff0e3; --line:#efe4d7; --green:#32694b; }
.stApp { background:var(--cream); color:var(--ink); font-family:Inter,'Segoe UI',Arial,sans-serif; }
.block-container { max-width:1280px; padding:1.6rem 2rem 3rem; }
h1,h2,h3 { color:var(--ink)!important; font-family:Inter,'Segoe UI',Arial,sans-serif!important; letter-spacing:-.035em; }
p, label, .stMarkdown, [data-testid="stCaptionContainer"] { color:var(--ink); }
[data-testid="stCaptionContainer"] { color:var(--muted)!important; }
.poolit-hero { display:flex; align-items:center; justify-content:space-between; gap:1.5rem; padding:1.35rem 1.6rem; margin-bottom:1rem; border:1px solid #f1dfcc; border-radius:22px; background:linear-gradient(115deg,#fff4e7 0%,#fffaf2 55%,#ffe6d1 100%); }
.poolit-brand { font-family:Inter,'Segoe UI',Arial,sans-serif; font-size:2.05rem; font-weight:800; letter-spacing:-.06em; color:#27211c; line-height:1; }
.poolit-brand span { color:var(--orange); }
.poolit-tag { color:#65594e; font-size:.95rem; margin-top:.45rem; }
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
input, textarea, [data-baseweb="select"] > div { border-radius:10px!important; }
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


@st.fragment(run_every="5s")
def render_pool_chat(pool_id: int, member_id: int, access_key: str):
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
    left, side = st.columns([1.8, 1], gap="large")
    with left:
        st.subheader(f"💬 {pool['name']}")
        st.caption(f"{pool['model']} · {pool['restaurant']} · {pool['area']} · closes {deadline.strftime('%b %d, %I:%M %p')}")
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
            with st.form(f"chat_send_{pool_id}", clear_on_submit=True):
                text = st.text_area("Message", max_chars=1200, height=78, placeholder="Talk about menu choices, timing, or delivery instructions. Don't share payment credentials.")
                send = st.form_submit_button("Send message", type="primary", use_container_width=True)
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
        st.markdown("**Members and orders**")
        for person in members:
            order_text = person["items"] or "No food selection yet"
            paid_text = " · paid (demo)" if person["paid"] else ""
            st.caption(f"👤 {person['name']} · {order_text} · ₹{person['subtotal']:.2f}{paid_text}")
        st.caption("Delivery instructions and restaurant choices are fine to discuss here. Never post card numbers, passwords, or payment credentials.")
        if pool["status"] != "closed":
            if st.button("Mark my payment complete · demo", key=f"paid_{pool_id}", use_container_width=True):
                try:
                    mark_payment_complete(pool_id, member_id, access_key)
                    st.rerun()
                except PermissionError as error:
                    st.error(str(error))
            status_options = ["confirmed", "preparing", "ready", "delivered"]
            new_status = st.selectbox("Update order status", status_options, key=f"status_select_{pool_id}")
            if st.button("Post status update", key=f"status_post_{pool_id}", use_container_width=True):
                try:
                    change_pool_status(pool_id, member_id, access_key, new_status)
                    st.rerun()
                except (PermissionError, ValueError) as error:
                    st.error(str(error))
            mine = next((person for person in members if person["id"] == member_id), None)
            if mine:
                with st.form(f"order_update_{pool_id}"):
                    st.markdown("**Your food selection**")
                    updated_items = st.text_input("Items", value=mine["items"], key=f"items_{pool_id}")
                    updated_subtotal = st.number_input("Subtotal (₹)", min_value=0.0, value=float(mine["subtotal"]), step=10.0, key=f"subtotal_{pool_id}")
                    update_order = st.form_submit_button("Add or update my selection")
                if update_order:
                    try:
                        update_order_selection(pool_id, member_id, access_key, updated_items, updated_subtotal)
                        st.rerun()
                    except (PermissionError, ValueError) as error:
                        st.error(str(error))
            if any(person["id"] == member_id and (person["items"] or person["subtotal"]) for person in members):
                if st.button("Remove my food selection", key=f"remove_order_{pool_id}", use_container_width=True):
                    try:
                        remove_order(pool_id, member_id, access_key)
                        st.rerun()
                    except PermissionError as error:
                        st.error(str(error))
            if st.button("Leave this pool", key=f"leave_{pool_id}", use_container_width=True):
                try:
                    leave_pool(pool_id, member_id, access_key)
                    st.session_state.pop("poolit_active_chat", None)
                    st.session_state["poolit_notice"] = f"You left {pool['name']}. The pool chat recorded your departure."
                    st.rerun()
                except PermissionError as error:
                    st.error(str(error))

pools = list_pools()
discover_tab, create_tab, orders_tab, chat_tab, how_tab = st.tabs(
    ["Discover", "Create Pool", "My Orders", "Pool Chat", "How It Works"]
)

with discover_tab:
    st.markdown('<div class="eyebrow">Good food travels better together</div>', unsafe_allow_html=True)
    st.title("Find your next food pool")
    st.markdown('<div class="section-note">Explore active neighborhood orders, compare the shared costs, and add your meal.</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.subheader("Get matched to a pool")
        with st.form("match_form"):
            a, b, c = st.columns([1, 1, 1.2])
            user_name = a.text_input("Your name", "You")
            model_choice = b.selectbox("Pooling style", ["Same restaurant", "Multi-restaurant"])
            restaurant = c.text_input("Restaurant", "Green Bowl", help="Used as a match preference for same-restaurant pools.")
            d, e, f = st.columns([1, 1, 1])
            budget = d.number_input("Food budget (₹)", min_value=0.0, value=250.0, step=25.0)
            lat = e.number_input("Your latitude", value=12.9718, format="%.4f")
            lon = f.number_input("Your longitude", value=77.5948, format="%.4f")
            find = st.form_submit_button("Show recommended pools", type="primary", use_container_width=True)
    if find:
        st.session_state["poolit_search"] = {
            "name": user_name,
            "profile": {"latitude": lat, "longitude": lon, "budget": budget, "restaurant": restaurant, "model": model_choice},
        }
    search = st.session_state.get("poolit_search")
    if search:
        current_pools = list_pools()
        recs = recommend(search["profile"], current_pools)
        st.subheader("Recommended for you")
        if not recs:
            st.info("No pools fit those preferences right now. Try a nearby location, or start a pool of your own.")
        for rec in recs:
            p = rec["pool"]
            with st.container(border=True):
                title_col, members_col, value_col, time_col = st.columns([2.2, .8, 1, 1])
                title_col.markdown(f"### {p['name']}")
                title_col.caption(f"{p['restaurant']} · {p['area']}")
                members_col.metric("Members", p["member_count"])
                value_col.metric("Food total", f"₹{p['total_subtotal']:.0f}")
                time_col.metric("Delivery", f"₹{p['delivery_fee']:.0f}")
                badge = "🍽️ Same restaurant" if p["model"] == "Same restaurant" else "🧭 Multi-restaurant · shared area"
                st.markdown(f"**{badge}**  ·  Deadline {datetime.fromisoformat(p['deadline']).strftime('%I:%M %p')}  ·  {rec['reason']}")
                with st.expander("See members, cost split, and join this pool"):
                    _, members = get_pool(p["id"])
                    split = allocate_delivery(members, p["delivery_fee"])
                    st.markdown("**Who's in**")
                    for row in split:
                        st.write(f"{row['name']} · {row['items'] or 'Still choosing'} · food ₹{row['subtotal']:.2f} · delivery ₹{row['delivery_share']:.2f} · total ₹{row['total']:.2f}")
                    st.caption("Delivery is split by each person's food subtotal. Savings estimate compares your share with paying the full delivery fee alone.")
                    with st.form(f"join_{p['id']}"):
                        j1, j2 = st.columns([1.5, 1])
                        order_items = j1.text_input("Your food selection", placeholder="e.g. paneer bowl, iced tea")
                        subtotal = j2.number_input("Your subtotal (₹)", min_value=0.0, value=0.0, step=10.0, key=f"sub_{p['id']}")
                        joined = st.form_submit_button("Join pool and add order", type="primary")
                    if joined:
                        if not search["name"].strip() or not order_items.strip() or subtotal <= 0:
                            st.error("Add your name above, plus your food selection and subtotal.")
                        else:
                            member_id, access_key = add_order(p["id"], search["name"], order_items, subtotal)
                            st.session_state["poolit_active_chat"] = {"pool_id": p["id"], "member_id": member_id, "name": search["name"], "access_key": access_key}
                            st.session_state["poolit_key_notice"] = access_key
                            st.session_state["poolit_notice"] = f"You're in {p['name']}! Your order was added."
                            st.rerun()
    else:
        st.subheader("Active pools near the demo area")
        st.caption("Use recommendations above for a personalized compatibility ranking.")
        if not pools:
            st.info("No active pools yet. Create one and invite your neighbors.")
        for p in pools:
            with st.container(border=True):
                c1, c2, c3, c4 = st.columns([2.2, .8, 1, 1])
                c1.markdown(f"### {p['name']}")
                c1.caption(f"{p['restaurant']} · {p['area']}")
                c2.metric("Members", p["member_count"])
                c3.metric("Food total", f"₹{p['total_subtotal']:.0f}")
                c4.metric("Delivery", f"₹{p['delivery_fee']:.0f}")
                st.markdown(f"**{'🍽️ Same restaurant' if p['model'] == 'Same restaurant' else '🧭 Multi-restaurant · shared area'}**  ·  Deadline {datetime.fromisoformat(p['deadline']).strftime('%I:%M %p')}")
                _, members = get_pool(p["id"])
                with st.expander("View members and estimated cost split"):
                    for row in allocate_delivery(members, p["delivery_fee"]):
                        st.write(f"{row['name']} · {row['items'] or 'Still choosing'} · food ₹{row['subtotal']:.2f} · delivery ₹{row['delivery_share']:.2f} · total ₹{row['total']:.2f} · est. saving ₹{row['saving']:.2f}")

with create_tab:
    st.markdown('<div class="eyebrow">Start with the basics, then set the meetup</div>', unsafe_allow_html=True)
    st.title("Create a neighborhood pool")
    st.markdown('<div class="section-note">A short setup: choose how you’ll pool, set the shared fulfilment details, then add your own order.</div>', unsafe_allow_html=True)
    with st.form("create_pool"):
        st.subheader("1 · Choose your pooling style")
        model = st.radio("How will this pool order?", ["Same restaurant", "Multi-restaurant"], horizontal=True, label_visibility="collapsed")
        if model == "Same restaurant":
            st.info("Everyone adds food from one restaurant. This is the simplest option for a coordinated pickup or delivery.")
        else:
            st.info("Members may choose different restaurants. This demo groups them by a shared area and deadline; fulfilment is simulated.")
        first, second = st.columns(2)
        pool_name = first.text_input("Give your pool a name", "Neighborhood lunch")
        creator = second.text_input("Your name", "You", key="creator")
        restaurant_new = first.text_input("Restaurant or shared order label", "Green Bowl")
        minimum = second.number_input("Target combined food total (₹)", min_value=0.0, value=200.0, step=25.0)
        st.subheader("2 · Set the fulfilment details")
        left, right = st.columns(2)
        area = left.selectbox("Shared fulfilment area", ["Central", "South Campus", "North Park"])
        deadline = right.time_input("Order deadline", value=(datetime.now() + timedelta(minutes=40)).time())
        geo1, geo2, geo3 = st.columns(3)
        lat_new = geo1.number_input("Meeting latitude", value=12.9718, format="%.4f", key="newlat")
        lon_new = geo2.number_input("Meeting longitude", value=77.5948, format="%.4f", key="newlon")
        fee = geo3.number_input("Estimated delivery fee (₹)", min_value=0.0, value=50.0, step=5.0)
        st.subheader("3 · Add your first order")
        order1, order2 = st.columns([1.6, 1])
        creator_items = order1.text_input("Your food selection", placeholder="e.g. veggie wrap and lemonade")
        creator_subtotal = order2.number_input("Your food subtotal (₹)", min_value=0.0, value=0.0, step=10.0, key="creator_subtotal")
        submitted = st.form_submit_button("Create pool", type="primary", use_container_width=True)
    if submitted:
        if not pool_name.strip() or not creator.strip():
            st.error("Please add a pool name and your name.")
        else:
            deadline_dt = datetime.combine(datetime.now().date(), deadline)
            if deadline_dt <= datetime.now():
                deadline_dt += timedelta(days=1)
            pool_id, member_id, access_key = create_pool(pool_name, creator, restaurant_new, model, lat_new, lon_new, area, deadline_dt, fee, minimum, creator_items, creator_subtotal)
            st.session_state["poolit_active_chat"] = {"pool_id": pool_id, "member_id": member_id, "name": creator, "access_key": access_key}
            st.session_state["poolit_key_notice"] = access_key
            st.session_state["poolit_notice"] = f"Pool created (#{pool_id}). It is now available in Discover."
            st.rerun()

with orders_tab:
    st.markdown('<div class="eyebrow">Your shared meals at a glance</div>', unsafe_allow_html=True)
    st.title("My Orders")
    st.markdown('<div class="section-note">Look up your orders by the name you used when joining or creating a pool. Accounts are not part of this demo.</div>', unsafe_allow_html=True)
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
                status = order["status"].replace("_", " ").title() if deadline_dt > datetime.now() else "Closed"
                with st.container(border=True):
                    top1, top2, top3 = st.columns([2, 1, 1])
                    top1.markdown(f"### {order['pool_name']}")
                    top1.caption(f"{order['items'] or 'Order not added'} · {order['restaurant']} · {order['area']}")
                    top2.metric("Pool status", status)
                    top3.metric("Deadline", deadline_dt.strftime("%I:%M %p"))
                    if my_share:
                        m1, m2, m3 = st.columns(3)
                        m1.metric("Your food", f"₹{my_share['subtotal']:.2f}")
                        m2.metric("Your delivery", f"₹{my_share['delivery_share']:.2f}")
                        m3.metric("Est. savings", f"₹{my_share['saving']:.2f}")
                        st.caption(f"Estimated total: ₹{my_share['total']:.2f} · Savings compare your delivery share with paying the entire delivery fee alone.")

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
    st.markdown('<div class="section-note">The prototype keeps its cost math visible and its matching rules explainable.</div>', unsafe_allow_html=True)
    h1, h2 = st.columns(2)
    with h1, st.container(border=True):
        st.subheader("🍽️ Same-restaurant pooling")
        st.write("Neighbors coordinate one order from the same restaurant. The recommendation filter checks that restaurant, plus proximity and time remaining.")
        st.subheader("🧭 Multi-restaurant pooling")
        st.write("People can choose different restaurants when a shared fulfilment area and deadline make the plan plausible. In this prototype, those constraints are simulated; there is no courier integration.")
    with h2, st.container(border=True):
        st.subheader("🧾 Transparent cost split")
        st.write("Delivery is divided by food subtotal. If one member contributes half the food value, they cover half the delivery fee. Cent rounding is reconciled so the shares equal the fee exactly.")
        st.subheader("✨ Estimated savings")
        st.write("Each member's estimate compares their allocated delivery share with paying the full fee alone. It is an estimate, not a quote or guarantee.")
    with st.container(border=True):
        st.subheader("How recommendations are ranked")
        st.write("Deterministic rules first remove pools over 3 km away, closing in under 5 minutes, or with a different restaurant for same-restaurant orders. Scikit-learn standardizes distance, time, budget gap, restaurant match and pooling style, then a nearest-neighbor model ranks remaining pools. Its match score is a relative ranking signal, not a probability or measured accuracy.")
        st.subheader("Data and prototype limits")
        st.write("Seed pools and coordinates are synthetic examples. There are no restaurant, payment, map or courier APIs. SQLite stores local demo data. Chat access uses a high-entropy per-member key stored as a SHA-256 hash; it is a prototype capability key, not a full account/login system. Payment-complete buttons only emit demo events and never collect payment data.")
