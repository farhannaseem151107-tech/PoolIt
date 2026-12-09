"""Explainable nearest-pool ranking using scikit-learn feature scaling.

Hard feasibility checks are deterministic. ML ranks only feasible candidates using
standardized distance, time, budget, restaurant and pooling-model features.
"""
from datetime import datetime
from math import radians, sin, cos, sqrt, atan2

import numpy as np
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler


def distance_km(a_lat, a_lon, b_lat, b_lon):
    earth_km = 6371
    dlat, dlon = radians(b_lat-a_lat), radians(b_lon-a_lon)
    x = sin(dlat/2)**2 + cos(radians(a_lat))*cos(radians(b_lat))*sin(dlon/2)**2
    return 2 * earth_km * atan2(sqrt(x), sqrt(1-x))


def recommend(user, pools):
    now = datetime.now()
    candidates, feature_rows, explanations = [], [], []
    for p in pools:
        minutes = (datetime.fromisoformat(p["deadline"]) - now).total_seconds() / 60
        km = distance_km(user["latitude"], user["longitude"], p["latitude"], p["longitude"])
        same_restaurant = p["restaurant"].casefold() == user["restaurant"].casefold()
        same_mode = p["model"] == user["model"]
        budget_gap = abs(float(user["budget"]) - float(p["total_subtotal"]))
        pool_arrival_raw = p["arrival_time"] if "arrival_time" in p.keys() else None
        pool_arrival = datetime.fromisoformat(pool_arrival_raw) if pool_arrival_raw else None
        latest_arrival = user.get("max_arrival_time")
        if isinstance(latest_arrival, str):
            latest_arrival = datetime.fromisoformat(latest_arrival)
        # A missing requested time preserves legacy callers; the app always supplies it.
        # When supplied, missing pool ETA is not considered safe to recommend.
        arrival_slack = 0
        if latest_arrival is not None:
            if pool_arrival is None or pool_arrival > latest_arrival:
                continue
            arrival_slack = (latest_arrival - pool_arrival).total_seconds() / 60
        # Explicit prototype policy: nearby within 3 km and at least 5 minutes to deadline.
        # Same-restaurant pools require a restaurant match; multi-restaurant allow any restaurant.
        if km > 3 or minutes < 5 or (p["model"] == "Same restaurant" and not same_restaurant):
            continue
        candidates.append(p)
        feature_rows.append([km, max(0, minutes), budget_gap, 0 if same_restaurant else 1, 0 if same_mode else 1, arrival_slack])
        timing = f"arrival by {pool_arrival.strftime('%I:%M %p')}" if pool_arrival else "arrival time unavailable"
        explanations.append(f"{km:.1f} km away; {int(minutes)} min to join; {timing}; " + ("same restaurant" if same_restaurant else "multi-restaurant pool"))
    if not candidates:
        return []
    scaled = StandardScaler().fit_transform(np.asarray(feature_rows, dtype=float))
    model = NearestNeighbors(n_neighbors=len(candidates), metric="euclidean").fit(scaled)
    # Ideal feature profile: very close, about 30 minutes remaining, budget fit,
    # restaurant match and requested pooling model match.
    ideal = np.asarray([[0, 30, 0, 0, 0, 0]], dtype=float)
    query = StandardScaler().fit(np.asarray(feature_rows, dtype=float)).transform(ideal)
    distances, indices = model.kneighbors(query)
    return [{"pool": candidates[i], "score": float(1/(1+distances[0][rank])), "reason": explanations[i]}
            for rank, i in enumerate(indices[0])]
