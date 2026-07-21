"""Govern direct Composio tool execution.

Connect an app first at https://app.composio.dev
Change TOOL_SLUG and ARGS to match the toolkit you connected.
"""

import json

from composio import Composio

from openbox_composio import OpenBoxComposio

# -- Configuration ---------------------------------------------
TOOL_SLUG = "GITHUB_GET_REPO"
ARGS = {"owner": "OpenBox-AI", "repo": "openbox-langgraph-sdk-python"}
USER_ID = "demo-user"
# ---------------------------------------------------------------

composio = Composio()
sdk = OpenBoxComposio(composio=composio, agent_name="direct-tool-demo")

print(f"Executing: {TOOL_SLUG}")
print(f"Args: {json.dumps(ARGS, indent=2)}\n")

result = sdk.tools.execute(TOOL_SLUG, ARGS, user_id=USER_ID)

print("=" * 60)
print("RESULT")
print("=" * 60)
print(json.dumps(result, indent=2, default=str))

print("\n" + "=" * 60)
print("GOVERNANCE AUDIT LOG")
print("=" * 60)
for i, event in enumerate(sdk.audit_log(), 1):
    print(f"  #{i} {event['event_type']} | stage: {event['stage']} | risk: {event['risk']}")
print(f"\nTotal governance events: {len(sdk.audit_log())}")
