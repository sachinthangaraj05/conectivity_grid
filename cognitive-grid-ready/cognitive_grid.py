"""
COGNITIVE GRID - Collective Intelligence Network
Single-file hackathon prototype.

Run:
    pip install fastapi uvicorn
    python cognitive_grid.py

Open:
    http://127.0.0.1:8000
"""

import itertools
import re
import time
import uuid
from collections import defaultdict
from typing import List

import networkx as nx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Cognitive Grid", description="Collective Intelligence Network")

agents = {}
claims = []
graph = nx.MultiDiGraph()
entity_claims = defaultdict(list)

NEGATION_WORDS = {
    "not", "no", "never", "does not", "doesnt", "doesn't", "cannot",
    "can't", "is not", "isnt", "isn't", "false"
}


class AgentInput(BaseModel):
    name: str
    type: str = "ai_agent"
    trust: float = Field(default=0.8, ge=0, le=1)
    description: str = ""


class ClaimInput(BaseModel):
    agent_id: str
    subject: str
    predicate: str
    object: str
    confidence: float = Field(default=0.8, ge=0, le=1)
    evidence: str = ""
    entities: List[str] = []


class QueryInput(BaseModel):
    question: str


def register_agent(data: dict):
    agent_id = str(uuid.uuid4())[:8]
    agent = {
        "id": agent_id,
        "name": data["name"],
        "type": data.get("type", "ai_agent"),
        "trust": float(data.get("trust", 0.8)),
        "description": data.get("description", ""),
        "created_at": time.time(),
    }
    agents[agent_id] = agent
    graph.add_node(
        f"agent:{agent_id}",
        kind="agent",
        label=agent["name"],
        trust=agent["trust"],
    )
    return agent


def add_claim(data: dict):
    agent = agents.get(data["agent_id"])
    if not agent:
        raise ValueError("Unknown agent_id. Register the agent first.")

    claim_id = str(uuid.uuid4())[:8]
    subject = data["subject"].strip()
    predicate = data["predicate"].strip().lower()
    obj = data["object"].strip()
    entities = [e.strip() for e in data.get("entities", []) if e.strip()]
    entities = list(dict.fromkeys(entities + [subject, obj]))

    claim = {
        "id": claim_id,
        "agent_id": agent["id"],
        "agent_name": agent["name"],
        "agent_trust": agent["trust"],
        "subject": subject,
        "predicate": predicate,
        "object": obj,
        "confidence": float(data.get("confidence", 0.8)),
        "evidence": data.get("evidence", ""),
        "entities": entities,
        "created_at": time.time(),
    }
    claims.append(claim)

    subject_node = f"entity:{subject}"
    object_node = f"entity:{obj}"
    graph.add_node(subject_node, kind="entity", label=subject)
    graph.add_node(object_node, kind="entity", label=obj)

    graph.add_edge(
        subject_node,
        object_node,
        kind="claim",
        predicate=predicate,
        claim_id=claim_id,
        confidence=claim["confidence"],
        agent=agent["name"],
    )

    for entity in entities:
        node = f"entity:{entity}"
        graph.add_node(node, kind="entity", label=entity)
        entity_claims[entity.lower()].append(claim_id)

    return claim


def graph_payload():
    nodes = [
        {
            "id": node,
            "label": attrs.get("label", node),
            "kind": attrs.get("kind", "entity"),
        }
        for node, attrs in graph.nodes(data=True)
    ]
    edges = [
        {
            "source": u,
            "target": v,
            "predicate": attrs.get("predicate", "related"),
            "claim_id": attrs.get("claim_id"),
            "confidence": attrs.get("confidence"),
            "agent": attrs.get("agent"),
        }
        for u, v, attrs in graph.edges(data=True)
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "summary": {
            "agents": len(agents),
            "claims": len(claims),
            "nodes": graph.number_of_nodes(),
            "edges": graph.number_of_edges(),
        },
    }


def relevant_claims(question: str):
    words = set(re.findall(r"[a-z0-9]+", question.lower()))
    scored = []

    for claim in claims:
        text = " ".join([
            claim["subject"],
            claim["predicate"],
            claim["object"],
            claim["evidence"],
            " ".join(claim["entities"]),
        ]).lower()

        tokens = set(re.findall(r"[a-z0-9]+", text))
        overlap = len(words & tokens)

        if overlap:
            score = overlap / max(len(words), 1)
            scored.append((score, claim))

    scored.sort(key=lambda item: (-item[0], -item[1]["confidence"]))
    return [claim for _, claim in scored[:12]]


def detect_contradictions(claims_list):
    conflicts = []
    grouped = defaultdict(list)

    for claim in claims_list:
        key = (claim["subject"].lower(), claim["predicate"].lower())
        grouped[key].append(claim)

    for (subject, predicate), group in grouped.items():
        if len(group) < 2:
            continue

        for a, b in itertools.combinations(group, 2):
            if a["id"] == b["id"]:
                continue

            negative_a = any(
                word in a["predicate"] or word in a["object"].lower()
                for word in NEGATION_WORDS
            )
            negative_b = any(
                word in b["predicate"] or word in b["object"].lower()
                for word in NEGATION_WORDS
            )

            opposite_object = a["object"].lower() != b["object"].lower()

            if (negative_a != negative_b) or (
                opposite_object and predicate in {"treats", "causes", "supports", "approves"}
            ):
                conflicts.append({
                    "claim_a": a,
                    "claim_b": b,
                    "reason": "Conflicting statements about the same subject and predicate.",
                })

    return conflicts


def hidden_relationships(claims_list):
    relationships = []
    entities = list({e for claim in claims_list for e in claim["entities"]})

    for a, b in itertools.combinations(entities, 2):
        try:
            paths = list(nx.all_simple_paths(
                graph.to_undirected(),
                f"entity:{a}",
                f"entity:{b}",
                cutoff=3,
            ))
        except Exception:
            paths = []

        if paths:
            relationships.append({
                "entity_a": a,
                "entity_b": b,
                "paths_found": len(paths),
                "example_path": " -> ".join(
                    graph.nodes[node].get("label", node) for node in paths[0]
                ),
            })

    return relationships[:10]


def answer_question(question: str):
    relevant = relevant_claims(question)

    if not relevant:
        return {
            "question": question,
            "conclusion": "No directly relevant evidence is currently connected to the grid.",
            "confidence": 0.0,
            "supporting_evidence": [],
            "contradictions": [],
            "hidden_relationships": [],
            "reasoning": "Add claims or connect an agent/knowledge base containing relevant information.",
        }

    conflicts = detect_contradictions(relevant)
    relationships = hidden_relationships(relevant)
    support = [claim for claim in relevant if claim["confidence"] >= 0.5]

    weighted = sum(c["confidence"] * c["agent_trust"] for c in support)
    total_weight = sum(c["agent_trust"] for c in support) or 1
    confidence = round(weighted / total_weight, 2)

    if conflicts:
        conclusion = (
            f"The grid found {len(conflicts)} contradiction(s). "
            "The evidence does not currently support one unambiguous conclusion; "
            "review the conflicting sources before acting on this answer."
        )
        confidence = round(confidence * 0.55, 2)
    else:
        top = support[0] if support else relevant[0]
        conclusion = (
            f"Based on {len(support)} supporting claim(s), the grid indicates: "
            f"{top['subject']} {top['predicate']} {top['object']}."
        )

    return {
        "question": question,
        "conclusion": conclusion,
        "confidence": confidence,
        "supporting_evidence": support,
        "contradictions": conflicts,
        "hidden_relationships": relationships,
        "reasoning": (
            "Claims were matched to the question, weighted by source trust and claim confidence, "
            "then checked for contradictions and graph paths."
        ),
    }


def seed_demo():
    if agents:
        return

    medical = register_agent({
        "name": "Medical Knowledge Base",
        "type": "knowledge_base",
        "trust": 0.92,
        "description": "Clinical research and drug interaction source",
    })
    research = register_agent({
        "name": "Research Agent",
        "type": "ai_agent",
        "trust": 0.78,
        "description": "Reads papers and extracts structured findings",
    })
    news = register_agent({
        "name": "News Intelligence Agent",
        "type": "ai_agent",
        "trust": 0.65,
        "description": "Monitors public reports and regulatory updates",
    })

    add_claim({
        "agent_id": medical["id"],
        "subject": "Drug X",
        "predicate": "treats",
        "object": "Condition Y",
        "confidence": 0.88,
        "evidence": "Phase 2 clinical study reported symptom improvement.",
        "entities": ["Drug X", "Condition Y", "Clinical Study"],
    })
    add_claim({
        "agent_id": research["id"],
        "subject": "Drug X",
        "predicate": "interacts with",
        "object": "Drug Z",
        "confidence": 0.81,
        "evidence": "Pharmacological review identified a potential interaction.",
        "entities": ["Drug X", "Drug Z", "Pharmacology"],
    })
    add_claim({
        "agent_id": news["id"],
        "subject": "Drug X",
        "predicate": "does not treat",
        "object": "Condition Y",
        "confidence": 0.42,
        "evidence": "Early media report questioned initial trial results.",
        "entities": ["Drug X", "Condition Y", "Media Report"],
    })


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return HTML_CONTENT


@app.post("/api/agents")
def api_register_agent(payload: AgentInput):
    return {"agent": register_agent(payload.model_dump())}


@app.get("/api/agents")
def api_list_agents():
    return {"agents": list(agents.values())}


@app.post("/api/claims")
def api_add_claim(payload: ClaimInput):
    claim = add_claim(payload.model_dump())
    return {"claim": claim, "graph": graph_payload()}


@app.get("/api/claims")
def api_list_claims():
    return {"claims": list(reversed(claims))}


@app.get("/api/graph")
def api_graph():
    return graph_payload()


@app.post("/api/query")
def api_query(payload: QueryInput):
    return answer_question(payload.question)


@app.post("/api/demo/seed")
def api_seed_demo():
    seed_demo()
    return {"message": "Demo data loaded", "graph": graph_payload()}


HTML_CONTENT = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Cognitive Grid</title>
<style>
* { box-sizing: border-box; }
body { margin:0; font-family:Inter,Arial,sans-serif; background:#070b16; color:#e8edf7; }
header { padding:28px 32px; background:linear-gradient(120deg,#0b1226,#101c3a); border-bottom:1px solid #1d2b4d; }
h1 { margin:0; font-size:28px; }
p { margin:8px 0 0; color:#9fb0d0; }
main { display:grid; grid-template-columns:1fr 1fr; gap:20px; padding:24px 32px; }
.card { background:#0d1526; border:1px solid #1d2b4d; border-radius:14px; padding:18px; }
h2 { margin:18px 0 10px; font-size:16px; color:#8fb4ff; }
input, textarea, select, button { width:100%; padding:10px; margin:6px 0; border-radius:8px; border:1px solid #26375d; background:#0a1120; color:#e8edf7; font-size:14px; }
button { background:#3b82f6; border:none; font-weight:600; cursor:pointer; }
button:hover { background:#2563eb; }
.row { display:flex; gap:10px; }
.row > * { flex:1; }
pre { white-space:pre-wrap; background:#080e1a; border:1px solid #1d2b4d; padding:12px; border-radius:10px; max-height:520px; overflow:auto; font-size:12px; }
.badges { display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap; }
.badge { background:#132243; border:1px solid #254070; padding:6px 10px; border-radius:999px; font-size:12px; }
@media(max-width:900px){ main { grid-template-columns:1fr; } }
</style>
</head>
<body>
<header>
<h1>COGNITIVE GRID</h1>
<p>Collective Intelligence Network — connect agents, discover relationships, detect contradictions, and generate evidence-backed conclusions.</p>
</header>

<main>
<section class="card">
<h2>Register Agent</h2>
<input id="agentName" placeholder="Agent name" />
<div class="row">
<select id="agentType">
<option value="ai_agent">AI Agent</option>
<option value="knowledge_base">Knowledge Base</option>
<option value="human_expert">Human Expert</option>
</select>
<input id="agentTrust" type="number" min="0" max="1" step="0.01" value="0.8" />
</div>
<input id="agentDescription" placeholder="Description" />
<button onclick="registerAgent()">Register Agent</button>

<h2>Add Claim</h2>
<input id="agentId" placeholder="Agent ID" />
<input id="subject" placeholder="Subject, e.g. Drug X" />
<input id="predicate" placeholder="Predicate, e.g. treats" />
<input id="object" placeholder="Object, e.g. Condition Y" />
<input id="confidence" type="number" min="0" max="1" step="0.01" value="0.8" />
<textarea id="evidence" rows="2" placeholder="Evidence / citation"></textarea>
<input id="entities" placeholder="Entities, comma separated" />
<button onclick="addClaim()">Add Claim to Grid</button>

<h2>Ask the Grid</h2>
<input id="question" placeholder="Does Drug X treat Condition Y?" />
<button onclick="askGrid()">Generate Evidence-Backed Conclusion</button>
<button onclick="seedDemo()">Load Demo Data</button>
</section>

<section class="card">
<h2>Grid State</h2>
<div class="badges" id="stats"></div>
<pre id="output">Register agents, add claims, and query the network.</pre>
</section>
</main>

<script>
async function post(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)
  });
  return response.json();
}

async function refresh() {
  const graph = await fetch("/api/graph").then(r => r.json());
  document.getElementById("stats").innerHTML = `
    <span class="badge">Agents: ${graph.summary.agents}</span>
    <span class="badge">Claims: ${graph.summary.claims}</span>
    <span class="badge">Nodes: ${graph.summary.nodes}</span>
    <span class="badge">Edges: ${graph.summary.edges}</span>`;
  document.getElementById("output").textContent = JSON.stringify(graph, null, 2);
}

async function registerAgent() {
  const result = await post("/api/agents", {
    name: agentName.value,
    type: agentType.value,
    trust: parseFloat(agentTrust.value),
    description: agentDescription.value
  });
  agentId.value = result.agent.id;
  await refresh();
}

async function addClaim() {
  await post("/api/claims", {
    agent_id: agentId.value,
    subject: subject.value,
    predicate: predicate.value,
    object: object.value,
    confidence: parseFloat(confidence.value),
    evidence: evidence.value,
    entities: entities.value.split(",").map(x => x.trim()).filter(Boolean)
  });
  await refresh();
}

async function askGrid() {
  const result = await post("/api/query", { question: question.value });
  document.getElementById("output").textContent = JSON.stringify(result, null, 2);
}

async function seedDemo() {
  await post("/api/demo/seed", {});
  await refresh();
}

refresh();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
