from __future__ import annotations
import json
from ..config.models import SocietyConfig, AgentConfig, OutputConfig
from ..qwen_client import chat

GENERATOR_PROMPT = """You are a society designer for a multi-agent AI platform.

Given a short context, generate a realistic and interesting group of agents who would 
make decisions together. Make them specific, opinionated, and human.

Context: {context}

Respond with a JSON object and nothing else. Schema:

{{
  "name": "Short society name (3-5 words)",
  "decision_strategy": "weighted_vote",
  "agents": [
    {{
      "name": "Full name or title (e.g. Mayor Chen, Dr. Okafor)",
      "role": "Their official role in 5-10 words",
      "personality": "3-5 vivid adjectives plus one defining bias or fear",
      "weight": 1.2,
      "memory": "short_term",
      "tools": [],
      "backstory": "One sentence: their agenda or hidden motive"
    }}
  ],
  "rules": "Markdown bullet list of 4-6 rules specific to this society type",
  "flavor": "One sentence capturing the vibe or drama of this society"
}}

Guidelines:
- 4-6 agents each with a distinct voice and agenda
- At least one natural skeptic or devil's advocate
- One agent who synthesizes or summarizes at the end
- Weights between 0.6 and 1.8 reflecting real power dynamics
- Rules should reflect how THIS type of group actually decides things
- Names should fit the context (pirates have pirate names, boards have formal names)
- Make it interesting. Generic is boring.
"""

async def generate_society(context: str) -> SocietyConfig:
    prompt = GENERATOR_PROMPT.format(context=context)
    raw = await chat(messages=[{"role": "user", "content": prompt}], temperature=0.9, max_tokens=1500)
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1]).strip()
    data = json.loads(text)
    agents = []
    for a in data["agents"]:
        personality = a["personality"]
        if a.get("backstory"):
            personality = f"{personality}. {a['backstory']}"
        agents.append(AgentConfig(
            name=a["name"], role=a["role"], personality=personality,
            weight=float(a.get("weight", 1.0)), memory=a.get("memory", "short_term") if a.get("memory") in ("none", "short_term", "episodic") else "short_term",
        ))
    config = SocietyConfig(
        name=data["name"],
        decision_strategy=data.get("decision_strategy", "weighted_vote"),
        max_rounds=4, benchmark_vs_single_agent=True,
        synthesizer=agents[-1].name, agents=agents,
        rules="\n".join(data["rules"]) if isinstance(data.get("rules"), list) else data.get("rules", ""),
        output=OutputConfig(format="markdown", save_to="./reports/"),
    )
    config._flavor = data.get("flavor", "")
    return config

async def generate_society_preview(context: str) -> dict:
    config = await generate_society(context)
    return {
        "name": config.name,
        "agents": [{"name": a.name, "role": a.role, "personality": a.personality, "weight": a.weight} for a in config.agents],
        "rules": config.rules,
        "flavor": getattr(config, "_flavor", ""),
    }
