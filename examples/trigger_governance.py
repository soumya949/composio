"""Govern trigger creation and received trigger payloads.

Connect an app first at https://app.composio.dev
Change SLUG to match a trigger from your connected toolkit.
"""

import json

from openbox_composio import OpenBoxComposio

# -- Configuration ---------------------------------------------
SLUG = "github.star_added"
USER_ID = "demo-user"
# ---------------------------------------------------------------

sdk = OpenBoxComposio(agent_name="trigger-demo")

print(f"Creating trigger: {SLUG}")
trigger = sdk.triggers.create(slug=SLUG, user_id=USER_ID)
print(f"Trigger created: {trigger}\n")

print("Governing incoming trigger event...")
payload = sdk.triggers.govern_event({"event": "star_added"}, user_id=USER_ID)

print("\n" + "=" * 60)
print("TRIGGER PAYLOAD (governed)")
print("=" * 60)
print(json.dumps(payload, indent=2, default=str))

print("\n" + "=" * 60)
print("GOVERNANCE AUDIT LOG")
print("=" * 60)
for i, event in enumerate(sdk.audit_log(), 1):
    print(f"  #{i} {event['event_type']} | stage: {event['stage']} | risk: {event['risk']}")
print(f"\nTotal governance events: {len(sdk.audit_log())}")
