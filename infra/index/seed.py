"""Emit additive schema only. A historical seed is not evidence of rights."""
from pathlib import Path

print(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
