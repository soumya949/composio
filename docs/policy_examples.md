# Policy Examples

These are starter examples for OpenBox policies that match SDK event fields.

## Require Approval For Critical Actions

```json
{
  "match": {
    "risk": "critical"
  },
  "decision": "require_approval"
}
```

## Block Remote Shell In Production

```json
{
  "match": {
    "stage": "sandbox.before_execute",
    "workspace_id": "production"
  },
  "decision": "block"
}
```

## Allow Read-Only Tool Discovery

```json
{
  "match": {
    "stage": "tools.discovering",
    "intent": "read"
  },
  "decision": "allow"
}
```
