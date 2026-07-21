"""LangGraph-first example using governed Composio tools.

Before running, connect an app in Composio:
  1. Go to https://app.composio.dev
  2. Log in with your Composio API key account
  3. Navigate to "Connected Accounts" or "Apps"
  4. Find the app you want (e.g. GitHub, Gmail, Slack, Notion)
  5. Click "Connect" and complete the OAuth flow

You can use ANY of Composio's 500+ apps — just change the toolkit name below.
Popular toolkits: github, gmail, slack, notion, googlesheets, outlook, jira, linear
"""

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from composio_langgraph import LanggraphProvider

from openbox_composio import OpenBoxComposio

# -- Configuration ---------------------------------------------
TOOLKIT = "github"          # Change to any Composio toolkit
USER_ID = "pg-test-13bb9f74-f262-4ca7-a9ae-ba20d707fead"
MODEL = "gpt-4.1-mini"
PROMPT = "List my GitHub repositories. Return the repository names and URLs in a readable list."
# ---------------------------------------------------------------

composio_provider = LanggraphProvider()
sdk = OpenBoxComposio(
    provider=composio_provider,
    agent_name="langgraph-composio-demo",
)

print(f"Creating governed session with toolkit: {TOOLKIT}")
session = sdk.sessions.create(user_id=USER_ID, toolkits=[TOOLKIT])
tools = session.tools()
print(f"Discovered {len(tools)} tools\n")

agent = create_agent(model=ChatOpenAI(model=MODEL), tools=tools)
response = agent.invoke({"messages": [{"role": "user", "content": PROMPT}]})

# -- Print readable output -------------------------------------
print("=" * 60)
print("AGENT RESPONSE")
print("=" * 60)
for msg in response["messages"]:
    content = msg.content.strip() if isinstance(msg.content, str) else ""
    tool_calls = getattr(msg, "tool_calls", []) or []
    if content:
        print(f"\n{content}")
    for tool_call in tool_calls:
        print(f"\n[Agent used: {tool_call['name']}]" )

# -- Print compact governance summary --------------------------
print("\n" + "=" * 60)
print("OPENBOX GOVERNANCE SUMMARY")
print("=" * 60)
for event in sdk.audit_log():
    print(f"{event['event_type']} | {event['stage']} | risk={event['risk']}")
print(f"\nGovernance events recorded: {len(sdk.audit_log())}")
