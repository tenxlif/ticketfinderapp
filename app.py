#!/usr/bin/env python3
"""Flight Ticket Finder — Flask web application."""

import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from flask import Flask, jsonify, render_template, request
from amadeus import Client, ResponseError

app = Flask(__name__)

_client = None


def get_client():
    global _client
    if _client:
        return _client

    api_key = os.environ.get("AMADEUS_API_KEY")
    api_secret = os.environ.get("AMADEUS_API_SECRET")

    if not api_key or not api_secret:
        print("Error: Set AMADEUS_API_KEY and AMADEUS_API_SECRET environment variables.")
        sys.exit(1)

    _client = Client(client_id=api_key, client_secret=api_secret)
    return _client


# ── Routes ──────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


POPULAR_DESTINATIONS = ["JFK", "LAX", "ORD", "LHR", "CDG", "DXB", "NRT", "SIN", "SFO", "MIA"]


def _parse_duration_hours(iso_dur):
    """Parse ISO 8601 duration (e.g. PT6H30M) to total hours as float."""
    if not iso_dur:
        return 0
    match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", iso_dur)
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    return hours + minutes / 60


def _get_flight_hours(offer):
    """Get total outbound flight duration in hours from an offer."""
    itins = offer.get("itineraries", [])
    if not itins:
        return 0
    return _parse_duration_hours(itins[0].get("duration", ""))


def _search_dest(client, origin, dest, dep_date, ret_date,
                  travel_class=None, adults=1, children=0, infants=0):
    """Search a single destination. Returns (dest, response, cheapest_offer, all_prices) or None."""
    params = {
        "originLocationCode": origin,
        "destinationLocationCode": dest,
        "departureDate": dep_date,
        "adults": adults,
        "max": 10,
        "currencyCode": "USD",
    }
    if ret_date:
        params["returnDate"] = ret_date
    if travel_class:
        params["travelClass"] = travel_class
    if children > 0:
        params["children"] = children
    if infants > 0:
        params["infants"] = infants
    try:
        response = client.shopping.flight_offers_search.get(**params)
        if response.data:
            prices = sorted(float(o["price"]["total"]) for o in response.data)
            return (dest, response, response.data[0], prices)
    except ResponseError:
        pass
    return None


def _get_prediction(client, response):
    """Get flight choice prediction scores. Returns dict of offer_id -> probability."""
    try:
        pred_response = client.shopping.flight_offers.prediction.post(response.result)
        predictions = {}
        for offer in pred_response.data:
            predictions[offer["id"]] = offer.get("choiceProbability", "N/A")
        return predictions
    except ResponseError:
        return {}


def _compute_price_rating(price, all_prices_across_dests):
    """Rate a price relative to all prices across all searched destinations."""
    if not all_prices_across_dests:
        return None, {}
    all_sorted = sorted(all_prices_across_dests)
    n = len(all_sorted)
    mn = all_sorted[0]
    mx = all_sorted[-1]
    q1 = all_sorted[n // 4] if n >= 4 else mn
    med = all_sorted[n // 2]
    q3 = all_sorted[(3 * n) // 4] if n >= 4 else mx

    if price <= q1:
        rating = "great"
    elif price <= med:
        rating = "good"
    elif price <= q3:
        rating = "fair"
    else:
        rating = "high"

    metrics = {"min": mn, "q1": q1, "median": med, "q3": q3, "max": mx}
    return rating, metrics


@app.route("/api/inspirations")
def inspirations():
    """Get cheapest flight offers to popular destinations with predictions."""
    origin = request.args.get("origin", "").upper()
    duration = request.args.get("duration", type=int)
    adults = request.args.get("adults", 1, type=int)
    children = request.args.get("children", 0, type=int)
    infants = request.args.get("infants", 0, type=int)
    if not origin:
        return jsonify({"error": "origin is required"}), 400

    dep_date = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    ret_date = None
    if duration:
        ret_date = (datetime.now() + timedelta(days=7 + duration)).strftime("%Y-%m-%d")

    client = get_client()
    dests = [d for d in POPULAR_DESTINATIONS if d != origin]

    # Phase 1: Search economy for all destinations in parallel
    economy_results = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {
            pool.submit(_search_dest, client, origin, dest, dep_date, ret_date,
                        adults=adults, children=children, infants=infants): dest
            for dest in dests
        }
        for future in futures:
            result = future.result()
            if result:
                economy_results.append(result)

    # Collect all economy prices across destinations for relative comparison
    all_economy_prices = []
    for _, _, _, prices in economy_results:
        all_economy_prices.extend(prices)

    # Phase 2: Get predictions for economy results in parallel
    long_haul_dests = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        pred_futures = {
            pool.submit(_get_prediction, client, response): (dest, offer)
            for dest, response, offer, _ in economy_results
        }
        for future in pred_futures:
            dest, offer = pred_futures[future]
            preds = future.result()
            offer["_prediction"] = preds.get(offer["id"], "N/A")

    for dest, _, offer, _ in economy_results:
        if _get_flight_hours(offer) > 6:
            long_haul_dests.append(dest)

    # Phase 3: Search business class for long-haul (>6h) in parallel
    business_results = []
    if long_haul_dests:
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {
                pool.submit(_search_dest, client, origin, dest, dep_date, ret_date, "BUSINESS",
                            adults=adults, children=children, infants=infants): dest
                for dest in long_haul_dests
            }
            for future in futures:
                result = future.result()
                if result:
                    business_results.append(result)

        all_biz_prices = []
        for _, _, _, prices in business_results:
            all_biz_prices.extend(prices)

        with ThreadPoolExecutor(max_workers=5) as pool:
            pred_futures = {
                pool.submit(_get_prediction, client, response): (dest, offer)
                for dest, response, offer, _ in business_results
            }
            for future in pred_futures:
                dest, offer = pred_futures[future]
                preds = future.result()
                offer["_prediction"] = preds.get(offer["id"], "N/A")
    else:
        all_biz_prices = []

    # Build response
    def build_entry(dest, offer, dest_prices, all_prices, travel_class):
        hours = _get_flight_hours(offer)
        grand_total = float(offer["price"]["total"])

        # Per-person price from travelerPricings
        tp = offer.get("travelerPricings", [])
        per_person = float(tp[0]["price"]["total"]) if tp else grand_total

        price_rating, price_metrics = _compute_price_rating(per_person, all_prices)

        # Also include this destination's own price range (per-person)
        dest_range = {"min": min(dest_prices), "max": max(dest_prices)} if dest_prices else None

        entry = {
            "destination": dest,
            "departureDate": dep_date,
            "price": {
                "total": offer["price"]["total"],
                "perPerson": str(per_person),
                "grandTotal": offer["price"].get("grandTotal", offer["price"]["total"]),
            },
            "flightHours": round(hours, 1),
            "prediction": offer.get("_prediction", "N/A"),
            "travelClass": travel_class,
            "priceMetrics": price_metrics if price_metrics else None,
            "priceRating": price_rating,
            "destPriceRange": dest_range,
        }
        if duration:
            entry["returnDate"] = ret_date
            entry["duration"] = duration
        return entry

    economy = sorted(
        [build_entry(d, o, p, all_economy_prices, "ECONOMY") for d, _, o, p in economy_results],
        key=lambda x: float(x["price"]["total"]),
    )
    business = sorted(
        [build_entry(d, o, p, all_biz_prices, "BUSINESS") for d, _, o, p in business_results],
        key=lambda x: float(x["price"]["total"]),
    )

    return jsonify({"economy": economy, "business": business})


@app.route("/api/search")
def search():
    """Search flight offers."""
    origin = request.args.get("origin", "").upper()
    destination = request.args.get("destination", "").upper()
    date = request.args.get("date")
    return_date = request.args.get("returnDate")
    adults = request.args.get("adults", "1")
    children = request.args.get("children", "0")
    infants = request.args.get("infants", "0")
    max_results = request.args.get("max", "10")

    if not origin or not destination or not date:
        return jsonify({"error": "origin, destination, and date are required"}), 400

    try:
        params = {
            "originLocationCode": origin,
            "destinationLocationCode": destination,
            "departureDate": date,
            "adults": int(adults),
            "max": int(max_results),
            "currencyCode": "USD",
        }
        if return_date:
            params["returnDate"] = return_date
        if int(children) > 0:
            params["children"] = int(children)
        if int(infants) > 0:
            params["infants"] = int(infants)

        response = get_client().shopping.flight_offers_search.get(**params)
        return jsonify(response.data)
    except ResponseError as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/confirm", methods=["POST"])
def confirm():
    """Confirm pricing for a selected flight offer."""
    body = request.get_json()
    if not body:
        return jsonify({"error": "flight offer payload is required"}), 400

    try:
        response = get_client().shopping.flight_offers.pricing.post(body)
        return jsonify(response.data)
    except ResponseError as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/book", methods=["POST"])
def book():
    """Book a confirmed flight offer with payment."""
    body = request.get_json()
    if not body:
        return jsonify({"error": "request body is required"}), 400

    flight_offer = body.get("flightOffer")
    travelers = body.get("travelers")
    payment = body.get("payment")

    if not flight_offer or not travelers:
        return jsonify({"error": "flightOffer and travelers are required"}), 400

    flight_offers = [flight_offer] if not isinstance(flight_offer, list) else flight_offer
    travelers_list = [travelers] if not isinstance(travelers, list) else travelers

    order_body = {
        "data": {
            "type": "flight-order",
            "flightOffers": flight_offers,
            "travelers": travelers_list,
        }
    }

    if payment:
        order_body["data"]["formOfPayment"] = {
            "creditCard": {
                "brand": payment.get("brand", "VI"),
                "binNumber": payment["number"][:6],
                "cardNumber": payment["number"],
                "expiryDate": payment["expiryDate"],
                "holder": payment["holder"],
            }
        }

    try:
        client = get_client()
        response = client.post("/v1/booking/flight-orders", order_body)
        return jsonify(response.data)
    except ResponseError as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True, port=5001)
