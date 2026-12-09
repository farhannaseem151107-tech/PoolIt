from datetime import datetime, timedelta

import streamlit as st

from poolit.costs import allocate_delivery
from poolit.db import add_order, create_pool, get_pool, init_db, list_pools
from poolit.recommendations import recommend

st.set_page_config(page_title="PoolIt · Order Together", page_icon="🍜", layout="wide")
init_db()

st.markdown("""<style>
.stApp { background: #f7f8f4; }
.block-container { max-width: 1150px; padding-top: 2rem; }
[data-testid="stMetric"] { background: white; border: 1px solid #e7e9df; border-radius: 14px; padding: 14px; }
.hero { padding: 1.2rem 1.5rem; background: linear-gradient(115deg,#174a36,#4b8b5d); color:white; border-radius:18px; margin-bottom:1rem; }
.hero h1 { margin:0; color:white; } .hero p { margin:.25rem 0 0; opacity:.9; }
</style>""", unsafe_allow_html=True)
st.markdown('<div class="hero"><h1>🍜 PoolIt</h1><p>Order Together. Save Together. · Community food pools near you</p></div>', unsafe_allow_html=True)

tabs = st.tabs(["Discover pools", "Create a pool", "How it works"])
pools = list_pools()

with tabs[0]:
    left, right = st.columns([1, 2.3], gap="large")
    with left:
        st.subheader("Find a good fit")
        with st.form("match_form"):
            user_name = st.text_input("Your name", "You")
            model_choice = st.selectbox("Pooling model", ["Same restaurant", "Multi-restaurant"])
            restaurant = st.text_input("Restaurant (for same-restaurant pooling)", "Green Bowl")
            budget = st.number_input("Approx. food budget (₹)", min_value=0.0, value=250.0, step=25.0)
            a, b = st.columns(2)
            lat = a.number_input("Latitude", value=12.9718, format="%.4f")
            lon = b.number_input("Longitude", value=77.5948, format="%.4f")
            find = st.form_submit_button("Recommend pools", type="primary", use_container_width=True)
        recs = recommend({"latitude":lat,"longitude":lon,"budget":budget,"restaurant":restaurant,"model":model_choice}, pools) if find else []
    with right:
        if find:
            st.subheader("Recommended for you")
            if not recs:
                st.info("No feasible pools match these preferences. Try another area, restaurant or pooling model.")
            for rec in recs:
                p = rec["pool"]
                with st.container(border=True):
                    c1,c2,c3 = st.columns([2,1,1])
                    c1.markdown(f"**{p['name']}** · {p['model']}\n\n{p['area']} · {p['restaurant']}")
                    c2.metric("Members", p["member_count"])
                    c3.metric("Match score", f"{rec['score']:.0%}")
                    st.caption(f"{rec['reason']} · ₹{p['delivery_fee']:.0f} delivery fee · deadline {datetime.fromisoformat(p['deadline']).strftime('%H:%M')}")
                    with st.expander("Join and add your order"):
                        with st.form(f"join_{p['id']}"):
                            order_items = st.text_input("What would you like?")
                            subtotal = st.number_input("Your food subtotal (₹)", min_value=0.0, value=0.0, step=10.0, key=f"sub_{p['id']}")
                            joined = st.form_submit_button("Join pool")
                        if joined:
                            if not user_name.strip() or not order_items.strip() or subtotal <= 0:
                                st.error("Add your name, items and a subtotal above zero.")
                            else:
                                add_order(p["id"], user_name, order_items, subtotal)
                                st.success("You joined the pool. Refresh the page to see updated totals.")
        else:
            st.subheader("Active nearby pools")
            if not pools:
                st.info("No active pools. Create the first one.")
            for p in pools:
                pool, members = get_pool(p["id"])
                with st.container(border=True):
                    c1,c2,c3 = st.columns([2,1,1])
                    c1.markdown(f"**{p['name']}** · {p['restaurant']}\n\n{p['model']} · {p['area']}")
                    c2.metric("Members", p["member_count"])
                    c3.metric("Order value", f"₹{p['total_subtotal']:.0f}")
                    st.caption(f"Deadline {datetime.fromisoformat(p['deadline']).strftime('%H:%M')} · delivery ₹{p['delivery_fee']:.0f}")
                    with st.expander("Members and estimated cost split"):
                        split = allocate_delivery(members, p["delivery_fee"])
                        if not any(m["subtotal"] > 0 for m in members):
                            st.caption("Cost split appears after at least one member adds an order.")
                        else:
                            for row in split:
                                st.write(f"**{row['name']}** · {row['items'] or 'Order not added'} · food ₹{row['subtotal']:.2f} · delivery ₹{row['delivery_share']:.2f} · total ₹{row['total']:.2f} · estimated saving ₹{row['saving']:.2f}")

with tabs[1]:
    st.subheader("Start a shared order")
    st.caption("Create a pool, then invite nearby people to add their selections. The fulfilment area is a prototype constraint.")
    with st.form("create_pool"):
        c1,c2 = st.columns(2)
        pool_name = c1.text_input("Pool name", "Neighborhood lunch")
        creator = c2.text_input("Your name", "You", key="creator")
        model = c1.selectbox("Pooling model", ["Same restaurant", "Multi-restaurant"])
        restaurant_new = c2.text_input("Restaurant or area label", "Green Bowl")
        area = c1.selectbox("Fulfilment area", ["Central", "South Campus", "North Park"])
        deadline = c2.time_input("Order deadline", value=(datetime.now()+timedelta(minutes=40)).time())
        c3,c4 = st.columns(2)
        lat_new = c3.number_input("Meeting latitude", value=12.9718, format="%.4f", key="newlat")
        lon_new = c4.number_input("Meeting longitude", value=77.5948, format="%.4f", key="newlon")
        fee = c3.number_input("Estimated delivery fee (₹)", min_value=0.0, value=50.0, step=5.0)
        minimum = c4.number_input("Target combined food subtotal (₹)", min_value=0.0, value=200.0, step=25.0)
        creator_items = st.text_input("Your first food selection", "")
        creator_subtotal = st.number_input("Your food subtotal (₹)", min_value=0.0, value=0.0, step=10.0, key="creator_subtotal")
        submitted = st.form_submit_button("Create pool", type="primary")
    if submitted:
        deadline_dt = datetime.combine(datetime.now().date(), deadline)
        if deadline_dt <= datetime.now():
            deadline_dt += timedelta(days=1)
        pool_id = create_pool(pool_name, creator, restaurant_new, model, lat_new, lon_new, area, deadline_dt, fee, minimum, creator_items, creator_subtotal)
        st.success(f"Pool created (#{pool_id}). Share it with nearby people so they can join.")

with tabs[2]:
    st.subheader("Transparent shared costs")
    st.write("Delivery is allocated in proportion to each member’s food subtotal. For example, a ₹300 order in a ₹600 pool pays half of the delivery fee. Any rounding remainder is assigned to the last member, so the shares add back to the exact fee.")
    st.subheader("Feasibility and recommendations")
    st.write("The recommender first filters out pools more than 3 km away, pools closing in under 5 minutes, and same-restaurant pools with a different restaurant. Scikit-learn standardizes distance, time remaining, budget difference, restaurant match and pooling model, then ranks candidates by nearest-neighbor distance. Scores are relative ranking signals, not probabilities or measured accuracy.")
    st.subheader("Prototype limits")
    st.write("Demo pools and coordinates are synthetic. There is no restaurant, payment, map or courier API. Multi-restaurant fulfilment is simulated by a shared area label and deadline; real feasibility depends on a partner arrangement and operational data.")
