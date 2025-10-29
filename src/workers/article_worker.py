import os
import asyncio
import json
from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession
from ..common.kafka import get_consumer, produce
from ..common.models import TOPICS, TaskType, TaskMessage, Article
from ..common.db import Session, init_db, save_article
from ..common import congress
from ..common.logging import get_logger
from ..common.llm import get_llm

load_dotenv()

GROUP = os.getenv("KAFKA_GROUP_ARTICLE", "rag.article")
log = get_logger("worker.article")

def _extract_links(md: str):
    import re
    return re.findall(r"\((https?://[^)\s]+)\)", md or "")

async def _linkcheck(content: str):
    if not content or not os.getenv("LINKCHECK"):
        return
    import httpx
    urls = [u for u in _extract_links(content) if u.startswith("https://www.congress.gov/")]
    if not urls:
        return
    try:
        with httpx.Client(timeout=5, follow_redirects=True) as client:
            for u in set(urls):
                try:
                    r = client.head(u)
                    if r.status_code >= 400:
                        log.warning("linkcheck non-200 | %s -> %s", u, r.status_code)
                except Exception as e:
                    log.warning("linkcheck error | %s | %s", u, e)
    except Exception:
        pass

async def handle(msg: TaskMessage):
    bill_id = msg.bill_id
    data = congress.get_bill(bill_id)
    bill_title = data.get("title") or ""
    bill_url = data.get("url") or ""
    raw = data.get("raw") or {}
    temp = float(os.getenv("ARTICLE_TEMPERATURE", "0.4"))
    try:
        from ..common.congress import get_bill_committees
        committees_hint = get_bill_committees(bill_id)
    except Exception:
        committees_hint = []
    jstr, _, _ = get_llm().write_article_json(
        bill_id=bill_id,
        bill_title=bill_title,
        bill_url=bill_url,
        bill_raw=raw,
        committees_hint=committees_hint,
        max_tokens=1200,
        temperature=temp,
    )
    try:
        obj = json.loads(jstr) if jstr else {}
    except Exception:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    # fallbacks
    obj.setdefault("bill_id", bill_id)
    obj.setdefault("bill_title", bill_title)
    obj.setdefault("sponsor_bioguide_id", None)
    obj.setdefault("bill_committee_ids", [])
    # first, try official committees endpoint (no session fallback)
    if not obj.get("bill_committee_ids"):
        try:
            from ..common.congress import get_bill_committees
            obj["bill_committee_ids"] = get_bill_committees(bill_id)
        except Exception:
            pass
    # deterministic fallback from raw: first 4 alphabetic chars uppercase
    if not obj.get("bill_committee_ids"):
        codes = set()
        committees = raw.get("committees") or []
        if isinstance(committees, list):
            for c in committees:
                if not isinstance(c, dict):
                    continue
                for k in ("committeeCode", "systemCode", "code"):
                    v = c.get(k)
                    if v:
                        try:
                            letters = "".join(ch for ch in str(v) if ch.isalpha())[:4].upper()
                            if letters:
                                codes.add(letters)
                        except Exception:
                            pass
                for k in ("url", "committeeUrl", "link"):
                    u = c.get(k)
                    if isinstance(u, str) and "/" in u:
                        seg = u.rstrip("/").split("/")[-1]
                        letters = "".join(ch for ch in seg if ch.isalpha())[:4].upper()
                        if letters:
                            codes.add(letters)
        if codes:
            obj["bill_committee_ids"] = sorted(codes)
    if not obj.get("article_content"):
        heading = f"## {bill_title} ({bill_id})" if bill_title else f"## Bill {bill_id}"
        link = f"\n\n[Full text]({bill_url})" if bill_url else ""
        obj["article_content"] = heading + link
    await _linkcheck(obj.get("article_content"))
    async with Session() as session:  # type: AsyncSession
        art = Article(
            bill_id=bill_id,
            bill_title=obj.get("bill_title"),
            sponsor_bioguide_id=obj.get("sponsor_bioguide_id"),
            bill_committee_ids=obj.get("bill_committee_ids") or [],
            article_content=obj.get("article_content") or "",
        )
        await save_article(session, art)
        log.info("saved article | bill=%s size=%d", bill_id, len(art.article_content))
    await produce(TOPICS["draft_out"], key=bill_id, value={"bill_id": bill_id, "ok": True})
    log.info("emitted draft_out | bill=%s", bill_id)

async def main():
    await init_db()
    consumer = await get_consumer(TOPICS["draft_in"], GROUP)
    try:
        async for message in consumer:
            payload = message.value
            try:
                msg = TaskMessage(**payload)
            except Exception:
                continue
            if msg.task_type == TaskType.generate:
                await handle(msg)
    finally:
        await consumer.stop()

if __name__ == "__main__":
    asyncio.run(main())
