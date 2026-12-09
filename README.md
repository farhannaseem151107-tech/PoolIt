# PoolIt

**Order Together. Save Together.** PoolIt is a beginner-friendly prototype for coordinating nearby food orders and sharing delivery costs.

## Run locally

Python 3.10 or newer is recommended.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

The app creates `poolit.db` on first launch and seeds a few synthetic demo pools. Delete that file to reset demo data.

## Project structure

```text
app.py                    Streamlit interface and form handling
poolit/db.py              SQLite schema, menu catalog, pool chat and persistence
poolit/costs.py           Deterministic delivery allocation and savings
poolit/recommendations.py Feasibility filters and ML ranking
requirements.txt          Minimal runtime dependencies
```

## Architecture and milestones

1. SQLite stores pools, members, a seeded restaurant/menu catalog, member menu lines, cost status and chat history.
2. Create/join flows store menu item IDs and quantities; prices and subtotals are loaded from the menu catalog.
3. `costs.py` allocates delivery in proportion to each subtotal, rounds to cents, and reconciles any remainder so the fee is conserved.
4. `recommendations.py` uses locality coordinates internally and filters pools against the member's maximum acceptable arrival time before ranking candidates.
5. Streamlit presents restaurant cards, category menus, cart totals, orders, checkout status and private pool chat.

## Restaurant menus and locations

The restaurant catalog and example INR menu prices are synthetic demo content seeded into SQLite. Menus expose Recommended, Starters, Main Course, Biryani, Pizza, Burgers, Beverages and Desserts. Food totals are calculated from catalog prices and quantities; the UI does not accept typed item names or menu prices.

Members select a locality and may add a street or landmark. Coordinates stay internal and are approximate locality centers; there is no geocoder or live map. Every pool shows a **joining deadline** and a separate **expected food arrival**. A pool is recommended and joinable only when its expected arrival is no later than the member's latest acceptable arrival.

Demo checkout only updates a payment status; it never charges money or requests credentials.

## Participant commitment and solo ordering

New participants are recorded as **Joined · Payment Pending** with a three-minute demo payment window. If it expires, PoolIt releases their menu reservation and recalculates the active members' delivery shares. Set `POOLIT_PAYMENT_WINDOW_MINUTES` to a positive integer to change the window. A participant can cancel without a monetary penalty; leaving after demo payment is marked **Refund Pending** and does not issue a real refund.

After ten elapsed minutes without an orderable group, the joining member's session offers Continue Waiting, Switch to Solo Order (when its saved restaurant and all items remain available from one restaurant), or Cancel Participation. Continue Waiting offers the choice again after five minutes. Timestamps and statuses are stored in SQLite, so reruns do not reset the timers. Solo orders are simulated and show separate food and delivery estimates; no restaurant order is sent.

## Private pool chat

Every pool has its own persistent `chat_messages` room. Members receive a random access key when they create or join a pool. The app stores only a SHA-256 hash of that key; every chat read, send, order update, payment demo action, status change and leave action checks the pool ID, member ID and key. Chat history is retained in SQLite, and the UI polls every five seconds.

Join, initial food selection, selection updates/removals, demo payment completion, pool deadline, participant departure, combined-order confirmation and status changes create clearly marked system messages. Chat accepts plain text up to 1,200 characters; payment credentials should never be sent. The payment button only marks a demo state and does not collect payment information.

This prototype has no account service. The access key acts as a bearer credential: anyone who obtains it can act as that member. Save it when it is shown, do not post it in chat, and understand that it cannot be recovered. Seeded sample members predate access keys; join a demo pool to receive a member key and open its room.

For a three-person team: one person can own the UI, one the database/order flows, and one cost allocation plus recommendations. Agree on the SQLite row fields and function signatures in `poolit/` before parallel editing.

## Pooling behavior

- **Same restaurant:** a candidate must match the requested restaurant.
- **Multi-restaurant:** different restaurants may match if the active pool is within the prototype's 3 km threshold and has at least 5 minutes remaining. A shared area/deadline is only a simulated fulfilment arrangement.
- Delivery shares use subtotal proportions. Individual estimated savings are the delivery fee minus the member's allocated share, floored at zero. The comparison baseline is paying the full delivery fee alone.

## AI and data disclosure

This project does not send user input to an LLM. The recommendation component is an independently implemented, local feature-ranking model using scikit-learn. Feasibility rules are explicit and deterministic; standardized feature distances determine ranking among the feasible pools. The displayed match score is a relative ranking signal, **not** a probability, measured accuracy, or evidence of real-world performance.

Seed pools, coordinates and example orders are synthetic demonstration data, not real customer behavior. No training-performance claim is made. There are no external restaurant, payment, mapping or courier integrations.

## Current limitations

- SQLite and one local app process are suitable for a demo, not concurrent production traffic.
- Location matching uses approximate locality centers; entered address details are saved as context and are not geocoded.
- Restaurant menus and prices are synthetic examples, not live restaurant feeds.
- Delivery fee and savings are estimates, not quotes or guarantees.
- Multi-restaurant delivery needs a real fulfilment partner and operational validation.
