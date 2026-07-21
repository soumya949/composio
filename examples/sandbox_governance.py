"""Govern Composio remote bash/workbench execution.

This shows how OpenBox governs sandbox/shell commands.
"""

import json

from openbox_composio import OpenBoxComposio

sdk = OpenBoxComposio(agent_name="sandbox-demo")

print("Executing: COMPOSIO_REMOTE_BASH_TOOL")
print("Command: pwd\n")

result = sdk.tools.execute(
    "COMPOSIO_REMOTE_BASH_TOOL",
    {"cmd": "pwd"},
    user_id="demo-user",
)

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
