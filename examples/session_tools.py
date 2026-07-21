"""Govern Composio session-scoped tool discovery.

Connect an app first at https://app.composio.dev
Change TOOLKIT to any Composio app you want to use.
"""

from openbox_composio import OpenBoxComposio

# -- Configuration ---------------------------------------------
TOOLKIT = "github"
USER_ID = "demo-user"
# ---------------------------------------------------------------

sdk = OpenBoxComposio(agent_name="session-tools-demo")

print(f"Creating governed session with toolkit: {TOOLKIT}")
session = sdk.sessions.create(user_id=USER_ID, toolkits=[TOOLKIT], mcp=True)
tools = session.tools()

print(f"\nDiscovered {len(tools)} tools:")
for t in tools:
    name = t.get("function", {}).get("name", str(t)) if isinstance(t, dict) else str(t)
    print(f"  - {name}")

print("\n" + "=" * 60)
print("GOVERNANCE AUDIT LOG")
print("=" * 60)
for i, event in enumerate(sdk.audit_log(), 1):
    print(f"  #{i} {event['event_type']} | stage: {event['stage']} | risk: {event['risk']}")
print(f"\nTotal governance events: {len(sdk.audit_log())}")
