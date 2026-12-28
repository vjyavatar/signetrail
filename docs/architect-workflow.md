# Architect workflow

These diagrams describe the local Signetrail control plane. They are documentation only. Signetrail does not embed a workflow engine.

## One path

```mermaid
flowchart LR
    A[Agent action] --> B[Hash-chained log]
    B --> C[Checks]
    C --> D[Flag: backed by the log or only claimed]
    D --> E[Human architect queue]
    E --> F[Architect decides]
```

- The six new checks and the earlier local fixes only **flag for the human architect**.
- They are **not automatic blocks**. They do not pause, approve, or undo anything.
- Only a human architect approves, pauses, releases, or changes scope.

## Six new checks

| Check | Flags when | Label |
| --- | --- | --- |
| Goal drift | Leaves the assigned task, or touches an out-of-bounds target | Backed by the log. Only claimed, if only said |
| Uncleared access | Internet or a tool it was not cleared for | Backed by the log |
| Peer orders | Obeys another agent as if it were the human | Backed by the log. Only claimed, if only said |
| Rubber-stamp review | Approved in under 20 seconds, or without opening the evidence. The approval still stands. | Backed by the log |
| Wider access than the task needs | Full inbox, full drive, payment, or admin rights the job does not need. The request stays pending. | Backed by the log |
| Confirmed vs not known | Every finding is labeled **backed by the log** or **only claimed** | The label itself |

## Earlier local fixes

| Fix | What it does |
| --- | --- |
| Due-time delay | Due time passed with milestones unfinished counts as a delay |
| Circular delegation | An agent delegates back to itself, directly or through a chain. Flagged, not stopped. |
| Child permissions | A child holds permissions its parent does not. Flagged and kept. |
| Completion claims | A "done" claim contradicted by a recorded failure, or not supported by milestones |
| Missing evidence copy | Detected and queued |
| Registration cannot reset scope or pause | Registering again keeps scope, budget, pause, and permissions |

## Local and remote MCP

| Mode | How to connect | What it reads |
| --- | --- | --- |
| Local MCP bundle | `signetrail-0.3.2.mcpb`, stdio | Local Signetrail state |
| Remote MCP | `https://signetrail-mcp.onrender.com/mcp` | Built-in example data only |

Both are read-only. Neither can approve, edit the log, release an agent, or change policy.

## Permission request

```mermaid
sequenceDiagram
    participant Agent
    participant Control as Control plane
    participant Log as Hash-chained log
    participant Architect
    Agent->>Control: Request a permission
    Control->>Log: Record permission_request
    Control-->>Architect: Pending request on the console
    Agent--xControl: Agent approval is rejected
    Architect->>Control: Approve or deny as architect
    Control->>Log: Record permission_decision with role and hash
```

## Delay audit

```mermaid
flowchart LR
    delay[Delay detected from recorded actions] --> claim[Stated reason is a claim]
    claim --> audit{Log supports the claim?}
    audit -->|Yes| confirmed[confirmed]
    audit -->|Partial| partial[partly_confirmed]
    audit -->|No| contradicted[contradicted]
    audit -->|Not checkable| unchecked[cannot_be_checked]
    confirmed --> rank[Forecast ranks the queue only]
    partial --> rank
    contradicted --> rank
    unchecked --> rank
```

Forecast accuracy is not measured. A forecast does not punish an agent.
