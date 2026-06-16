from __future__ import annotations
import asyncio
from collections.abc import AsyncIterator
from ..agents.base import BaseAgent, RoundContext
from ..agents.proposal import Proposal
from ..config.models import SocietyConfig
from ..agents.factory import AgentFactory
from ..qwen_client import chat, stream_chat
from .blackboard import Blackboard
from .events import RunEvent
from .voting.factory import build_voting_strategy

CONFLICT_CONFIDENCE_THRESHOLD = 0.75


class Coordinator:
    def __init__(self, config: SocietyConfig):
        self.config = config
        self.agents: list[BaseAgent] = AgentFactory.build_all(config)
        self.blackboard = Blackboard()
        self.voting = build_voting_strategy(config.decision_strategy)
        self._synthesizer_name = config.synthesizer or config.agents[-1].name
        self._conflict_matrix: dict[tuple[str, str], int] = {}
        self._agent_messages: list[dict] = []

    async def run(self, task: str) -> AsyncIterator[RunEvent]:
        all_proposals: list[Proposal] = []
        agent_names = [a.name for a in self.agents]

        yield RunEvent(
            event_type="run_start", content=task,
            metadata={"society": self.config.name, "agents": agent_names},
        )

        for round_num in range(1, self.config.max_rounds + 1):
            yield RunEvent(
                event_type="round_start", round=round_num,
                content=f"Round {round_num} of {self.config.max_rounds}",
            )

            round_proposals = await self._run_round(task, round_num, all_proposals)
            for p in round_proposals:
                yield RunEvent(
                    event_type="proposal", round=round_num, from_agent=p.agent,
                    content=p.claim, confidence=p.confidence,
                    metadata={
                        "reasoning": p.reasoning,
                        "dependencies": p.dependencies,
                        "addressed_to": getattr(p, "addressed_to", None),
                    },
                )
                if getattr(p, "addressed_to", None):
                    self._agent_messages.append({
                        "from": p.agent, "to": p.addressed_to,
                        "round": round_num, "content": p.claim,
                    })
                    yield RunEvent(
                        event_type="agent_message", round=round_num,
                        from_agent=p.agent, to_agent=p.addressed_to,
                        content=p.claim,
                        metadata={"type": "direct"},
                    )

            conflicts = self._detect_conflicts(round_proposals)
            if conflicts:
                self._update_conflict_matrix(conflicts, round_proposals)
                yield RunEvent(
                    event_type="conflict", round=round_num,
                    content=f"{len(conflicts)} conflict(s) detected",
                    metadata={
                        "agents": [p.agent for p in conflicts],
                        "heatmap": self._serialise_heatmap(),
                    },
                )
                debate_proposals = await self._run_debate(task, round_num, conflicts, all_proposals)
                for p in debate_proposals:
                    yield RunEvent(
                        event_type="debate", round=round_num, from_agent=p.agent,
                        content=p.claim, confidence=p.confidence,
                        metadata={"addressed_to": getattr(p, "addressed_to", None)},
                    )
                    if getattr(p, "addressed_to", None):
                        self._agent_messages.append({
                            "from": p.agent, "to": p.addressed_to,
                            "round": round_num, "content": p.claim,
                        })
                        yield RunEvent(
                            event_type="agent_message", round=round_num,
                            from_agent=p.agent, to_agent=p.addressed_to,
                            content=p.claim,
                            metadata={"type": "rebuttal"},
                        )
                round_proposals.extend(debate_proposals)

            winners = self.voting.decide(round_proposals)
            tally = {p.agent: p.confidence for p in round_proposals}
            yield RunEvent(
                event_type="vote", round=round_num,
                content=f"{len(winners)} proposal(s) approved",
                metadata={
                    "tally": tally,
                    "winners": [p.agent for p in winners],
                    "heatmap": self._serialise_heatmap(),
                },
            )

            for p in winners:
                key = f"round_{round_num}_{p.agent}"
                self.blackboard.write(key, p.claim, author=p.agent)
                yield RunEvent(
                    event_type="blackboard_update", round=round_num,
                    from_agent=p.agent, content=f"{key} = {p.claim[:80]}",
                )
                agent = self._get_agent(p.agent)
                if agent:
                    agent.memory.add(p)

            all_proposals.extend(round_proposals)

            if self._consensus_reached(winners):
                break

        async for event in self._synthesize_streaming(task, all_proposals):
            yield event

        yield RunEvent(
            event_type="run_complete",
            content="Society run complete.",
            metadata={
                "total_proposals": len(all_proposals),
                "heatmap": self._serialise_heatmap(),
                "agent_messages": self._agent_messages,
            },
        )

    async def _run_round(self, task, round_num, all_proposals):
        context = RoundContext(
            task=task, round_num=round_num,
            blackboard=self.blackboard.snapshot(),
            prior_proposals=all_proposals,
            agent_names=[a.name for a in self.agents],
        )
        results = await asyncio.gather(*[a.think(context) for a in self.agents], return_exceptions=True)
        proposals = []
        for agent, result in zip(self.agents, results):
            if isinstance(result, Exception):
                proposals.append(Proposal(agent=agent.name, claim="[Agent failed]",
                                          confidence=0.0, reasoning=str(result)))
            else:
                result.weight = agent.weight
                proposals.append(result)
        return proposals

    async def _run_debate(self, task, round_num, conflicts, all_proposals):
        debate_proposals = []
        other_agents = [a.name for a in self.agents]
        for proposal in conflicts:
            agent = self._get_agent(proposal.agent)
            if agent is None:
                continue
            opponents = [p for p in all_proposals
                         if p.agent != proposal.agent and p.confidence > proposal.confidence]
            address_target = opponents[0].agent if opponents else None
            context = RoundContext(
                task=task, round_num=round_num,
                blackboard=self.blackboard.snapshot(),
                prior_proposals=all_proposals,
                agent_names=other_agents,
                instructions=(
                    f"DEBATE round: strengthen or revise your position with better evidence. "
                    f"{'Address ' + address_target + ' directly by name and counter their argument.' if address_target else ''}"
                ),
            )
            try:
                rebuttal = await agent.think(context)
                rebuttal.weight = agent.weight
                if address_target:
                    rebuttal.addressed_to = address_target
                debate_proposals.append(rebuttal)
            except Exception:
                pass
        return debate_proposals

    async def _synthesize_streaming(self, task, all_proposals):
        agent = self._get_agent(self._synthesizer_name) or self.agents[-1]
        context = RoundContext(
            task=task, round_num=0,
            blackboard=self.blackboard.snapshot(),
            prior_proposals=all_proposals,
            instructions=(
                "Write the FINAL REPORT as structured markdown with: "
                "## Summary, ## Key Decisions, ## Conflict Summary, ## Risks, ## Next Steps. "
                "Reference which agents proposed each key idea by name."
            ),
        )
        messages = [
            {"role": "system", "content": agent.system_prompt},
            {"role": "user", "content": agent._build_user_message(context)},
        ]
        full_text = ""
        token_buffer = ""
        try:
            async for token in stream_chat(messages=messages, temperature=0.5, max_tokens=3000):
                full_text += token
                token_buffer += token
                if len(token_buffer) >= 20:
                    yield RunEvent(event_type="synthesis_token",
                                   from_agent=self._synthesizer_name, content=token_buffer)
                    token_buffer = ""
            if token_buffer:
                yield RunEvent(event_type="synthesis_token",
                               from_agent=self._synthesizer_name, content=token_buffer)
        except Exception:
            full_text = await chat(messages=messages, temperature=0.5, max_tokens=3000)

        yield RunEvent(
            event_type="synthesis",
            from_agent=self._synthesizer_name,
            content=full_text,
            metadata={"heatmap": self._serialise_heatmap()},
        )

    def _update_conflict_matrix(self, conflicts, all_proposals):
        # Track disagreement between low and high confidence agents
        if not conflicts or not all_proposals:
            return
        high_conf = [p for p in all_proposals if p not in conflicts]
        if not high_conf:
            high_conf = all_proposals
        for low_p in conflicts:
            for high_p in high_conf:
                if low_p.agent == high_p.agent:
                    continue
                key = tuple(sorted([low_p.agent, high_p.agent]))
                self._conflict_matrix[key] = self._conflict_matrix.get(key, 0) + 1

    def _serialise_heatmap(self):
        return [{"a": k[0], "b": k[1], "conflicts": v} for k, v in self._conflict_matrix.items()]

    def _detect_conflicts(self, proposals):
        # Flag lowest-confidence proposals each round for debate
        if not proposals:
            return []
        sorted_p = sorted(proposals, key=lambda p: p.confidence)
        threshold = sorted_p[len(sorted_p)//2].confidence  # bottom half
        return [p for p in proposals if p.confidence <= threshold]

    def _consensus_reached(self, winners):
        if not winners:
            return False
        return all(p.confidence >= 0.85 for p in winners)

    def _get_agent(self, name):
        for agent in self.agents:
            if agent.name == name:
                return agent
        return None
