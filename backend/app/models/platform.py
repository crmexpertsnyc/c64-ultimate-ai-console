"""Machines, their interfaces and storage, where copies of a game are, and the jobs that put them there.

New tables only: the library (``games``/``media``) is untouched, so an older version of the console still opens the
database. A copy belongs to a storage volume and a path relative to it, never to a drive letter or an address.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class Machine(Base):
    """A physical (or simulated) computer. A cartridge and the Ultimate it sits in are one machine."""
    __tablename__ = "machines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MachineInterface(Base):
    """One way to reach a machine: the Ultimate's REST API, a TeensyROM through its own service, or the simulator."""
    __tablename__ = "machine_interfaces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))                   # ultimate | teensyrom | simulator
    key: Mapped[str] = mapped_column(String(120), unique=True)      # the device's own id
    product: Mapped[str] = mapped_column(String(80), default="")
    firmware: Mapped[str] = mapped_column(String(40), default="")
    fpga: Mapped[str] = mapped_column(String(40), default="")
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CapabilitySnapshot(Base):
    """What a device could do with one firmware, to compare after an update."""
    __tablename__ = "capability_snapshots"
    __table_args__ = (UniqueConstraint("interface_id", "firmware", "fpga", name="uq_capability_firmware"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    interface_id: Mapped[int] = mapped_column(ForeignKey("machine_interfaces.id"), index=True)
    firmware: Mapped[str] = mapped_column(String(40))
    fpga: Mapped[str] = mapped_column(String(40), default="")
    states: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class StorageVolume(Base):
    __tablename__ = "storage_volumes"
    __table_args__ = (UniqueConstraint("interface_id", "root", name="uq_volume_root"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # None: this PC
    interface_id: Mapped[int | None] = mapped_column(ForeignKey("machine_interfaces.id"), nullable=True, index=True)
    root: Mapped[str] = mapped_column(String(60))                   # "Usb0", "SD", "USB", "files"
    label: Mapped[str] = mapped_column(String(80))
    available: Mapped[bool] = mapped_column(Boolean, default=True)  # offline is unavailable, never deleted
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MediaLocation(Base):
    """A file the console put on (or verified on) a volume: a copy of library media, or a save disk for a game."""
    __tablename__ = "media_locations"
    __table_args__ = (UniqueConstraint("volume_id", "path_key", name="uq_location_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"), index=True)
    path: Mapped[str] = mapped_column(String(1024))                 # relative to the volume, "/" separated
    path_key: Mapped[str] = mapped_column(String(1024))             # casefolded: FAT does not tell Game from GAME
    role: Mapped[str] = mapped_column(String(10), default="copy")   # copy | save | blank
    game_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    media_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # save disks are private
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verified: Mapped[str] = mapped_column(String(10), default="none")   # hash | size | none
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TransferJob(Base):
    __tablename__ = "transfer_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"))
    folder: Mapped[str] = mapped_column(String(1024))
    source: Mapped[str] = mapped_column(String(30), default="ui")   # who asked
    state: Mapped[str] = mapped_column(String(14), default="queued", index=True)
    allow_interrupt: Mapped[bool] = mapped_column(Boolean, default=False)


class TransferItem(Base):
    __tablename__ = "transfer_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("transfer_jobs.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    origin: Mapped[dict[str, Any]] = mapped_column(JSON)            # {"mediaId": 1} or {"volumeId": 2, "path": "x"}
    path: Mapped[str] = mapped_column(String(1024))                 # destination, relative to the volume
    game_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    media_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(14), default="queued")
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    started_write: Mapped[bool] = mapped_column(Boolean, default=False)     # a partial file there may be ours
    verified: Mapped[str] = mapped_column(String(10), default="none")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    seconds: Mapped[float] = mapped_column(Float, default=0.0)


class SyncRule(Base):
    """One-way: copies what is missing to a volume. It never deletes and never overwrites."""
    __tablename__ = "sync_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"))
    folder: Mapped[str] = mapped_column(String(1024))
    selection: Mapped[str] = mapped_column(String(20), default="favorites")     # favorites | all
    automatic: Mapped[bool] = mapped_column(Boolean, default=False)             # only when nothing is playing
    trigger: Mapped[str] = mapped_column(String(10), default="daily")           # daily | connect | import
    last_run: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
