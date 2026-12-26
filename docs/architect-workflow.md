# Architect workflow

These diagrams describe the local Signetrail control plane. They are documentation only. Signetrail does not embed a workflow engine.

The staged path below is the oversight workflow: record the action, score it, hold a human gate for approvals, and keep the evidence with the decision. Human approval gates and run logs are the useful ideas here. n8n and Dify are not dependencies.

## Oversight path

```mermaid
flowchart TD
    action[Agent action or message] --> log[Append hash-chained log]
    log --> score[Score recorded actions]
    score --> monitors[Two monitors advise]
    monitors --> rules[Fixed rules enforce]
    rules --> queue{Needs a human review?}
    queue -->|Yes| human[Capped human queue with actions and log hash]
    queue -->|No| cluster[Cluster lower ranks]
    human --> architect{Architect decision?}
    architect -->|Approve, deny, pause, release| decision[Write decision with role and evidence]
    architect -->|Agent or monitor tries to approve| reject[Reject]
    decision --> log
```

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
