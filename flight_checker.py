#!/usr/bin/env python3
"""Flight ticket checker using the Amadeus Self-Service API.

Sign up for free API keys at: https://developers.amadeus.com
Set your credentials as environment variables:
    export AMADEUS_API_KEY="your_api_key"
    export AMADEUS_API_SECRET="your_api_secret"
"""

import argparse
import os
import sys
from datetime import datetime, timedelta

from amadeus import Client, ResponseError


def get_client():
    api_key = os.environ.get("AMADEUS_API_KEY")
    api_secret = os.environ.get("AMADEUS_API_SECRET")

    if not api_key or not api_secret:
        print("Error: Set AMADEUS_API_KEY and AMADEUS_API_SECRET environment variables.")
        print("Sign up at https://developers.amadeus.com to get free API keys.")
        sys.exit(1)

    return Client(client_id=api_key, client_secret=api_secret)


def search_flights(origin, destination=None, date=None, adults=1, max_results=10):
    """Search for flight offers from an origin airport."""
    client = get_client()

    if date is None:
        date = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")

    params = {
        "originLocationCode": origin.upper(),
        "departureDate": date,
        "adults": adults,
        "max": max_results,
        "currencyCode": "USD",
    }

    if destination:
        params["destinationLocationCode"] = destination.upper()
        return _search_with_destination(client, params)
    else:
        return _search_popular_destinations(client, origin, params)


def _search_with_destination(client, params):
    """Search flights to a specific destination."""
    try:
        response = client.shopping.flight_offers_search.get(**params)
        return _parse_offers(response.data)
    except ResponseError as e:
        print(f"API error: {e}")
        return []


def _search_popular_destinations(client, origin, base_params):
    """Search flights to popular destinations from the origin."""
    popular_destinations = ["JFK", "LAX", "ORD", "LHR", "CDG", "DXB", "NRT", "SIN", "SFO", "MIA"]
    popular_destinations = [d for d in popular_destinations if d != origin.upper()]

    all_offers = []
    print(f"\nSearching flights from {origin.upper()} to popular destinations...\n")

    for dest in popular_destinations:
        params = {**base_params, "destinationLocationCode": dest, "max": 3}
        try:
            response = client.shopping.flight_offers_search.get(**params)
            offers = _parse_offers(response.data)
            all_offers.extend(offers)
        except ResponseError:
            continue  # skip destinations with no flights

    all_offers.sort(key=lambda x: x["price"])
    return all_offers


def _parse_offers(data):
    """Parse flight offer data into a readable format."""
    offers = []
    for offer in data:
        for itinerary in offer.get("itineraries", []):
            segments = itinerary.get("segments", [])
            if not segments:
                continue

            first_seg = segments[0]
            last_seg = segments[-1]
            stops = len(segments) - 1

            total_duration = itinerary.get("duration", "N/A")
            if total_duration.startswith("PT"):
                total_duration = total_duration[2:].lower()

            carriers = ", ".join(seg["carrierCode"] for seg in segments)

            offers.append({
                "origin": first_seg["departure"]["iataCode"],
                "destination": last_seg["arrival"]["iataCode"],
                "departure": first_seg["departure"]["at"],
                "arrival": last_seg["arrival"]["at"],
                "duration": total_duration,
                "stops": stops,
                "carriers": carriers,
                "price": float(offer["price"]["total"]),
                "currency": offer["price"]["currency"],
            })
    return offers


def display_offers(offers):
    """Display flight offers in a formatted table."""
    if not offers:
        print("No flights found.")
        return

    header = f"{'Route':<14} {'Departure':<18} {'Arrival':<18} {'Duration':<10} {'Stops':<6} {'Airline':<10} {'Price':>10}"
    print(header)
    print("-" * len(header))

    for o in offers:
        dep = o["departure"].replace("T", " ")[:16]
        arr = o["arrival"].replace("T", " ")[:16]
        route = f"{o['origin']}->{o['destination']}"
        price = f"${o['price']:.2f}"
        stops = "Direct" if o["stops"] == 0 else f"{o['stops']} stop{'s' if o['stops'] > 1 else ''}"

        print(f"{route:<14} {dep:<18} {arr:<18} {o['duration']:<10} {stops:<6} {o['carriers']:<10} {price:>10}")


def main():
    parser = argparse.ArgumentParser(description="Check flight tickets from a given origin.")
    parser.add_argument("origin", help="Origin airport IATA code (e.g., JFK, LAX, SFO)")
    parser.add_argument("-d", "--destination", help="Destination airport IATA code (optional — searches popular routes if omitted)")
    parser.add_argument("--date", help="Departure date in YYYY-MM-DD format (default: 7 days from now)")
    parser.add_argument("-n", "--adults", type=int, default=1, help="Number of adult passengers (default: 1)")
    parser.add_argument("--max", type=int, default=10, help="Max results per destination (default: 10)")

    args = parser.parse_args()

    if args.date:
        try:
            datetime.strptime(args.date, "%Y-%m-%d")
        except ValueError:
            print("Error: Date must be in YYYY-MM-DD format.")
            sys.exit(1)

    print(f"Searching flights from {args.origin.upper()}...")
    offers = search_flights(
        origin=args.origin,
        destination=args.destination,
        date=args.date,
        adults=args.adults,
        max_results=args.max,
    )
    display_offers(offers)


if __name__ == "__main__":
    main()
