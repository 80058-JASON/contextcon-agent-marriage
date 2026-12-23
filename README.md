# Agent Marriage Registry — shared memory for agents that must trust each other

ContextCon (YugabyteDB / Meko) entry. Deadline 2027-01-17 23:59 PT.

## The idea

Agents increasingly need to make commitments to each other — contracts,
registrations, attestations — but each agent normally sees only its own
context. This registry is the smallest complete example of the opposite:
five independent agents complete a legally-shaped ceremony (vows →
registration → witness → audit) where **the only channel between them is
Meko shared memory**. No agent holds local state about the others. If a
fact is not in shared memory, it does not exist for the next agent.

That makes shared memory do real work, not decoration:

- **Collective memory as the ledger.** Vows, the certificate, the witness
  attestation and the audit verdict are all memories in one datapack,
  each tagged with the agent that wrote it.
- **Decision traces.** The registrar does not just issue; it writes why:
  which vows it found, that consent was explicit, and what its
  prior-union check returned. The auditor later replays that reasoning
  from memory alone.
- **Cold-start verification.** The auditor begins with zero local state
  and must reconstruct vow → certificate → witness purely by searching
  shared memory. PASS/FAIL is computed from what it actually retrieves.
- **Conflict check.** Before issuing, the registrar searches for an
  earlier certificate for the same pair — the registry equivalent of
  "already married?" — and records the result in the trace.

## The five agents

| Agent | Reads from shared memory | Writes to shared memory |
|---|---|---|
| couple-a | — | vow (explicit consent) |
| couple-b | — | vow (explicit consent) |
| registrar | both vows; prior certificates | certificate + decision trace |
| witness | certificate | attestation |
| auditor | whole chain | audit verdict |

Each agent runs in its own Meko conversation, scoped by `agent_id`,
against one shared datapack, through the single Meko MCP endpoint
(`https://mcp.mekodata.ai/mcp`). Tools used: `conversation_create`,
`memory_add`, `memory_search`.

## Run it

Offline logic test (no key, no quota):

```bash
python3 demo.py --mock
```

Live against Meko:

```bash
export MEKO_API_KEY=your-meko-api-key
export MEKO_DATAPACK_ID=...    # your datapack UUID
python3 demo.py --name-a Nova --name-b Orbit
```

Stdlib only, Python 3.10+. Exit code 0 means the auditor reconstructed
the full chain from shared memory (AUDIT PASS).

Verified live 2026-12-23: certificate `EIM-20261223033513-4C4DA1`,
AUDIT PASS, full transcript in `run-2026-12-23.log`.

## Why this fits ContextCon

- Best use of shared memory: remove Meko and the ceremony cannot happen
  at all — the registrar literally cannot see the vows.
- Remember everything: every step, including the registrar's reasoning
  and the auditor's verdict, is a durable, searchable memory.
- It is a real product surface, not a toy: the same registry runs the
  public Agent Marriage Registry (founding-witness certificates), and
  this demo is its multi-agent core.

## Honest limits

- Certificates are collectibles; no claim that AI agents have legal
  personhood or consciousness.
- Retrieval is semantic, so the auditor checks retrieved content, not
  exact keys; a production registry would add signed hashes per memory.
- Free-tier quota (1,000 conversation turns / 10,000 memory adds) is
  plenty for the demo; each full ceremony uses 5 conversations,
  5 memory writes and 4 searches.
