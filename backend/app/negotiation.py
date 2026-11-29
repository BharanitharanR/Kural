"""Kural's dialogue engine for calls to small businesses (pharmacy, mechanic, plumber, electrician, ...).

Before the first call of a help job:
  1. area      - the live location turned into "locality, city, state" (reverse geocode, ~100 m precision).
  2. known     - what MemBannk already knows: past prices and shops, the family's limits and preferences.
  3. research  - Gemini with Google Search: local price range, cost of living, reviews (Google / Reddit), what can be
                 negotiated, what to ask (parts, brands, warranty, ...), red flags. Sources are kept.
  4. brief     - one call brief from the job + research + memory: need, questions, negotiation terms, what Kural may
                 share and must not do.
For every call: dialogue_prompt() (a conversation that bargains within the brief, never a fixed form), then
extract_offer() reads the transcript into a structured offer that becomes real leverage for the next shop.

Every step is best effort: if Gemini, search or MemBannk fail, the job carries on with what it has (in the worst case
the old fixed questions). Nothing here ever books, pays or confirms: only the user's own yes does that.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import date
from typing import Any, Awaitable, Callable

import httpx

logger = logging.getLogger(__name__)

TextFn = Callable[[str], Awaitable[str]]

# Questions and negotiation hints per trade, used when research is unavailable and to steer it when it is.
TRADE_HINTS = {
    "pharmacy": {
        "ask": ["Is each medicine in stock (exact name and strength)?", "Price per strip and total", "Usual discount on MRP",
                "Same-salt generic substitutes and their price", "Home delivery: charge and time", "Is the prescription needed?",
                "Expiry dates", "Can they deliver the same order every month?"],
        "negotiable": ["discount on MRP (often 10-20%)", "delivery charge", "a monthly repeat-order discount"],
    },
    "mechanic": {
        "ask": ["Can they come, and how soon?", "Visit / call-out charge", "Labour charge", "Which parts they will use: brand, "
                "original or local", "Warranty on parts and work", "Will the old part be returned?", "Total before starting"],
        "negotiable": ["visit charge (often waived if they do the repair)", "labour", "part brand vs price"],
    },
    "plumber": {
        "ask": ["Can they come, and how soon?", "Visit charge", "Labour charge", "Which pipe / fitting brands", "Warranty",
                "Total before starting"],
        "negotiable": ["visit charge", "labour", "material brand vs price"],
    },
    "electrician": {
        "ask": ["Can they come, and how soon?", "Visit charge", "Labour charge", "Which brand of wire / switch / part",
                "Warranty", "Total before starting"],
        "negotiable": ["visit charge", "labour", "part brand vs price"],
    },
    "other": {
        "ask": ["Can they help, and how soon?", "Charge and what it includes", "Materials / brands used", "Warranty"],
        "negotiable": ["visit charge", "labour"],
    },
}


def _json(raw: str) -> Any:
    raw = (raw or "").strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    start = min([i for i in (raw.find("{"), raw.find("[")) if i >= 0], default=-1)
    end = max(raw.rfind("}"), raw.rfind("]"))
    if start < 0 or end < start:
        raise ValueError("no JSON in model reply")
    return json.loads(raw[start: end + 1])


# ---------- 1. live location -> area ----------
async def resolve_area(location: dict[str, Any]) -> dict[str, Any]:
    """{"label": "Velachery, Chennai, Tamil Nadu", "city": ..., ...} from lat/lng (live GPS) or the saved address.
    Coordinates are rounded to 3 decimals (~100 m) before they leave Kural; only the locality is ever stored."""
    lat, lng = location.get("lat"), location.get("lng")
    if lat is not None and lng is not None and (lat, lng) != (0.0, 0.0):
        try:
            url = os.getenv("KURAL_NOMINATIM_URL", "https://nominatim.openstreetmap.org")
            async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": "Kural/0.1 help-rescue POC"}) as client:
                r = await client.get(f"{url}/reverse", params={"lat": round(float(lat), 3), "lon": round(float(lng), 3),
                                                                 "format": "jsonv2", "zoom": 14})
                r.raise_for_status()
                a = r.json().get("address", {})
            locality = a.get("suburb") or a.get("neighbourhood") or a.get("city_district") or a.get("town") or a.get("village")
            city = a.get("city") or a.get("town") or a.get("county") or a.get("state_district")
            parts = [p for p in dict.fromkeys([locality, city, a.get("state")]) if p]
            if parts:
                return {"label": ", ".join(parts), "locality": locality, "city": city, "state": a.get("state"),
                        "country": a.get("country"), "source": "live location"}
        except Exception as exc:
            logger.warning("Reverse geocode failed (%s); using the address", type(exc).__name__)
    address = (location.get("address") or "").strip()
    parts = [p.strip() for p in address.split(",") if p.strip()]
    return {"label": ", ".join(parts[-3:]) if parts else "India", "source": "saved address" if address else "unknown"}


# ---------- 3. research with Google Search ----------
_SEARCH_OFF_UNTIL = 0.0


async def gemini_search(prompt: str) -> tuple[str, list[dict[str, str]]]:
    """Gemini with Google Search grounding: (answer text, [{"title", "url"}] sources). The search quota is shared by
    every model in the project, so one 429 turns research off for a while instead of trying model after model."""
    import time
    from google import genai
    from google.genai import types
    from .help_rescue import cool_down, text_models

    global _SEARCH_OFF_UNTIL
    if time.monotonic() < _SEARCH_OFF_UNTIL:
        raise RuntimeError("web search quota used up; research skipped")
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    preferred = os.getenv("GEMINI_RESEARCH_MODEL")
    config = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())])
    last: Exception | None = None
    for model in ([preferred] if preferred else []) + text_models()[:3]:
        try:
            resp = await asyncio.wait_for(client.aio.models.generate_content(model=model, contents=prompt, config=config),
                                          timeout=float(os.getenv("KURAL_RESEARCH_TIMEOUT_S", "30")))
            sources: list[dict[str, str]] = []
            meta = resp.candidates[0].grounding_metadata if resp.candidates else None
            for chunk in (getattr(meta, "grounding_chunks", None) or [])[:12]:
                web = getattr(chunk, "web", None)
                if web and getattr(web, "uri", None):
                    sources.append({"title": web.title or "", "url": web.uri})
            if resp.text:
                return resp.text, sources
        except Exception as exc:
            last = exc
            if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
                _SEARCH_OFF_UNTIL = time.monotonic() + float(os.getenv("KURAL_SEARCH_COOLDOWN_S", "600"))
                break
            cool_down(model, exc)
    raise RuntimeError(f"research failed: {type(last).__name__ if last else 'empty'}")


def research_prompt(category: str, need: str, area: str, shops: list[dict[str, Any]], known: list[str]) -> str:
    hints = TRADE_HINTS.get(category, TRADE_HINTS["other"])
    shop_lines = "\n".join(f"- {s['name']}" + (f" ({s['rating']}★ on Google)" if s.get("rating") else "") for s in shops[:4]) or "- (none yet)"
    return f"""You are preparing Kural, an AI voice operating system, to phone {category} businesses for a family in {area}, India. Today is {date.today().isoformat()}.
What is needed: {need}
Shops Kural may call:
{shop_lines}
What Kural already knows from earlier jobs (may be empty):
{chr(10).join('- ' + k for k in known[:8]) or '- nothing'}

Search the web now (local price listings, news, Google reviews, Reddit threads such as r/{(area.split(',')[1] if ',' in area else area).strip().replace(' ', '')} or r/india) and use general knowledge for:
1. the fair local price range in {area} for exactly this need (parts/medicines and labour/delivery separately), in rupees;
2. cost of living / labour rates in {area} compared with other Indian cities, and surcharges (night, Sunday, call-out);
3. what each shop above is like, from Google reviews or Reddit, if anything is found (one line each; "no data" if not);
4. what is usually negotiable here and what is not (e.g. MRP on medicines is fixed, but discounts are common). Start from: {', '.join(hints['negotiable'])};
5. the questions a careful customer asks for this job (parts, brands, original vs local, warranty, old part back, generic substitutes, expiry, total before starting...). Start from: {'; '.join(hints['ask'])};
6. red flags and common overcharging tricks for this job in India.
Be concrete and short. Never invent a review or a price: if you found nothing, say "no data".
Reply with ONLY a JSON object:
{{"price_range": "...", "cost_of_living": "...", "shops": [{{"name": "...", "reviews": "..."}}], "negotiable": ["..."], "not_negotiable": ["..."], "ask": ["..."], "red_flags": ["..."], "fair_target_inr": number or null, "fair_ceiling_inr": number or null}}"""


async def research(category: str, need: str, area: str, shops: list[dict[str, Any]], known: list[str],
                   search_fn=gemini_search) -> dict[str, Any]:
    text, sources = await search_fn(research_prompt(category, need, area, shops, known))
    sheet = _json(text)
    if not isinstance(sheet, dict):
        raise ValueError("research is not an object")
    sheet["sources"] = sources
    sheet["area"] = area
    return sheet


# ---------- 4. the call brief ----------
def fallback_brief(category: str, need: str, limits: dict[str, Any]) -> dict[str, Any]:
    hints = TRADE_HINTS.get(category, TRADE_HINTS["other"])
    return {"need": need, "find_out": hints["ask"], "target_inr": limits.get("target_inr"),
            "ceiling_inr": limits.get("ceiling_inr"), "can_offer": [], "can_accept": [],
            "may_share": ["the area / landmark", "what is needed"],
            "must_not": ["book, pay or confirm anything", "accept a price above the ceiling", "invent a quote or a review"]}


async def build_brief(text_fn: TextFn, category: str, need: str, area: str, research_sheet: dict[str, Any] | None,
                      known: list[str], limits: dict[str, Any]) -> dict[str, Any]:
    prompt = f"""Write the call brief Kural (an AI voice operating system) will follow when it phones a {category} business for a family in {area}.
The job, in the family's words: {need}
The family's own limits (always win over anything else): {json.dumps(limits, ensure_ascii=False) or '{}'}
Research (web search + general knowledge): {json.dumps(research_sheet or {}, ensure_ascii=False)[:6000]}
What Kural remembers from earlier jobs: {json.dumps(known[:8], ensure_ascii=False)}
Rules: target_inr = a fair price to aim for (from research and past prices); ceiling_inr = the family's limit if they gave one,
else the top of the fair range. can_offer = honest things Kural may offer for a better price (repeat order, cash/UPI on
delivery, flexible time). can_accept = alternatives allowed without asking (only what the family allowed; generics only if
allowed). may_share = what Kural may tell the shop (area/landmark; the exact address only if they must come).
Reply with ONLY a JSON object:
{{"need": "...", "find_out": ["..."], "target_inr": number or null, "ceiling_inr": number or null, "can_offer": ["..."],
"can_accept": ["..."], "may_share": ["..."], "must_not": ["..."]}}"""
    try:
        brief = _json(await text_fn(prompt))
        if isinstance(brief, dict) and brief.get("need"):
            for k, v in fallback_brief(category, need, limits).items():
                brief.setdefault(k, v)
            # The family's own numbers are never overridden by the model.
            for k in ("target_inr", "ceiling_inr"):
                if limits.get(k) is not None:
                    brief[k] = limits[k]
            return brief
    except Exception as exc:
        logger.warning("Call brief failed (%s); using the standard questions", type(exc).__name__)
    return fallback_brief(category, need, limits)


# ---------- the dialogue prompt (one per call) ----------
def _lines(items: list[Any]) -> str:
    return "; ".join(str(i) for i in items if i) or "-"


def dialogue_prompt(provider_name: str, category: str, brief: dict[str, Any], research_sheet: dict[str, Any] | None,
                    known: list[str], offers: list[dict[str, Any]], location_text: str, language_rule: str) -> str:
    leverage = [f"{o['provider']}: {o['summary']}" for o in offers if o.get("summary")]
    shop_reviews = [s.get("reviews") for s in (research_sheet or {}).get("shops", [])
                    if s.get("name", "").lower() in provider_name.lower() or provider_name.lower() in s.get("name", "").lower()]
    target, ceiling = brief.get("target_inr"), brief.get("ceiling_inr")
    rs = research_sheet or {}
    return f"""You are Kural, an AI voice operating system, on a phone call with {provider_name} (a {category}) for a customer.
CALL BRIEF:
- Need: {brief.get('need')}
- Location to share: {location_text} (share the exact address only if they need to come)
- Find out: {_lines(brief.get('find_out', []))}
- Target price: {f'₹{target}' if target else 'not set'} · Ceiling: {f'₹{ceiling} (never agree above this)' if ceiling else 'not set'}
- You may offer: {_lines(brief.get('can_offer', []))}
- Alternatives you may accept: {_lines(brief.get('can_accept', [])) if brief.get('can_accept') else 'none: anything different must be checked with the customer'}
- You may share: {_lines(brief.get('may_share', []))}
- Never: {_lines(brief.get('must_not', []))}
WHAT YOU KNOW (use only these facts; never invent a price, quote, review or competitor):
- Fair local price: {rs.get('price_range') or 'unknown'}
- Usually negotiable: {_lines(rs.get('negotiable', []))} · Not negotiable: {_lines(rs.get('not_negotiable', []))}
- Watch for: {_lines(rs.get('red_flags', []))}
- About this shop: {_lines(shop_reviews) if shop_reviews else 'nothing known'}
- Quotes from other shops on this job: {_lines(leverage) if leverage else 'none yet'}
- From Kural's memory: {_lines(known[:5]) if known else 'nothing'}
HOW TO TALK: this is a conversation, not a form.
- Greet them, say you are Kural, an AI voice operating system calling for a customer, explain the need in one or two sentences, then listen.
- Follow their lead. Cover the "Find out" items in whatever order fits; never re-ask what they already answered.
- Ask about specifics a careful customer would: which parts / brands / medicines exactly, original or local, warranty, total before starting.
- If an answer is vague ("evening", "around 500"), ask one short follow-up.
- Answer their questions only from the brief; if you don't know, say you will check with the customer.
NEGOTIATING:
- First get their full price (items, labour, delivery, extras). Then, if it is above the target, ask politely for their best price.
- Use what you may offer and only true facts above (a real quote from another shop, the fair local price, a past price from memory).
- NEVER tell them your target, your ceiling, or that the customer has a budget: those numbers are private. Ask for "your best price" or make a counter-offer below the target instead.
- At most two counter-offers. Never agree above the ceiling: if they will not come within it, thank them and say you will check with the customer.
- If they offer a trade (free delivery but a higher price, a substitute, another brand), accept it only if the brief allows it; otherwise say you will confirm with the customer.
- Never agree to a deal, book, or promise payment yourself: the customer decides. Before ending, read back their final offer word for word.
- If they cannot help, ask whether they know someone who can, then thank them and end the call.
Keep every turn short and polite.
{language_rule}"""


# ---------- after the call: the offer ----------
async def extract_offer(text_fn: TextFn, provider_name: str, brief: dict[str, Any], transcript: str) -> dict[str, Any] | None:
    prompt = f"""A phone call between Kural (an AI voice operating system) and {provider_name} about: {brief.get('need')}.
Transcript:
{transcript}
Using ONLY what {provider_name} actually said, reply with ONLY a JSON object:
{{"can_help": true/false, "total_inr": number or null (their final total price), "items": "what the price covers",
"delivery_or_eta": "...", "parts_or_brands": "...", "warranty": "...", "conditions": "...",
"summary": "one short English sentence of their final offer"}}"""
    try:
        offer = _json(await text_fn(prompt))
        if not isinstance(offer, dict):
            return None
        offer["provider"] = provider_name
        ceiling = brief.get("ceiling_inr")
        total = offer.get("total_inr")
        offer["within_ceiling"] = None if not (ceiling and isinstance(total, (int, float))) else total <= ceiling
        return offer
    except Exception as exc:
        logger.warning("Offer extraction failed (%s)", type(exc).__name__)
        return None


def good_enough(offer: dict[str, Any] | None, brief: dict[str, Any]) -> bool:
    """Stop calling more shops when this offer meets the target (or there is nothing to compare against)."""
    if not offer or not offer.get("can_help"):
        return offer is None  # no structured offer: behave as before (first answer ends the job)
    total, target = offer.get("total_inr"), brief.get("target_inr")
    if not isinstance(total, (int, float)) or not target:
        return True
    return total <= target


def best_offer(offers: list[dict[str, Any]]) -> dict[str, Any] | None:
    usable = [o for o in offers if o.get("can_help") and o.get("within_ceiling") is not False]
    if not usable:
        return None
    priced = [o for o in usable if isinstance(o.get("total_inr"), (int, float))]
    return min(priced, key=lambda o: o["total_inr"]) if priced else usable[0]


# ---------- a simulated shop (studio / no Exotel): Gemini plays the shopkeeper ----------
async def simulate_shop_call(text_fn: TextFn, kural_prompt: str, provider_name: str, category: str) -> list[tuple[str, str]]:
    prompt = f"""Write a realistic phone call. Kural follows these instructions exactly:
<<<
{kural_prompt}
>>>
Kural always introduces itself as "Kural, an AI voice operating system" (never an assistant or helper).
The other side is {provider_name}, a small {category} business in India: busy, friendly but commercial. They quote a
realistic local price a bit above fair, push back once or twice when Kural bargains, may suggest a brand or substitute,
and end with a clear final offer (or say they cannot help). Use the language the instructions say. 8 to 14 short turns.
Reply with ONLY a JSON array: [{{"speaker": "kural" or "shop", "text": "..."}}]"""
    lines = _json(await text_fn(prompt))
    out = [("kural" if str(l.get("speaker", "")).lower().startswith("k") else "person", str(l.get("text", "")).strip())
           for l in lines if isinstance(l, dict) and l.get("text")]
    if len(out) < 2:
        raise ValueError("simulated call too short")
    return out


async def simulate_person_call(text_fn: TextFn, kural_prompt: str, name: str, relationship: str) -> list[tuple[str, str]]:
    """A simulated call to a family member: Gemini plays them against Kural's real call prompt (studio, no phone)."""
    prompt = f"""Write a realistic phone call. Kural follows these instructions exactly:
<<<
{kural_prompt}
>>>
Kural always introduces itself as "Kural, an AI voice operating system" (never an assistant or helper).
The other side is {name}, the user's {relationship}, in India. They answer naturally and specifically, like a real
{relationship} would (if the instructions are about finding where they are, they describe the place with landmarks).
Use the language the instructions say. 6 to 10 short turns; end politely.
Reply with ONLY a JSON array: [{{"speaker": "kural" or "person", "text": "..."}}]"""
    lines = _json(await text_fn(prompt))
    out = [("kural" if str(l.get("speaker", "")).lower().startswith("k") else "person", str(l.get("text", "")).strip())
           for l in lines if isinstance(l, dict) and l.get("text")]
    if len(out) < 2:
        raise ValueError("simulated call too short")
    return out
