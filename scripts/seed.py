"""Demo data. Idempotent: safe to run on every start.

    python -m scripts.seed

Creates two tenants (so isolation can be shown), three widgets with fixed ids (so the customer site's snippets
work), and a handful of past submissions so the dashboard isn't empty. API keys come from DEMO_TENANT_A_KEY /
DEMO_TENANT_B_KEY; if unset, random ones are generated and printed.
"""

import os
import random
import uuid
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import Submission, Tenant, Widget
from app.security import generate_api_key, hash_api_key, hash_ip

TENANTS = [
    ("ten_demo_acme", "Acme Coffee Roasters (demo)", "DEMO_TENANT_A_KEY"),
    ("ten_demo_globex", "Globex Bikes (demo)", "DEMO_TENANT_B_KEY"),
]

WIDGETS = [
    dict(id="wdg_demo_signup", tenant_id="ten_demo_acme", type="signup_form", title="Get 10% off your first bag",
         description="Join the Acme newsletter. One email a month, no spam.",
         fields=[{"name": "email", "label": "Email", "type": "email", "required": True, "max_length": 254},
                 {"name": "name", "label": "First name", "type": "text", "required": False, "max_length": 80}],
         button_text="Subscribe",
         display={"theme_color": "#8a4b2a", "position": "inline", "success_message": "You're in! Check your inbox."},
         notify_email="owner@acme.test"),
    dict(id="wdg_demo_contact", tenant_id="ten_demo_acme", type="cta_popover", title="Questions about wholesale?",
         description="Leave a message and we reply within a day.",
         fields=[{"name": "email", "label": "Email", "type": "email", "required": True, "max_length": 254},
                 {"name": "phone", "label": "Phone", "type": "tel", "required": False, "max_length": 30},
                 {"name": "message", "label": "Message", "type": "textarea", "required": True, "max_length": 1000}],
         button_text="Contact us",
         display={"theme_color": "#1a7a4a", "position": "bottom-right", "success_message": "Thanks, talk soon."},
         notify_email="sales@acme.test"),
    dict(id="wdg_demo_globex", tenant_id="ten_demo_globex", type="contact_form", title="Book a test ride",
         description="", button_text="Book",
         fields=[{"name": "email", "label": "Email", "type": "email", "required": True, "max_length": 254}],
         display={"theme_color": "#2a4b8a", "position": "inline", "success_message": "Booked!"},
         notify_email="rides@globex.test"),
]

SAMPLE = [
    ("BD", "Bangladesh", "Dhaka"), ("DE", "Germany", "Berlin"), ("US", "United States", "Austin"),
    ("BR", "Brazil", "São Paulo"), ("JP", "Japan", "Tokyo"), (None, None, None),
]


def main() -> None:
    printed = []
    with SessionLocal() as db:
        for tid, name, env in TENANTS:
            key = os.environ.get(env) or None
            tenant = db.get(Tenant, tid)
            if tenant is None:
                key = key or generate_api_key()
                db.add(Tenant(id=tid, name=name, api_key_hash=hash_api_key(key)))
                printed.append((name, key))
            elif key and tenant.api_key_hash != hash_api_key(key):
                tenant.api_key_hash = hash_api_key(key)
                printed.append((name, key))
            elif key:
                printed.append((name, key))
        db.flush()

        for spec in WIDGETS:
            if db.get(Widget, spec["id"]) is None:
                db.add(Widget(allowed_origins=[], active=True, config_version=1, spam_blocked=0, webhook_url=None,
                              **spec))
        db.flush()

        if db.query(Submission).filter_by(widget_id="wdg_demo_signup").count() == 0:
            rnd = random.Random(42)
            now = datetime.now(timezone.utc)
            for i in range(24):
                cc, country, city = rnd.choice(SAMPLE)
                db.add(Submission(
                    id=str(uuid.uuid4()), widget_id="wdg_demo_signup", tenant_id="ten_demo_acme",
                    data={"email": f"reader{i}@example.com", "name": f"Reader {i}"},
                    ip_hash=hash_ip(f"seed-{i % 17}"), country=country, country_code=cc, city=city,
                    geo_provider="seed" if cc else None, origin="http://localhost:5500", user_agent="seed",
                    created_at=now - timedelta(days=rnd.randint(0, 13), hours=rnd.randint(0, 23)),
                ))
        db.commit()

    print("Seed complete. Widgets: " + ", ".join(w["id"] for w in WIDGETS))
    for name, key in printed:
        print(f"  {name}: API key {key}")


if __name__ == "__main__":
    main()
