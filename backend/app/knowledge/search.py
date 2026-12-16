"""Notebook retrieval. Keep original line positions and use only explicitly selected local models."""
from array import array
import asyncio
from collections import Counter, OrderedDict
import hashlib
from heapq import nlargest
import ipaddress
from itertools import groupby
import math
from operator import itemgetter
import re
import threading
import unicodedata
from urllib.parse import urlsplit

from backend.app.model_gateway.private_chat import PrivateChat, PrivateModelError, endpoints, is_embedding_model
from backend.app.schemas.rag import RetrievedChunk
from backend.app.storage.vector_store import VectorStore


def normalize(s):
    return unicodedata.normalize("NFKC", s).lower().strip()


def tokens(s):
    text = normalize(s)
    words = re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]", text)
    return words + re.findall(r"(?=([\u3400-\u9fff]{2}))", text)


def bm25(query, texts):
    """BM25 with overlapping Chinese bigrams and an exact phrase boost."""
    sought = set(tokens(query))
    # Store just the postings for query terms, not every passage or a Counter per line.
    postings = {term: array("I") for term in sought}
    lengths = array("I")
    scores = []
    phrase = normalize(query)
    for index, text in enumerate(texts):
        row = tokens(text)
        lengths.append(len(row))
        scores.append(6.0 if phrase and phrase in normalize(text) else 0.0)
        for term, count in Counter(t for t in row if t in sought).items():
            postings[term].extend((index, count))
    n = len(lengths)
    mean = sum(lengths) / max(1, n) or 1
    for term in sorted(postings):
        pairs = postings[term]
        frequency = len(pairs) // 2
        idf = math.log(1 + (n - frequency + .5) / (frequency + .5))
        factor = .18 if len(term) == 1 and not term.isascii() and len(sought) > 1 else 1
        for pos in range(0, len(pairs), 2):
            index, times = pairs[pos], pairs[pos + 1]
            norm = 1.3 * (.25 + .75 * lengths[index] / mean)
            scores[index] += idf * times * 2.3 / (times + norm) * factor
    return scores


class EvidenceIndex(VectorStore):
    """Prefer rare terms and retain both revisions in long comparisons."""
    def search(self, query, knowledge_base_ids, top_k=5, retrieval_type="hybrid"):
        chunks = list(self.file_store.iter_chunks(knowledge_base_ids))
        if len(chunks) <= 2:
            return super().search(query, knowledge_base_ids, top_k, retrieval_type)
        scores = bm25(query, [c.text for c in chunks])
        ranked = sorted(range(len(scores)), key=lambda i: -scores[i])
        maximum = max(scores) or 1
        hits, seen = [], set()
        for i in ranked:
            doc = chunks[i].document_id
            if doc not in seen:
                hits.append(i)
                seen.add(doc)
        order = hits + [i for i in ranked if i not in hits]
        return [RetrievedChunk(chunk=chunks[i], score=round(scores[i] / maximum, 5))
                for i in order[:top_k]]


def passages(documents):
    for doc in documents:
        # Offsets are Unicode code points in the stored snapshot, never UTF-8
        # bytes, UTF-16 code units or positions in the normalized search text.
        text = doc["text"]
        base, line = 0, 1
        while base < len(text):
            end = text.find("\n", base)
            if end == -1:
                end = len(text)
            for start in range(base, end, 340):
                stop = min(start + 400, end)
                excerpt = text[start:stop]
                if excerpt.strip():
                    yield dict(project=doc["project_id"], document_id=doc["id"], name=doc["name"],
                               version=doc["version"], line=line, quote=excerpt, sha256=doc["sha256"],
                               start_offset=start, end_offset=stop)
                if stop == end:
                    break
            base, line = end + 1, line + 1


def require_local():
    host = urlsplit(endpoints()["ollama"]).hostname
    if host != "localhost" and not ipaddress.ip_address(host).is_loopback:
        raise PrivateModelError("语义检索仅使用本机 Ollama")


async def available():
    require_local()
    async with PrivateChat().client("ollama") as c:
        tags = (await c.get("api/tags", timeout=4)).raise_for_status().json()
        return {m["name"]: m["digest"] for m in tags["models"] if not m.get("remote_model")
                and not m.get("remote_host") and "cloud" not in m["name"].lower()
                and is_embedding_model(m["name"])}


_cache = OrderedDict()
_lock = threading.Lock()


def unit(row):
    magnitude = math.sqrt(sum(x * x for x in row))
    if not math.isfinite(magnitude) or not magnitude or len(row) > 16384:
        raise ValueError("无效向量")
    return array("f", [v / magnitude for v in row])


async def similarities(query, texts, model):
    tag = (await available()).get(model)
    if not tag:
        raise PrivateModelError("所选向量模型未安装在本机")
    async with PrivateChat().client("ollama") as c:
        info = (await c.post("api/show", json={"model": model})).raise_for_status().json()
        PrivateChat.validate_local_details(info)
        if "embedding" not in info.get("capabilities", []):
            raise PrivateModelError("所选模型不支持向量检索")
        inputs = [query] + texts
        keys = [(tag, hashlib.sha256(t.encode()).digest()) for t in inputs]
        with _lock:
            vectors = {key: _cache[key] for key in keys if key in _cache}
        todo = list({k: text for k, text in zip(keys, inputs) if k not in vectors}.items())
        for pos in range(0, len(todo), 16):
            batch = todo[pos:pos+16]
            res = await c.post("api/embed", json={"model": model, "truncate": False,
                                                   "input": [t for _, t in batch]})
            body = res.raise_for_status().json()
            rows = body["embeddings"]
            if body["model"] != model or len(batch) != len(rows):
                raise ValueError("向量响应不匹配")
            for (k, _), row in zip(batch, rows):
                vectors[k] = unit(row)
        if (await available()).get(model) != tag:
            raise PrivateModelError("向量模型版本变化，请重新检索")
        base = vectors[keys[0]]
        if any(len(v) != len(base) for v in vectors.values()):
            raise ValueError("向量维度不匹配")
        with _lock:
            for k in keys[1:]:
                _cache[k] = vectors[k]
                _cache.move_to_end(k)
            while len(_cache) > 2048:
                _cache.popitem(last=False)
        return [sum(a*b for a, b in zip(base, vectors[k])) for k in keys[1:]], tag


def _candidates(documents, query, semantic, limit):
    # Scan the same immutable snapshots twice. Only the highest scoring excerpts
    # survive the second pass. Overlapping windows from one line are consecutive.
    scores = bm25(query, (row["quote"] for row in passages(documents)))
    weighted = zip(scores, passages(documents))
    if semantic:
        return len(scores), nlargest(128, weighted, key=itemgetter(0))
    groups = groupby(weighted, key=lambda pair: (pair[1]["document_id"], pair[1]["line"]))
    best = (max(group, key=itemgetter(0)) for _, group in groups)
    return len(scores), nlargest(limit, (pair for pair in best if pair[0] > 0), key=itemgetter(0))


async def search(documents, query, model="", limit=10):
    total, candidates = await asyncio.to_thread(_candidates, documents, query, bool(model), limit)
    ranked = range(len(candidates))
    semantic, digest = {}, ""
    if model and candidates:
        # Bound work on the model. Report candidate coverage to avoid claiming exhaustive search.
        peak = candidates[0][0] or 1
        scores, digest = await similarities(query, [row["quote"] for _, row in candidates], model)
        semantic = dict(enumerate(scores))
        ranked = sorted(ranked, key=lambda i: -(.75 * semantic[i] + .25 * candidates[i][0] / peak))
    results, seen = [], set()
    for i in ranked:
        lexical, row = candidates[i]
        key = (row["document_id"], row["line"])
        if key in seen:
            continue
        seen.add(key)
        results.append(dict(row, lexical=round(lexical, 3),
                            cosine=round(semantic[i], 4) if semantic else None))
        if len(results) == limit:
            break
    return {"items": results, "passages": total, "embedded": len(semantic),
            "model": model, "digest": digest, "documents": len(documents)}
