"""Modular WebSocket packet decoder sub-package for TuTienManager."""
from decoder.binary import _read_varint, _zigzag_decode, encode_zigzag_varint, unpack_0xde
from decoder.models import (
    BossRealtimeEvent,
    CharacterState,
    LiveBossState,
    LootDropEvent,
    WorldEventItem,
    classify_color_rarity,
    learn_item_name,
    merge_static_catalog,
    update_char_exp_and_canco,
)
