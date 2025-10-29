import os
import json
from aiokafka import AIOKafkaProducer, AIOKafkaConsumer
from .logging import get_logger

log = get_logger("kafka")

def _bootstrap():
    return os.getenv("KAFKA_BOOTSTRAP", "127.0.0.1:19092")

async def get_producer():
    bootstrap = _bootstrap()
    producer = AIOKafkaProducer(
        bootstrap_servers=bootstrap,
        value_serializer=lambda v: json.dumps(v).encode(),
        key_serializer=lambda k: (k or "").encode(),
    )
    await producer.start()
    log.info("producer started | bootstrap=%s", bootstrap)
    return producer

async def get_consumer(topic: str, group_id: str):
    bootstrap = _bootstrap()
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap,
        group_id=group_id,
        value_deserializer=lambda v: json.loads(v.decode()),
        enable_auto_commit=True,
        auto_offset_reset="earliest",
    )
    await consumer.start()
    log.info("consumer started | topic=%s group=%s bootstrap=%s", topic, group_id, bootstrap)
    return consumer

async def produce(topic: str, key: str, value: dict):
    p = await get_producer()
    try:
        await p.send_and_wait(topic, value=value, key=key)
        log.info("produce | topic=%s key=%s", topic, key)
    finally:
        await p.stop()
        log.info("producer stopped")
