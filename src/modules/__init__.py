from typing import List, Type

from modules.auto_helper import AutoHelperModule
from modules.base_module import BaseModule
from modules.boss_radar import BossRadarModule
from modules.dps_meter import CombatMeterModule
from modules.fishing_helper import FishingHelperModule
from modules.market_scanner import MarketScannerModule
from modules.reforge_helper import ReforgeHelperModule
from modules.tien_khu_compass import TienKhuCompassModule
from modules.ws_inspector import WsInspectorModule

# Danh sách các module mở rộng sẽ được nạp tự động vào Sidebar bên trái.
REGISTERED_MODULES: List[Type[BaseModule]] = [
    AutoHelperModule,
    BossRadarModule,
    TienKhuCompassModule,
    FishingHelperModule,
    ReforgeHelperModule,
    MarketScannerModule,
    CombatMeterModule,
    WsInspectorModule,
]
