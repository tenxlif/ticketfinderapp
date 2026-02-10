# Flight Ticket Finder App

## Overview

A web application for searching, comparing, and booking flights using the Amadeus Self-Service API. Built with Flask (Python) backend and a vanilla HTML/CSS/JS single-page frontend.

## Project Structure

```
ticketfinderapp/
  app.py                  # Flask backend with REST API endpoints
  flight_checker.py       # Original CLI script (standalone)
  requirements.txt        # Python dependencies (amadeus, flask)
  templates/
    index.html            # Single-page app (SPA) frontend
```

## Setup

```bash
pip install -r requirements.txt
export AMADEUS_API_KEY="5ARc8cHEvTuibuyBc7GhGejoOAAGMjkx"
export AMADEUS_API_SECRET="Etbu43xMzCscPLAw"
python3 app.py
# Open http://localhost:5001
```

- Port 5001 (not 5000, which conflicts with macOS AirPlay Receiver)
- Amadeus **test environment** (sandbox) — no real charges, limited data
- Fixed SSL cert issue on macOS by upgrading `certifi` package

## API Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/` | GET | Serve the SPA |
| `/api/inspirations` | GET | Cheapest destinations from origin with predictions + business class |
| `/api/search` | GET | Search flight offers for a specific route |
| `/api/confirm` | POST | Confirm/verify pricing of a selected offer |
| `/api/book` | POST | Book flight with traveler details and payment |

## User Flow (3 Steps)

1. **Search** — Enter origin, optional destination, date, trip duration, passengers (adults/children/infants). If no destination, shows inspirations with deal ratings.
2. **Confirm** — Click a flight offer, price is confirmed via Amadeus pricing API. Shows per-person and total price.
3. **Book** — Enter traveler details + credit card info, submit to create booking order.

## Amadeus SDK Usage (v12.0.0)

### APIs Used

| API | SDK Call | Purpose |
|---|---|---|
| Flight Offers Search | `client.shopping.flight_offers_search.get(...)` | Search flights |
| Flight Offers Price | `client.shopping.flight_offers.pricing.post(offer)` | Confirm pricing |
| Flight Choice Prediction | `client.shopping.flight_offers.prediction.post(response.result)` | Predict likelihood of selection |
| Flight Create Orders | `client.post("/v1/booking/flight-orders", body)` | Book flight (raw post for payment support) |

### Key Implementation Details

- **Flight Choice Prediction**: Takes `.result` (not `.data`) from search response. Returns `choiceProbability` per offer.
- **Booking with Payment**: The SDK's `flight_orders.post(flight, travelers)` only accepts 2 params and cannot include `formOfPayment`. Must use `client.post("/v1/booking/flight-orders", body)` directly to include credit card details.
- **`formOfPayment` structure**:
  ```python
  {"creditCard": {"brand": "VI", "binNumber": "411111", "cardNumber": "4111111111111111", "expiryDate": "2028-08", "holder": "JOHN DOE"}}
  ```
- **`travelClass`** parameter (e.g., `"BUSINESS"`) can be passed as kwarg to `flight_offers_search.get()` even though not documented in SDK — it passes through to the REST API.
- **Duration format**: ISO 8601 `PT6H30M` — parsed with regex.

### Decommissioned APIs

- **Flight Price Analysis** (`/v1/analytics/itinerary-price-metrics`) — returns **410 Gone**. Was the `amadeus.analytics.itinerary_price_metrics.get()` endpoint. No replacement exists.
- **Flight Inspiration Search** (`/v1/shopping/flight-destinations`) — returns **500** in test env. Fallback implemented: search popular destinations individually.

### Price Comparison (Replacement for decommissioned API)

Since the price metrics API is dead, deal ratings are computed from search results:
- Fetch up to 10 offers per destination
- Collect all prices across all destinations
- Compute quartiles (min, Q1, median, Q3, max)
- Rate: `great` (<=Q1), `good` (<=median), `fair` (<=Q3), `high` (>Q3)

## Frontend Architecture

- **Single-page app** with 3 views toggled via `showView('search'|'confirm'|'book')`
- **Step indicator** at top tracks progress (Search > Confirm > Book)
- **Dark theme** using CSS custom properties
- **Inspiration chips** show: destination, price/person, deal badge, price bar, flight hours, prediction score
- **Two sections** in inspirations: Economy Class and Business Class (for >6h flights)
- **Hover tooltips** on all data labels showing raw API response values
- **Price display**: Always shows per-person price, plus total when multiple passengers
- **Card input formatting**: Auto-spaces card number, auto-slashes expiry

## Passenger Types

- **Adults (12+)**: `travelerType: "ADULT"` — full contact info required
- **Children (2-11)**: `travelerType: "CHILD"` — full contact info required
- **Infants (<2)**: `travelerType: "HELD_INFANT"`, `associatedAdultId: "1"` — no contact info, linked to first adult

## Backend Architecture

- **ThreadPoolExecutor** (max_workers=5) for parallel API calls:
  - Phase 1: Search all destinations in parallel
  - Phase 2: Get predictions in parallel
  - Phase 3: Search business class for long-haul destinations in parallel
- **Singleton Amadeus client** cached in `_client` global
- **Graceful fallbacks**: If an API fails for a destination, it's silently skipped

## Gotchas & Lessons Learned

1. **macOS Python SSL**: `[SSL: CERTIFICATE_VERIFY_FAILED]` — fix by running `pip install --upgrade certifi` or the Install Certificates command
2. **Port 5000**: Conflicts with AirPlay Receiver on macOS — use 5001+
3. **Amadeus test env**: Limited data, some APIs return 500. Flight destinations API doesn't work, prediction API may return empty for some routes.
4. **price.total vs price.grandTotal**: Both exist in Amadeus responses. `total` is per-person, `grandTotal` is the overall total (same value for 1 adult).
5. **SDK flight_orders.post()**: Only takes `(flight, travelers)` — cannot add payment. Must use raw `client.post()`.
6. **Prediction API input**: Pass `response.result` (full JSON response), NOT `response.data` (just the offers array).
