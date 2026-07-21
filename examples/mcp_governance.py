"""Govern Composio MCP operations.

MCP (Model Context Protocol) servers expose tools to AI agents.
This example shows OpenBox governing MCP server creation.
"""

import json

from openbox_composio import OpenBoxComposio

sdk = OpenBoxComposio(agent_name="mcp-demo")

print("Creating governed MCP server: governed-mcp-demo")
mcp_server = sdk.mcp.create(name="governed-mcp-demo")

print("\n" + "=" * 60)
print("MCP SERVER")
print("=" * 60)
print(json.dumps(mcp_server, indent=2, default=str))

print("\n" + "=" * 60)
print("GOVERNANCE AUDIT LOG")
print("=" * 60)
for i, event in enumerate(sdk.audit_log(), 1):
    print(f"  #{i} {event['event_type']} | stage: {event['stage']} | risk: {event['risk']}")
print(f"\nTotal governance events: {len(sdk.audit_log())}")
