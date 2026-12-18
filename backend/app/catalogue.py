"""One configurable system for every property type (FR-46): the services a property offers and its bookable facilities.

From the instructor's proposal (17 Dec 2026). Each property starts with the defaults of its type; the management company
switches services on or off per property, and adds facilities from the type's template:
  green  = recommended starting selection: added and bookable
  yellow = optional, depending on the development: added but switched off until the JMB turns it on
  (not listed) = generally not needed for this type
Services decide what the bot offers (e.g. no /book when "facilities_booking" is off) and which contractor trade a
service needs. Facility fees, deposits, guests and the longest booking are used by the booking agent (Day 10).
"""

from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text

# code: (label, contractor trade or None, group)
SERVICES: dict[str, tuple[str, str | None, str]] = {
    "plumbing": ("Plumbing and water supply", "plumbing", "Repairs"),
    "drainage": ("Drainage and blocked drain clearance", "plumbing", "Repairs"),
    "electrical": ("Electrical maintenance", "electrical", "Repairs"),
    "streetlights": ("Streetlight maintenance", "electrical", "Repairs"),
    "lift": ("Lift maintenance and breakdowns", "lift", "Repairs"),
    "water_tank": ("Water tank and pump maintenance", "plumbing", "Repairs"),
    "roof_leak": ("Roof and ceiling leakage inspection", "general", "Repairs"),
    "roads": ("Road, pothole and pavement repairs", "civil", "Repairs"),
    "fencing": ("Perimeter fencing maintenance", "civil", "Repairs"),
    "auto_gate": ("Automatic gate maintenance", "gate", "Repairs"),
    "playground": ("Playground maintenance", "general", "Repairs"),
    "pool": ("Swimming pool maintenance", "general", "Repairs"),
    "gym": ("Gym equipment maintenance", "general", "Repairs"),
    "common_cleaning": ("Common-area, corridor and staircase cleaning", "cleaning", "Cleaning and grounds"),
    "back_lane": ("Back-lane cleaning", "cleaning", "Cleaning and grounds"),
    "rubbish": ("Rubbish and bulky waste collection", "cleaning", "Cleaning and grounds"),
    "landscaping": ("Grass cutting, landscaping and gardening", "landscaping", "Cleaning and grounds"),
    "tree_trimming": ("Tree trimming", "landscaping", "Cleaning and grounds"),
    "pest_control": ("Pest control", "pest_control", "Cleaning and grounds"),
    "security": ("Security and guardhouse management", "security", "Security and access"),
    "access_cards": ("Access card management", "security", "Security and access"),
    "parking": ("Parking management", "security", "Security and access"),
    "facilities_booking": ("Facilities booking", None, "Residents"),
    "renovation": ("Renovation applications and permits", None, "Residents"),
    "fees": ("Maintenance fee collection", None, "Money"),
    "water_billing": ("Water billing", None, "Money"),
    "payment_reminders": ("Outstanding payment reminders", None, "Money"),
}

_LANDED = ["plumbing", "drainage", "streetlights", "roads", "rubbish", "landscaping", "pest_control", "security",
           "fees", "renovation", "facilities_booking"]
KIND_SERVICES: dict[str, list[str]] = {
    "semi_d": [*_LANDED, "electrical", "tree_trimming", "fencing", "auto_gate"],
    "terrace": [*_LANDED, "back_lane", "playground"],
    "condominium": ["plumbing", "electrical", "lift", "common_cleaning", "pool", "gym", "landscaping", "pest_control",
                    "rubbish", "water_tank", "roof_leak", "security", "access_cards", "parking", "facilities_booking",
                    "renovation", "fees", "water_billing", "payment_reminders"],
    "apartment": ["plumbing", "electrical", "lift", "common_cleaning", "drainage", "rubbish", "pest_control",
                  "water_tank", "roof_leak", "parking", "security", "playground", "renovation", "fees",
                  "water_billing", "payment_reminders", "facilities_booking"],
}
KIND_SERVICES["serviced_apartment"] = KIND_SERVICES["condominium"]

# code: (name, purpose, opens, closes, slot minutes, capacity, needs approval, fee RM, deposit RM, max guests, max slots)
FACILITIES: dict[str, tuple] = {
    "hall": ("Multipurpose hall", "Weddings, birthdays and functions", "09:00", "23:00", 240, 1, True, 200, 300, 150, 1),
    "bbq": ("BBQ area", "Family gatherings", "10:00", "23:00", 240, 1, True, 50, 100, 30, 1),
    "clubhouse": ("Clubhouse", "Private events", "09:00", "22:00", 180, 1, True, 100, 200, 60, 1),
    "pool": ("Swimming pool", "Reserved swimming sessions", "07:00", "21:00", 60, 20, False, 0, 0, 4, 2),
    "gym": ("Gym", "Exercise sessions", "06:00", "23:00", 60, 8, False, 0, 0, 1, 2),
    "badminton": ("Badminton court", "Sports activities", "07:00", "22:00", 60, 1, False, 0, 0, 6, 2),
    "basketball": ("Basketball court", "Sports activities", "07:00", "22:00", 60, 1, False, 0, 0, 12, 2),
    "futsal": ("Futsal court", "Sports activities", "07:00", "22:00", 60, 1, False, 0, 0, 14, 2),
    "tennis": ("Tennis court", "Sports activities", "07:00", "22:00", 60, 1, False, 0, 0, 4, 2),
    "squash": ("Squash court", "Sports activities", "07:00", "22:00", 60, 1, False, 0, 0, 4, 2),
    "field": ("Community field", "Sports day and events", "07:00", "19:00", 240, 1, True, 50, 100, 200, 2),
    "gazebo": ("Community gazebo", "Small gatherings", "08:00", "22:00", 120, 1, False, 0, 0, 15, 2),
    "meeting": ("Meeting room", "Meetings and residents' association", "09:00", "21:00", 60, 1, False, 0, 0, 12, 3),
    "function_room": ("Function room", "Private events", "09:00", "23:00", 240, 1, True, 150, 200, 50, 1),
    "karaoke": ("Karaoke room", "Entertainment", "10:00", "23:00", 120, 1, False, 30, 50, 10, 2),
    "theatre": ("Mini theatre", "Movie screenings", "10:00", "23:00", 180, 1, False, 30, 50, 15, 1),
    "games": ("Games room", "Indoor recreation", "09:00", "22:00", 60, 1, False, 0, 0, 8, 2),
    "reading": ("Reading room", "Study sessions", "08:00", "22:00", 60, 10, False, 0, 0, 1, 3),
    "coworking": ("Co-working space", "Remote working", "08:00", "22:00", 60, 12, False, 0, 0, 1, 4),
    "sky_lounge": ("Sky lounge", "Private gatherings", "10:00", "23:00", 180, 1, True, 100, 200, 30, 1),
    "rooftop": ("Rooftop garden", "Events and gatherings", "09:00", "22:00", 180, 1, True, 100, 200, 40, 1),
    "guest_room": ("Guest room", "Visitor accommodation (half day)", "14:00", "22:00", 480, 1, True, 80, 100, 2, 1),
    "visitor_parking": ("Visitor parking", "Guest parking", "07:00", "23:00", 120, 10, False, 0, 0, 1, 3),
    "service_lift": ("Service lift", "Moving furniture and equipment", "09:00", "18:00", 120, 1, True, 0, 200, None, 2),
    "loading_bay": ("Loading bay", "Deliveries and moving", "09:00", "18:00", 60, 1, False, 0, 0, None, 2),
    "moving_slot": ("Moving-in/out slot", "Relocation schedule", "09:00", "18:00", 240, 1, True, 0, 300, None, 1),
    "ev_charging": ("EV charging station", "Electric vehicle charging", "00:00", "23:59", 120, 2, False, 10, 0, 1, 2),
    "sauna": ("Sauna and steam room", "Wellness sessions", "08:00", "22:00", 60, 4, False, 0, 0, 2, 1),
}

G, Y = "green", "yellow"  # recommended / optional (from the comparison table)
KIND_FACILITIES: dict[str, dict[str, str]] = {
    "semi_d": {"hall": G, "bbq": G, "badminton": G, "visitor_parking": G, "clubhouse": Y, "pool": Y, "gym": Y,
               "basketball": Y, "futsal": Y, "tennis": Y, "field": Y, "meeting": Y, "guest_room": Y, "moving_slot": Y,
               "ev_charging": Y, "gazebo": Y},
    "terrace": {"hall": G, "bbq": G, "badminton": G, "futsal": G, "field": G, "visitor_parking": G, "clubhouse": Y,
                "pool": Y, "gym": Y, "basketball": Y, "tennis": Y, "meeting": Y, "moving_slot": Y, "ev_charging": Y,
                "gazebo": Y},
    "condominium": {"hall": G, "bbq": G, "clubhouse": G, "pool": G, "gym": G, "badminton": G, "meeting": G,
                    "visitor_parking": G, "service_lift": G, "loading_bay": G, "moving_slot": G, "basketball": Y,
                    "futsal": Y, "tennis": Y, "squash": Y, "karaoke": Y, "theatre": Y, "coworking": Y, "sky_lounge": Y,
                    "guest_room": Y, "ev_charging": Y, "function_room": Y, "games": Y, "reading": Y, "rooftop": Y,
                    "sauna": Y},
    "apartment": {"hall": G, "badminton": G, "visitor_parking": G, "loading_bay": G, "moving_slot": G, "bbq": Y,
                  "clubhouse": Y, "pool": Y, "gym": Y, "basketball": Y, "futsal": Y, "tennis": Y, "field": Y,
                  "meeting": Y, "coworking": Y, "sky_lounge": Y, "service_lift": Y, "ev_charging": Y, "gazebo": Y},
}
KIND_FACILITIES["serviced_apartment"] = KIND_FACILITIES["condominium"]


def services_of(conn: Connection, property_id: int) -> dict[str, bool]:
    """Every service and whether this property offers it (saved choices, else the defaults of its type)."""
    kind = conn.execute(text("SELECT kind FROM properties WHERE id = :p"), {"p": property_id}).scalar_one()
    saved = dict(conn.execute(text("SELECT service_code, enabled FROM property_services WHERE property_id = :p"),
                              {"p": property_id}).all())
    defaults = set(KIND_SERVICES.get(kind, []))
    return {code: saved.get(code, code in defaults) for code in SERVICES}


def service_enabled(conn: Connection, property_id: int, code: str) -> bool:
    return services_of(conn, property_id).get(code, False)


def save_services(conn: Connection, property_id: int, enabled: dict[str, bool]) -> dict[str, bool]:
    for code, on in enabled.items():
        if code not in SERVICES:
            raise ValueError(f"Unknown service: {code}")
        conn.execute(text("INSERT INTO property_services (property_id, service_code, enabled) VALUES (:p, :c, :e) "
                          "ON CONFLICT (property_id, service_code) DO UPDATE SET enabled = EXCLUDED.enabled"),
                     {"p": property_id, "c": code, "e": on})
    if "water_billing" in enabled:  # the water page follows this service (FR-43)
        conn.execute(text("UPDATE fee_settings SET water_managed = :w WHERE property_id = :p"),
                     {"w": enabled["water_billing"], "p": property_id})
    return services_of(conn, property_id)


def add_template_facilities(conn: Connection, property_id: int) -> int:
    """Adds the type's facilities that this property does not have yet (same code or same name). Recommended ones are
    bookable at once; optional ones are added switched off. Returns how many were added."""
    kind = conn.execute(text("SELECT kind FROM properties WHERE id = :p"), {"p": property_id}).scalar_one()
    have = conn.execute(text("SELECT lower(code), lower(name) FROM facilities WHERE property_id = :p"),
                        {"p": property_id}).all()
    codes, names = {c for c, _ in have}, {n for _, n in have}
    added = 0
    for code, level in KIND_FACILITIES.get(kind, {}).items():
        name, purpose, opens, closes, slot, cap, approval, fee, deposit, guests, slots = FACILITIES[code]
        if code in codes or name.lower() in names:
            continue
        conn.execute(text(
            "INSERT INTO facilities (property_id, code, name, purpose, opens_at, closes_at, slot_minutes, capacity, "
            "needs_approval, fee_rm, deposit_rm, max_guests, max_slots, active) VALUES (:p, :c, :n, :pu, :o, :cl, :s, "
            ":cap, :a, :f, :d, :g, :ms, :act)"),
            {"p": property_id, "c": code, "n": name, "pu": purpose, "o": opens, "cl": closes, "s": slot, "cap": cap,
             "a": approval, "f": Decimal(fee), "d": Decimal(deposit), "g": guests, "ms": slots, "act": level == G})
        added += 1
    return added


def catalogue() -> dict[str, Any]:
    """For the website: the services grouped, and the labels."""
    groups: dict[str, list[dict[str, str]]] = {}
    for code, (label, trade, group) in SERVICES.items():
        groups.setdefault(group, []).append({"code": code, "label": label, "trade": trade or ""})
    return {"groups": groups}
