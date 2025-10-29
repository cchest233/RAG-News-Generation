import os
import asyncio
import time
import yaml
from json import loads
from dotenv import load_dotenv
from ..common.kafka import get_consumer, produce
from ..common.models import TOPICS, TaskType, TaskMessage
from ..common.db import init_db, Session, list_articles
from ..common.logging import get_logger

load_dotenv()
log = get_logger("controller")

BILLS_YAML = os.getenv("BILLS_YAML", "configs/bills.yaml")
GROUP_CTL = os.getenv("KAFKA_GROUP_CONTROLLER", "rag.controller2")

async def controller():
    await init_db()
    with open(BILLS_YAML, "r", encoding="utf-8") as f:
        bills = yaml.safe_load(f)
    log.info("controller start | bills=%d", len(bills))
    t0 = time.time()

    # directly dispatch generate tasks (article_worker will call LLM and produce final JSON)
    for bill in bills:
        await produce(TOPICS["draft_in"], key=bill, value=TaskMessage(bill_id=bill, task_type=TaskType.generate).model_dump())
        log.info("dispatched generate | bill=%s", bill)

    # wait drafts and export
    d_cons = await get_consumer(TOPICS["draft_out"], group_id=GROUP_CTL)
    done = set()
    try:
        async for rec in d_cons:
            done.add(rec.value.get("bill_id"))
            log.info("draft done | bill=%s", rec.value.get("bill_id"))
            if len(done) == len(bills):
                break
    finally:
        await d_cons.stop()

    # export
    from orjson import dumps
    async with Session() as s:
        arts = await list_articles(s)
        payload = []
        for a in arts:
            try:
                committees = loads(a.bill_committee_ids or "[]")
            except Exception:
                committees = []
            payload.append({
                "bill_id": a.bill_id,
                "bill_title": a.bill_title,
                "sponsor_bioguide_id": a.sponsor_bioguide_id,
                "bill_committee_ids": committees,
                "article_content": a.article_content,
            })
    os.makedirs("output", exist_ok=True)
    with open("output/articles.json", "wb") as f:
        f.write(dumps(payload))
    dt = time.time() - t0
    with open("output/benchmark.log", "w", encoding="utf-8") as bf:
        bf.write(f"articles={len(payload)} total_seconds={dt:.2f}\n")
    log.info("export complete | articles=%d -> output/articles.json (%.2fs)", len(payload), dt)

if __name__ == "__main__":
    asyncio.run(controller())
