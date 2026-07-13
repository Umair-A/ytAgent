"""SQLite database - stores topics, source videos, shorts and upload stats."""
from datetime import datetime
from sqlalchemy import (create_engine, Column, Integer, String, Float,
                        DateTime, ForeignKey, Text)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship

import config

Base = declarative_base()


class Topic(Base):
    __tablename__ = "topics"
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    keyword = Column(String)
    score = Column(Float, default=0)           # trend score (views based)
    created_at = Column(DateTime, default=datetime.utcnow)
    status = Column(String, default="new")     # new -> downloaded -> done
    videos = relationship("SourceVideo", back_populates="topic")


class SourceVideo(Base):
    __tablename__ = "source_videos"
    id = Column(Integer, primary_key=True)
    topic_id = Column(Integer, ForeignKey("topics.id"))
    video_id = Column(String, unique=True)
    title = Column(String)
    url = Column(String)
    views = Column(Integer, default=0)
    file_path = Column(String)
    status = Column(String, default="downloaded")  # downloaded -> edited
    created_at = Column(DateTime, default=datetime.utcnow)
    topic = relationship("Topic", back_populates="videos")
    shorts = relationship("Short", back_populates="source")


class Short(Base):
    __tablename__ = "shorts"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("source_videos.id"))
    file_path = Column(String)
    thumb_path = Column(String)
    duration = Column(Integer)
    title = Column(String)
    description = Column(Text)
    status = Column(String, default="ready")   # ready -> uploaded -> failed
    yt_video_id = Column(String)               # id after upload
    views = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    uploaded_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    source = relationship("SourceVideo", back_populates="shorts")


class VideoSnapshot(Base):
    """View-count snapshot of ANY scanned video (competitor intel).

    One row per video per scan. Two snapshots of the same video let the
    intel engine compute true current velocity: (views2-views1)/(t2-t1),
    instead of the lifetime average views/age.
    """
    __tablename__ = "video_snapshots"
    id = Column(Integer, primary_key=True)
    video_id = Column(String, index=True, nullable=False)
    views = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    scanned_at = Column(DateTime, index=True, nullable=False)  # UTC, naive


engine = create_engine(f"sqlite:///{config.DB_PATH}")
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)


def get_session():
    return Session()
