# SocietyOS

**A multi-agent deliberation platform where AI citizens negotiate, debate, and vote to solve hard problems.**

Drop in a task. Watch a society of agents — each with a distinct role, personality, and voting weight — argue, revise, and synthesize a final report. Every decision is persisted, auditable, and replayable via a visual time machine.

Built for the **Alibaba Cloud × Qwen Hackathon — Track 3: Agent Society**.

---

## Demo

```bash
societyos serve
# open http://localhost:8000
# pick a society from the Gallery or type your own context
# click ▶ RUN
```

---

## Quickstart

```bash
# 1. Clone
git clone https://github.com/vinodhalaharvi/societyos.git
cd societyos

# 2. Virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install
pip install -e ".[dev]"

# 4. Configure
cp .env.example .env
# Edit .env — add your QWEN_API_KEY

# 5. Run
societyos serve
# open http://localhost:8000
```

---

## What it does

| Feature | Description |
|---|---|
| **Historic Society Gallery** | 8 pre-built societies — Roman Senate 44 BC, Athenian Jury, Pirate Council of Nassau, Medici Bank, Partisan American Jury, NASA Columbia CAIB, Silicon Valley VC Board, Mars Colony 2087 |
| **Configurable societies** | Define any agent society in YAML — roles, personalities, voting weights, memory |
| **Rule engine** | Write rules in markdown — injected as the first block of every agent's system prompt |
| **Orchestration loop** | Decompose → assign → parallel execution → conflict detection → debate → vote → synthesize |
| **Pluggable voting** | `weighted_vote`, `majority`, `consensus`, `dictator` — set per society in config |
| **Full audit log** | Every LLM decision, proposal, vote, and synthesis captured with round, confidence, and timestamp — queryable from the UI |
| **Time machine** | Drag the timeline scrubber to replay any past run round by round |
| **Agent reputation** | Win/loss record tracked per agent per society across all runs |
| **D3 visualization** | Live force graph — unique shapes per agent, per-agent colors, nodes pulse when thinking, edges flash during debate |
| **LLM bar chart** | After each run, the LLM generates a dark-themed visualization of agent participation injected inline |
| **Settings panel** | Configure API key, model, and base URL from the UI — applied at runtime without restart |
| **Google OAuth scaffold** | Full `/auth/callback` flow ready — wire `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` to activate |
| **Benchmark** | Every run compares society output vs a single-agent baseline |

---

## Society Gallery

The gallery ships with 8 historically-grounded and speculative societies, each with pre-filled context, task, rules, and flavor text:

| Society | Era | Drama |
|---|---|---|
| Roman Senate, 44 BC | Ancient | Caesar's dictatorship — days before the Ides of March |
| Athenian Jury, 399 BC | Ancient | 501 citizens decide the fate of Socrates |
| Pirate Council of Nassau, 1715 | Medieval | Hornigold, Blackbeard, and Vane write the pirate code |
| Medici Bank Council, 1462 | Medieval | Whether to fund Gutenberg's printing press |
| Partisan American Jury, 2024 | Modern | MAGA loyalists vs. progressive activists — unanimous verdict required |
| NASA Columbia CAIB, 2003 | Modern | Who knew what, and when |
| Silicon Valley VC Board, 2025 | Modern | Pivot to consumer AI or wind down in 90 days |
| UN AGI Safety Council, 2031 | Speculative | First binding AGI containment treaty — as a rogue model watches |
| Mars Colony Council, 2087 | Speculative | Independence from Earth, 56 million km away |

---

## Society config

Define a society in YAML:

```yaml
society:
  name: "Startup Board"
  decision_strategy: weighted_vote   # weighted_vote | majority | consensus | dictator
  max_rounds: 5
  benchmark_vs_single_agent: true

agents:
  - name: CEO
    role: Strategic decision maker
    personality: visionary, bold, risk-tolerant
    weight: 1.5
    tools: [web_search]
    memory: short_term

  - name: CFO
    role: Financial risk evaluator
    personality: conservative, data-driven
    weight: 1.2
    memory: short_term

  - name: Devil's Advocate
    role: Challenge every proposal
    personality: skeptical, contrarian
    weight: 0.8
    memory: none

rules: |
  ## Board Rules
  - Every claim must be backed by reasoning or data.
  - CFO has financial veto on any unquantified cost proposal.
  - Final report must include a Risk section and Next Steps.

output:
  format: markdown
  save_to: ./reports/
```

---

## Architecture

```
Browser (index.html)
  │  POST /api/generate/run  → SSE stream (live events)
  │  POST /api/chart         → LLM visualization
  │  POST /api/settings      → runtime config update
  │  GET  /api/runs/{id}/replay?up_to_round=N  ← time machine
  │  GET  /api/audit         → paginated LLM decision log
  ▼
FastAPI (uvicorn, hot reload)
  │  Router → Runner → Coordinator → Agents (asyncio.gather)
  │                                      │
  │                                      └── chat() → Qwen Cloud API
  │                                               (qwen-plus / turbo / max)
  │
  └── SQLite (WAL mode)
        runs · events · votes · reports · agent_reputation
        users · llm_decisions · runtime_settings
```

See `architecture.png` for the full diagram.

---

## Project structure

```
societyos/
├── societyos/
│   ├── cli.py              # societyos hello | validate | serve
│   ├── settings.py         # env var config
│   ├── qwen_client.py      # async Qwen API wrapper
│   ├── config/
│   │   ├── models.py       # Pydantic: SocietyConfig, AgentConfig
│   │   └── loader.py       # YAML → validated SocietyConfig
│   ├── agents/
│   │   ├── base.py         # BaseAgent, RoundContext
│   │   ├── factory.py      # AgentFactory.build_all(config)
│   │   ├── proposal.py     # Proposal dataclass + JSON parser
│   │   ├── prompt.py       # System prompt compiler
│   │   └── memory/         # none | short_term | episodic
│   ├── society/
│   │   ├── coordinator.py  # Main orchestration loop
│   │   ├── blackboard.py   # Shared state between agents
│   │   ├── runner.py       # Coordinator + SQLite persistence
│   │   ├── generator.py    # Dynamic society generation from context
│   │   ├── events.py       # RunEvent → SSE
│   │   └── voting/         # weighted | majority | consensus
│   ├── db/
│   │   ├── migrations.py   # Schema creation + safe additive migrations
│   │   ├── connection.py   # aiosqlite context manager (WAL mode)
│   │   └── queries/        # runs | events | votes | reports | reputation
│   └── server/
│       ├── app.py          # FastAPI app + OAuth + settings + chart endpoints
│       └── routes/
│           ├── runs.py     # REST + SSE + replay endpoints
│           └── generate.py # Dynamic society generation endpoints
├── frontend/
│   └── index.html          # D3 graph · gallery · audit · feed · rules · bench
├── configs/examples/
│   └── startup_board.yaml
└── tests/                  # 66 passing tests
```

---

## CLI

```bash
societyos hello                                         # check install
societyos validate configs/examples/startup_board.yaml # validate config
societyos serve                                         # start server at :8000
societyos serve --port 9000 --no-reload                 # custom port
```

---

## API

```
POST /api/generate/run            generate society + run (SSE stream)
POST /api/generate/preview        generate society preview only
POST /api/chart                   ask LLM to generate a run visualization
POST /api/settings                update API key / model at runtime

GET  /api/runs                    list recent runs
GET  /api/runs/{id}               get run metadata
GET  /api/runs/{id}/replay        replay events (time machine)
  ?up_to_round=N                  filter to round N
GET  /api/runs/{id}/report        final report markdown
GET  /api/runs/{id}/reputation    agent win/loss record
GET  /api/audit                   full LLM decision log (filterable, paginated)
GET  /auth/callback               Google OAuth2 callback
GET  /health                      liveness check
```

---

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `QWEN_API_KEY` | — | Alibaba Cloud API key (required) |
| `QWEN_BASE_URL` | dashscope-intl endpoint | Qwen compatible API base URL |
| `QWEN_MODEL` | `qwen-plus` | Model name |
| `SOCIETYOS_DB_PATH` | `./societyos.db` | SQLite database file |
| `SOCIETYOS_REPORTS_DIR` | `./reports/` | Where reports are saved |
| `GOOGLE_CLIENT_ID` | — | Google OAuth client ID (optional) |
| `GOOGLE_CLIENT_SECRET` | — | Google OAuth client secret (optional) |

---

## Database schema

```sql
runs              -- every society run with status + timestamps
events            -- every SSE event: proposals, debates, votes, synthesis
votes             -- per-agent vote record with weights
reports           -- final synthesized markdown reports
agent_reputation  -- win/loss/confidence per agent per society
users             -- OAuth user accounts
llm_decisions     -- full audit log of every LLM call
runtime_settings  -- live API key / model overrides (UI → DB)
```

---

## Tests

```bash
pytest tests/ -v   # 66 passing
```

---

## Built with

- **Qwen Cloud (Alibaba)** — LLM for all agent reasoning
- **FastAPI** — async backend + SSE streaming
- **D3.js** — force-directed agent graph with unique shapes and per-agent glow
- **SQLite** — WAL-mode persistence across 8 tables
- **Pydantic** — config and request validation
- **Python asyncio** — parallel agent execution

---

## License

MIT