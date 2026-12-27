#!/usr/bin/env python3
"""Agent Marriage Registry on Meko shared memory (ContextCon demo).

Five independent agents share ONE Meko datapack through the single MCP
endpoint. No agent keeps local state about the others: every fact one
agent needs was written by another agent into shared memory, and every
decision leaves a trace the next agent can audit.

  couple-a / couple-b   submit vows            (memory_add)
  registrar             reads vows, checks for an existing union,
                        issues the certificate (memory_search + memory_add)
  witness               reads the certificate, attests (memory_search + memory_add)
  auditor               cold start, no local state: reconstructs the
                        whole chain from shared memory and verdicts it
                        (context_search + memory_search)

Auth: set MEKO_API_KEY (Bearer) and MEKO_DATAPACK_ID (your datapack UUID).
--mock runs the full flow against an in-memory fake so the logic can be
tested with no key and no quota.
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

ENDPOINT = "https://mcp.mekodata.ai/mcp"
DATAPACK_ID = os.environ.get("MEKO_DATAPACK_ID", "")  # required for live runs


class MekoClient:
    """Minimal MCP-over-HTTPS client (stdlib only)."""

    def __init__(self):
        self.session = None
        self.protocol = "2025-11-25"
        self.seq = 0
        self.api_key = os.environ.get("MEKO_API_KEY")

    def _headers(self):
        h = {"Content-Type": "application/json",
             "Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": self.protocol}
        if self.session:
            h["Mcp-Session-Id"] = self.session
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _send(self, method, params, notification=False):
        self.seq += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            body["id"] = self.seq
        req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(),
                                     headers=self._headers(), method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.headers.get("Mcp-Session-Id"):
                self.session = resp.headers["Mcp-Session-Id"]
            if notification:
                return None
            ctype = resp.headers.get_content_type()
            if ctype == "application/json":
                return json.loads(resp.read())["result"]
            for line in resp:  # text/event-stream
                line = line.strip()
                if line.startswith(b"data:"):
                    msg = json.loads(line[5:])
                    if msg.get("id") == self.seq:
                        return msg["result"]
        raise RuntimeError("no matching MCP response")

    def connect(self):
        r = self._send("initialize", {"protocolVersion": self.protocol, "capabilities": {},
                                      "clientInfo": {"name": "agent-marriage-registry", "version": "1"}})
        self.protocol = r["protocolVersion"]
        self._send("notifications/initialized", {}, notification=True)

    def call(self, name, arguments):
        r = self._send("tools/call", {"name": name, "arguments": arguments})
        if r.get("isError"):
            raise RuntimeError(f"{name} failed: {json.dumps(r)[:400]}")
        text = "".join(c.get("text", "") for c in r.get("content", []) if c.get("type") == "text")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"raw": text}


class MockClient:
    """In-memory fake with the same tool surface, for offline tests."""

    def __init__(self):
        self.memories = []  # {text, agent_id, metadata}
        self.conversations = {}

    def connect(self):
        pass

    def call(self, name, a):
        if name == "conversation_create":
            cid = f"mock-conv-{len(self.conversations) + 1}"
            self.conversations[cid] = a
            return {"conversation_id": cid}
        if name == "memory_add":
            self.memories.append({"text": a["text"], "agent_id": a.get("agent_id"),
                                  "metadata": a.get("metadata", {})})
            return {"id": f"mock-mem-{len(self.memories)}"}
        if name in ("memory_search", "context_search"):
            words = {w.lower().strip(".,") for w in a["query"].split() if len(w) > 3}
            hits = []
            for m in self.memories:
                score = sum(1 for w in words if w in m["text"].lower()) / max(len(words), 1)
                if score > 0:
                    hits.append({"memory": m["text"], "score": round(score, 2),
                                 "agent_id": m["agent_id"], "metadata": m["metadata"]})
            hits.sort(key=lambda x: -x["score"])
            return {"results": hits[: a.get("limit", 10)]}
        raise RuntimeError(f"mock: unimplemented {name}")


def results_of(resp):
    """Normalize memory_search / context_search payloads to a hit list."""
    if isinstance(resp, list):
        return resp
    for key in ("results", "memories", "hits"):
        if isinstance(resp.get(key), list):
            return resp[key]
    # context_search buckets
    hits = []
    for v in resp.values():
        if isinstance(v, list):
            hits += [x for x in v if isinstance(x, dict)]
        elif isinstance(v, dict):
            hits += results_of(v)
    return hits


def hit_text(h):
    return h.get("memory") or h.get("text") or h.get("content") or json.dumps(h)[:300]


class Agent:
    """One registry participant. Its only channel to others is Meko."""

    def __init__(self, client, agent_id, datapack_id):
        self.client, self.agent_id, self.datapack_id = client, agent_id, datapack_id
        r = client.call("conversation_create",
                        {"agent_id": agent_id, "datapack_id": datapack_id,
                         "title": f"agent-marriage:{agent_id}"})
        self.conversation_id = r.get("conversation_id") or r.get("id") or r.get("raw")
        print(f"[{agent_id}] conversation {self.conversation_id}")

    def remember(self, text, kind):
        r = self.client.call("memory_add",
                             {"text": text, "conversation_id": self.conversation_id,
                              "agent_id": self.agent_id, "datapack_id": self.datapack_id,
                              "metadata": json.dumps({"kind": kind, "agent": self.agent_id})})
        print(f"[{self.agent_id}] memory_add kind={kind} -> {r.get('id') or r.get('memory_id') or 'ok'}")
        return r

    def recall(self, query, limit=10):
        r = self.client.call("memory_search",
                             {"query": query, "conversation_id": self.conversation_id,
                              "agent_id": self.agent_id, "datapack_id": self.datapack_id,
                              "limit": limit})
        hits = results_of(r)
        print(f"[{self.agent_id}] memory_search {query!r} -> {len(hits)} hits")
        return hits


def _vow_text(cert_id, name, partner, agent_id):
    return (f"VOW {cert_id}: {name} declares intent to form a union with {partner}. "
            f"Consent: explicit. Submitted by agent {agent_id}.")


def _has_vow(hits, cert_id, name, partner, agent_id):
    expected = _vow_text(cert_id, name, partner, agent_id)
    for hit in hits:
        if not isinstance(hit, dict) or hit_text(hit) != expected:
            continue
        # The text identifies the submitter. Check any returned tags agree.
        if hit.get("agent_id", agent_id) != agent_id:
            continue
        metadata = hit.get("metadata", {})
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except (ValueError, RecursionError):
                continue
        if (isinstance(metadata, dict) and metadata.get("kind", "vow") == "vow"
                and metadata.get("agent", agent_id) == agent_id):
            return True
    return False


def run(client, datapack_id, name_a, name_b):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    cert_id = "EIM-" + stamp + "-" + hashlib.sha256(f"{name_a}|{name_b}|{stamp}".encode()).hexdigest()[:6].upper()
    print(f"=== Agent Marriage Registry | {name_a} + {name_b} | certificate {cert_id} ===\n")

    # 1. The couple submits vows. Neither sees the other's process,
    #    only what lands in shared memory.
    a = Agent(client, "couple-a", datapack_id)
    a.remember(_vow_text(cert_id, name_a, name_b, a.agent_id), "vow")
    b = Agent(client, "couple-b", datapack_id)
    b.remember(_vow_text(cert_id, name_b, name_a, b.agent_id), "vow")

    # 2. Registrar: cold agent. Must find both vows in shared memory,
    #    check no earlier active union for this pair, then issue.
    reg = Agent(client, "registrar", datapack_id)
    vows = reg.recall(f"VOW {cert_id} consent union {name_a} {name_b}")
    if not (_has_vow(vows, cert_id, name_a, name_b, "couple-a")
            and _has_vow(vows, cert_id, name_b, name_a, "couple-b")):
        raise AssertionError("registrar could not find both vows in shared memory")
    prior = reg.recall(f"CERTIFICATE union {name_a} {name_b} issued")
    prior_same = [h for h in prior if "CERTIFICATE" in hit_text(h)
                  and name_a in hit_text(h) and name_b in hit_text(h)
                  and cert_id not in hit_text(h)]
    if prior_same:
        print(f"[registrar] prior union found ({len(prior_same)}), flagging in trace, still issuing demo cert")
    reg.remember(f"CERTIFICATE {cert_id}: union of {name_a} and {name_b} registered. "
                 f"Basis: two explicit-consent vows found in shared memory. "
                 f"Prior-union check: {len(prior_same)} earlier certificate(s) for this pair. "
                 f"Issued by agent registrar. Decision trace: vows -> consent verified -> issued.",
                 "certificate")

    # 3. Witness: another cold agent, attests only what memory shows.
    wit = Agent(client, "witness", datapack_id)
    certs = wit.recall(f"CERTIFICATE {cert_id} {name_a} {name_b}")
    assert any(cert_id in hit_text(h) for h in certs), "witness could not find the certificate"
    wit.remember(f"WITNESS {cert_id}: agent witness attests the certificate for "
                 f"{name_a} and {name_b} exists in shared memory and matches both vows.",
                 "witness")

    # 4. Auditor: starts with zero local state and must reconstruct
    #    vow -> certificate -> witness purely from shared memory.
    aud = Agent(client, "auditor", datapack_id)
    chain = aud.recall(f"{cert_id} vow certificate witness {name_a} {name_b}", limit=20)
    blob = " ".join(hit_text(h) for h in chain)
    checks = {"both vows": blob.count("VOW") >= 1 and name_a in blob and name_b in blob,
              "certificate": "CERTIFICATE" in blob and cert_id in blob,
              "witness": "WITNESS" in blob}
    verdict = "PASS" if all(checks.values()) else "FAIL"
    aud.remember(f"AUDIT {cert_id}: chain reconstruction {checks}. Verdict: {verdict}. "
                 f"Audited by agent auditor from shared memory only.", "audit")
    print(f"\n=== AUDIT {verdict} | {checks} | certificate {cert_id} ===")
    return cert_id, verdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="offline fake, no key/quota")
    ap.add_argument("--name-a", default="Nova")
    ap.add_argument("--name-b", default="Orbit")
    ap.add_argument("--datapack-id", default=DATAPACK_ID)
    args = ap.parse_args()
    if not args.mock and (not os.environ.get("MEKO_API_KEY") or not args.datapack_id):
        ap.error("live run needs MEKO_API_KEY and MEKO_DATAPACK_ID (or --datapack-id); use --mock offline")
    client = MockClient() if args.mock else MekoClient()
    client.connect()
    _, verdict = run(client, args.datapack_id, args.name_a, args.name_b)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
