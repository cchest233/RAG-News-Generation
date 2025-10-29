import os
from typing import List, Optional
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import String, Integer, Text
from sqlalchemy import select
from .models import Article

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data.db")

class Base(DeclarativeBase):
    pass

class ArticleRecord(Base):
    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bill_id: Mapped[str] = mapped_column(String(64), unique=True)
    bill_title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    sponsor_bioguide_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    bill_committee_ids: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    article_content: Mapped[str] = mapped_column(Text)

engine = create_async_engine(DATABASE_URL, echo=False)
Session = async_sessionmaker(engine, expire_on_commit=False)

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

async def save_article(session: AsyncSession, art: Article):
    q = await session.execute(select(ArticleRecord).where(ArticleRecord.bill_id==art.bill_id))
    row = q.scalar_one_or_none()
    if row:
        await session.delete(row)
        await session.flush()
    from json import dumps
    rec = ArticleRecord(
        bill_id=art.bill_id,
        bill_title=art.bill_title,
        sponsor_bioguide_id=art.sponsor_bioguide_id,
        bill_committee_ids=dumps(art.bill_committee_ids),
        article_content=art.article_content,
    )
    session.add(rec)
    await session.commit()

async def list_articles(session: AsyncSession):
    q = await session.execute(select(ArticleRecord))
    return q.scalars().all()
