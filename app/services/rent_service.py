"""
AirRev Engine — Rent Insight Service
LTR rent estimates by community + bedroom count

Data source: Calgary Community Rent Breakdown (May 2026), recalibrated Nov 2026 to liv.rent quadrant averages (Calgary) and RentFaster city averages (Airdrie, Chestermere); Okotoks left at May 2026 + Airdrie/Chestermere/Okotoks
             Rent Report (May 2026). Compiled from RentFaster, Zumper, Apartments.com,
             liv.rent, CMHC, and active listing data.

Refresh cadence: Quarterly (Feb / May / Aug / Nov). Update RENT_DATA_VINTAGE below
                 and re-run the data collection script when refreshing.

Format: community_key -> {bedrooms: (low, avg, high)}
  - bedrooms: 0=studio, 1, 2, 3, 4
  - all figures CAD/month, unfurnished, April 2026 unless noted
  - community_key: lowercase, spaces stripped to match DDF CommunityName
"""

import json
import re
import math
import os
from typing import Dict, Optional, Tuple
from app.models.schemas import RentInsightResponse
from datetime import datetime

# ─────────────────────────────────────────────────────────────────────────────
# GEOCODES — 222 Calgary community centroids (lat/lng)
# Used for proximity fallback when CommunityName is blank or unknown
# ─────────────────────────────────────────────────────────────────────────────

def _load_geocodes() -> Dict[str, dict]:
    path = os.path.join(os.path.dirname(__file__), "..", "data", "community_geocodes.json")
    try:
        with open(os.path.normpath(path)) as f:
            return json.load(f)
    except Exception:
        return {}

COMMUNITY_GEOCODES: Dict[str, dict] = _load_geocodes()

RENT_DATA_VINTAGE = "2026-11"  # Update when data is refreshed


# ─────────────────────────────────────────────────────────────────────────────
# CALGARY — 82 communities, May 2026
# Sources: Zumper (May 16 2026), liv.rent, RentFaster, Apartments.com, CMHC
# ─────────────────────────────────────────────────────────────────────────────

CALGARY_RENT_DATA: Dict[str, Dict[int, Tuple[float, float, float]]] = {

    # ── City Centre / Inner City ──────────────────────────────────────────────
    # Updated to Zumper May 2026 for Bridgeland, Mission, Downtown Calgary (new), Shaganappi (new)
    "Downtown East Village": {
        1: (1530, 1815, 1870),
        2: (1995, 2400, 2810),
        3: (2710, 3160, 3615),
    },
    "Downtown Commercial Core": {
        1: (1445, 1670, 1785),
        2: (1900, 2220, 2535),
        3: (2530, 3070, 3615),
    },
    "Eau Claire": {
        1: (1275, 1380, 1485),
        2: (1720, 1945, 2175),
    },
    "Downtown Calgary": {
        0: (1060, 1230, 1445),
        1: (1445, 1655, 1785),  # Zumper May 2026: avg $1,950 (new entry)
        2: (1900, 2175, 2445),
        3: (2530, 2890, 3435),
    },
    "Beltline": {
        0: (1190, 1400, 1655),
        1: (1360, 1590, 1700),
        2: (1900, 2220, 2535),
        3: (2710, 3050, 3390),
    },
    "Cliff Bungalow": {
        1: (1530, 1700, 1870),
        2: (2175, 2355, 2535),
        3: (2710, 2935, 3160),
    },
    "Mission": {
        0: (1145, 1315, 1570),
        1: (1360, 1570, 1740),  # Zumper May 2026: avg $1,847 (-$108 vs Apr)
        2: (1900, 2220, 2535),
        3: (2530, 2845, 3160),
    },
    "Kensington": {
        0: (1105, 1275, 1530),
        1: (1615, 1655, 1700),
        2: (1995, 2220, 2445),
        3: (2530, 2845, 3160),
    },
    "Shaganappi": {
        1: (1375, 1620, 1760),  # Zumper May 2026: avg $1,887 (new entry)
        2: (1635, 1850, 2065),
        3: (2210, 2500, 2790),
    },
    "Hillhurst": {
        1: (1615, 1655, 1700),
        2: (1995, 2220, 2445),
        3: (2530, 2845, 3160),
    },
    "Bridgeland": {
        0: (1105, 1275, 1530),
        1: (1445, 1745, 1870),  # Zumper May 2026: avg $2,051 (+$166 vs Apr)
        2: (1900, 2100, 2300),  # Dec 2026: set to 1,900 to 2,300 per Bryan (liv.rent, Zumper, CMHC check)
        3: (2575, 2870, 3160),
    },
    "Inglewood": {
        0: (1060, 1230, 1485),
        1: (1360, 1570, 1690),
        2: (1810, 2085, 2355),
        3: (2260, 2575, 2890),
    },
    "Ramsay": {
        1: (1445, 1605, 1700),
        2: (1810, 2040, 2265),
    },
    "Bankview": {
        0: (850, 1020, 1275),
        1: (1020, 1205, 1360),
        2: (1360, 1585, 1810),
    },
    "Sunalta": {
        1: (1145, 1265, 1360),
        2: (1450, 1630, 1810),
    },
    "Lower Mount Royal": {
        1: (1190, 1315, 1445),
        2: (1540, 1765, 1995),
    },
    "Upper Mount Royal": {
        1: (1145, 1250, 1360),
        2: (1450, 1675, 1900),
    },
    "Crescent Heights": {
        1: (1190, 1315, 1445),
        2: (1540, 1765, 1995),
        3: (1990, 2260, 2530),
    },
    "Mount Pleasant": {
        1: (1190, 1315, 1445),
        2: (1540, 1765, 1995),
        3: (1990, 2260, 2530),
    },
    "Renfrew": {
        1: (1275, 1400, 1530),
        2: (1720, 1945, 2175),
        3: (2260, 2550, 3160),
    },
    "Tuxedo Park": {
        1: (1190, 1280, 1400),
        2: (1540, 1720, 1900),
    },
    "Altadore": {
        0: (1020, 1190, 1400),
        1: (1145, 1565, 1655),
        2: (1630, 1995, 2580),
        3: (1400, 2145, 2890),
        4: (2890, 3435, 4155),
    },
    "Marda Loop": {
        1: (1145, 1565, 1655),
        2: (1630, 1995, 2580),
        3: (1400, 2145, 2890),
    },

    # ── Southwest (SW) ────────────────────────────────────────────────────────
    "Garrison Woods": {
        1: (1405, 1545, 1685),
        2: (1710, 2000, 2285),
        3: (2275, 2585, 2895),
    },
    "South Calgary": {
        1: (1405, 1545, 1685),
        2: (1710, 2000, 2285),
        3: (2275, 2585, 2895),
    },
    "Erlton": {
        1: (1500, 1640, 1780),
        2: (1810, 2045, 2285),
    },
    "Parkhill": {
        1: (1500, 1640, 1780),
        2: (1810, 2045, 2285),
    },
    "Windsor Park": {
        1: (1405, 1545, 1685),
        2: (1710, 2000, 2285),
        3: (2275, 2685, 3100),
    },
    "Britannia": {
        1: (1405, 1545, 1685),
        2: (1710, 2000, 2285),
        3: (2275, 2685, 3100),
    },
    "Kingsland": {
        1: (1310, 1455, 1545),
        2: (1710, 1905, 2095),
    },
    "Haysboro": {
        1: (1405, 1660, 1780),
        2: (1710, 1950, 2095),
    },
    "Oakridge": {
        1: (1310, 1475, 1545),
        2: (1615, 1855, 2095),
        3: (2065, 2375, 2685),
    },
    "Braeside": {
        1: (1220, 1405, 1500),
        2: (1520, 1760, 2000),
        3: (2065, 2375, 2585),
    },
    "Glamorgan": {
        1: (1310, 1455, 1595),
        2: (1615, 1905, 2190),
        3: (2170, 2530, 2895),
    },
    "Lakeview": {
        1: (1310, 1500, 1685),
        2: (1710, 2000, 2285),
        3: (2275, 2585, 2895),
    },
    "Signal Hill": {
        1: (1545, 1830, 2205),
        2: (2045, 2425, 2900),
        3: (2840, 3305, 4030),
        4: (3305, 3925, 4750),
    },
    "Chinook Park": {
        1: (1500, 1595, 1830),
        2: (1810, 2045, 2285),
    },
    "Southwood": {
        1: (1500, 1770, 1830),
        2: (1810, 2045, 2285),
    },
    "Applewood Park": {
        0: (845, 1030, 1220),
        1: (1030, 1225, 1310),
        2: (1330, 1520, 1710),
    },

    # ── Northwest (NW) ──────────────────────────────────────────────
    # Sage Hill avg updated to Zumper May 2026
    "Varsity": {
        1: (1285, 1610, 1715),
        2: (1565, 1770, 1890),
        3: (2115, 2405, 2690),
    },
    "Brentwood": {
        1: (1115, 1285, 1460),
        2: (1305, 1600, 1890),
        3: (2165, 2380, 2595),
    },
    "Dalhousie": {
        1: (1375, 1715, 1800),
        2: (1720, 1935, 2150),
        3: (2305, 2690, 3075),
    },
    "Bowness": {
        0: (945, 1280, 1375),
        1: (1280, 1490, 1555),
        2: (1375, 1635, 1890),
        3: (1920, 2260, 2595),
    },
    "Montgomery": {
        1: (1375, 1500, 1630),
        2: (1635, 1860, 2065),
        3: (2115, 2405, 2690),
    },
    "Royal Oak": {
        1: (1375, 1545, 1630),
        2: (1635, 1850, 2065),
        3: (2020, 2355, 2690),
    },
    "Tuscany": {
        1: (1460, 1700, 2045),
        2: (1875, 2220, 2650),
        3: (2670, 3125, 3795),
        4: (3125, 3700, 4470),
    },
    "Sage Hill": {
        0: (1030, 1135, 1285),
        1: (1285, 1645, 1800),  # Zumper May 2026: avg $1,917 (+$117 vs Apr)
        2: (1465, 1750, 1755),
        3: (2015, 2135, 2260),
    },
    "Evanston": {
        1: (1260, 1400, 1540),
        2: (1435, 1665, 1890),
        3: (2115, 2380, 2595),
        4: (3075, 3655, 4420),
    },
    "Nolan Hill": {
        1: (1225, 1340, 1460),
        2: (1460, 1675, 1890),
        3: (2020, 2305, 2595),
    },
    "Panorama Hills": {
        1: (1145, 1445, 1675),
        2: (1675, 1820, 2020),
        3: (2010, 2325, 2645),
        4: (3075, 3655, 4420),
    },
    "Sherwood": {
        1: (1375, 1500, 1630),
        2: (1635, 1850, 2065),
        3: (2115, 2405, 2690),
    },
    "Kincora": {
        1: (1375, 1545, 1630),
        2: (1720, 1805, 2065),
        3: (2115, 2355, 2595),
    },

    # ── Southeast (SE) ────────────────────────────────────────────────────────
    "Mahogany": {
        1: (1235, 1585, 1630),
        2: (1800, 2055, 2280),
        3: (2115, 2555, 3220),
        4: (2995, 3585, 4505),
    },
    "Auburn Bay": {
        1: (1110, 1385, 1495),
        2: (1050, 1755, 2065),
        3: (2300, 2635, 2940),
        4: (3080, 3630, 4365),
    },
    "Seton": {
        1: (1145, 1515, 1675),
        2: (1670, 1915, 2325),
        3: (2095, 2535, 3220),
    },
    "McKenzie Towne": {
        1: (1355, 1495, 1630),
        2: (2005, 2095, 2190),
        3: (1840, 2205, 2575),
    },
    "Cranston": {
        1: (1450, 1590, 1720),
        2: (1730, 1960, 2190),
        3: (2205, 2480, 2760),
        4: (3035, 3585, 4320),
    },
    "Copperfield": {
        1: (1285, 1465, 1600),
        2: (1505, 1710, 1915),
        3: (2115, 2435, 2760),
    },
    "New Brighton": {
        1: (1530, 1555, 1810),
        2: (1460, 1805, 2005),
        3: (2115, 2435, 2760),
    },
    "Legacy": {
        1: (1360, 1495, 1630),
        2: (1640, 1915, 2190),
        3: (2025, 2300, 2575),
    },
    "Walden": {
        1: (1450, 1585, 1720),
        2: (1730, 1940, 2145),
        3: (2025, 2250, 2480),
    },
    "Chaparral": {
        1: (1360, 1435, 1630),
        2: (1525, 1765, 2005),
        3: (2025, 2250, 2480),
    },
    "Quarry Park": {
        1: (1525, 1670, 1815),
        2: (1730, 1845, 2190),
        3: (2205, 2480, 2760),
    },
    "Douglasdale": {
        1: (1450, 1595, 1720),
        2: (1575, 1790, 2005),
        3: (2205, 2390, 2575),
    },
    "Riverbend": {
        1: (1450, 1565, 1720),
        2: (1575, 1790, 2005),
        3: (2205, 2390, 2575),
    },
    "Forest Lawn": {
        0: (860, 995, 1225),
        1: (1090, 1350, 1450),
        2: (1275, 1505, 1730),
        3: (1565, 1840, 2115),
    },
    "Albert Park": {
        1: (1090, 1270, 1450),
        2: (1275, 1505, 1730),
        3: (1565, 1840, 2115),
    },
    "Silverado": {
        1: (1270, 1455, 1540),
        2: (1550, 1760, 1915),
        3: (1840, 2070, 2300),
    },
    # SOUTH communities (same quadrant as Silverado/Chaparral/Legacy)
    "Bridlewood": {
        1: (1310, 1480, 1640),
        2: (1615, 1825, 2045),
        3: (2170, 2430, 2685),
    },
    "Evergreen": {
        1: (1330, 1500, 1670),
        2: (1635, 1855, 2095),
        3: (2220, 2480, 2740),
    },
    "Shawnessy": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2120, 2355, 2635),
    },
    "Sundance": {
        1: (1295, 1460, 1620),
        2: (1600, 1810, 2025),
        3: (2170, 2405, 2665),
    },
    "Somerset": {
        1: (1265, 1425, 1595),
        2: (1550, 1760, 1980),
        3: (2065, 2325, 2585),
    },
    "Midnapore": {
        1: (1295, 1460, 1620),
        2: (1600, 1810, 2025),
        3: (2170, 2405, 2665),
    },
    "Millrise": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    "Shawnee Slopes": {
        1: (1310, 1480, 1640),
        2: (1615, 1825, 2045),
        3: (2170, 2430, 2685),
    },
    "Canyon Meadows": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    "Acadia": {
        1: (1220, 1385, 1545),
        2: (1520, 1730, 1950),
        3: (2015, 2275, 2530),
    },
    "Cedarbrae": {
        1: (1220, 1385, 1545),
        2: (1520, 1730, 1950),
        3: (2015, 2275, 2530),
    },
    "Fairview": {
        1: (1220, 1385, 1545),
        2: (1505, 1710, 1930),
        3: (2015, 2250, 2510),
    },
    "Willow Park": {
        1: (1295, 1460, 1620),
        2: (1600, 1810, 2025),
        3: (2170, 2405, 2665),
    },
    "Lake Bonavista": {
        1: (1330, 1500, 1670),
        2: (1635, 1855, 2095),
        3: (2275, 2530, 2790),
    },
    "Woodbine": {
        1: (1295, 1460, 1620),
        2: (1600, 1810, 2025),
        3: (2170, 2405, 2665),
    },
    "Woodlands": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    "Palliser": {
        1: (1310, 1480, 1640),
        2: (1615, 1825, 2045),
        3: (2170, 2430, 2685),
    },
    "Pump Hill": {
        1: (1405, 1595, 1780),
        2: (1760, 2000, 2285),
        3: (2480, 2790, 3305),
    },
    "Yorkville": {
        1: (1265, 1425, 1595),
        2: (1550, 1760, 1980),
        3: (2065, 2325, 2585),
    },
    "Belmont": {
        1: (1265, 1425, 1595),
        2: (1550, 1760, 1980),
        3: (2065, 2325, 2585),
    },
    "Wolf Willow": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    # WEST communities — Springbank Hill updated to Zumper May 2026
    "Aspen Woods": {
        1: (1500, 1705, 1920),
        2: (1855, 2095, 2380),
        3: (2585, 2945, 3410),
    },
    "Coach Hill": {
        1: (1360, 1545, 1735),
        2: (1710, 1930, 2170),
        3: (2275, 2585, 2895),
    },
    "Cougar Ridge": {
        1: (1360, 1535, 1715),
        2: (1710, 1920, 2160),
        3: (2275, 2560, 2870),
    },
    "Discovery Ridge": {
        1: (1405, 1595, 1780),
        2: (1760, 2000, 2235),
        3: (2375, 2685, 3050),
    },
    "Springbank Hill": {
        1: (1830, 2110, 2390),  # Zumper May 2026: avg $2,250 (+$150 vs Apr)
        2: (2000, 2285, 2570),
        3: (2685, 3050, 3410),
    },
    "West Springs": {
        1: (1455, 1640, 1830),
        2: (1810, 2045, 2285),
        3: (2480, 2790, 3200),
    },
    "Glenbrook": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    "Glendale": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    "Rosscarrock": {
        1: (1220, 1385, 1545),
        2: (1520, 1730, 1950),
        3: (2015, 2275, 2530),
    },
    "Wildwood": {
        1: (1265, 1435, 1595),
        2: (1570, 1780, 2000),
        3: (2065, 2325, 2585),
    },
    "Patterson": {
        1: (1360, 1535, 1715),
        2: (1710, 1920, 2160),
        3: (2275, 2560, 2870),
    },
    "Valley Ridge": {
        1: (1360, 1535, 1715),
        2: (1710, 1920, 2160),
        3: (2275, 2560, 2870),
    },
    "Strathcona Park": {
        1: (1405, 1595, 1780),
        2: (1760, 2000, 2235),
        3: (2375, 2685, 3050),
    },
    "Christie Park": {
        1: (1405, 1595, 1780),
        2: (1760, 2000, 2235),
        3: (2375, 2685, 3050),
    },
    "Garrison Green": {
        1: (1405, 1595, 1780),
        2: (1810, 2045, 2285),
        3: (2430, 2740, 3100),
    },
    "Currie Barracks": {
        1: (1500, 1705, 1920),
        2: (1905, 2140, 2425),
        3: (2585, 2945, 3410),
    },
    "Lincoln Park": {
        1: (1360, 1535, 1715),
        2: (1710, 1920, 2160),
        3: (2275, 2560, 2870),
    },
    # NORTHWEST communities
    "Arbour Lake": {
        1: (1160, 1315, 1460),
        2: (1420, 1610, 1805),
        3: (1920, 2165, 2405),
    },
    "Charleswood": {
        1: (1160, 1315, 1460),
        2: (1420, 1610, 1805),
        3: (1920, 2165, 2405),
    },
    "Citadel": {
        1: (1160, 1315, 1460),
        2: (1420, 1610, 1805),
        3: (1920, 2165, 2405),
    },
    "Collingwood": {
        1: (1185, 1340, 1485),
        2: (1445, 1635, 1830),
        3: (2020, 2240, 2480),
    },
    "Edgemont": {
        1: (1185, 1340, 1485),
        2: (1445, 1635, 1830),
        3: (2020, 2240, 2480),
    },
    "Hamptons": {
        1: (1200, 1375, 1530),
        2: (1480, 1675, 1890),
        3: (2115, 2375, 2645),
    },
    "Hawkwood": {
        1: (1185, 1340, 1485),
        2: (1445, 1635, 1830),
        3: (2020, 2240, 2480),
    },
    "Ranchlands": {
        1: (1115, 1270, 1415),
        2: (1375, 1565, 1760),
        3: (1875, 2115, 2355),
    },
    "Rocky Ridge": {
        1: (1185, 1345, 1500),
        2: (1460, 1660, 1875),
        3: (2065, 2305, 2575),
    },
    "Scenic Acres": {
        1: (1160, 1315, 1460),
        2: (1420, 1610, 1805),
        3: (1920, 2165, 2405),
    },
    "Silver Springs": {
        1: (1185, 1340, 1485),
        2: (1445, 1635, 1830),
        3: (2020, 2240, 2480),
    },
    "University District": {
        1: (1330, 1500, 1675),
        2: (1635, 1850, 2065),
        3: (2260, 2545, 2885),
    },

    # ── Northeast (NE) ────────────────────────────────────────────────────────
    "Saddle Ridge": {
        1: (1260, 1355, 1450),
        2: (1360, 1585, 1810),
        3: (1850, 2035, 2220),
    },
    "Cornerstone": {
        1: (1360, 1470, 1585),
        2: (1405, 1695, 1990),
        3: (2030, 2265, 2495),
    },
    "Skyview Ranch": {
        1: (1360, 1470, 1585),
        2: (1515, 1730, 1990),
        3: (2030, 2265, 2495),
    },
    "Livingston": {
        1: (1175, 1310, 1450),
        2: (1360, 1585, 1810),
        3: (1850, 2080, 2310),
    },
    "Redstone": {
        1: (995, 1175, 1360),
        2: (1270, 1540, 1810),
        3: (1850, 1990, 2125),
    },
    "Cityscape": {
        1: (1265, 1405, 1540),
        2: (1270, 1450, 1630),
        3: (2035, 2265, 2495),
    },
    "Falconridge": {
        1: (1155, 1300, 1450),
        2: (1450, 1675, 1900),
        3: (1755, 1920, 2080),
    },
    "Martindale": {
        1: (1175, 1310, 1450),
        2: (1360, 1540, 1720),
        3: (1755, 1895, 2035),
    },
    "Taradale": {
        1: (1175, 1310, 1450),
        2: (1360, 1540, 1720),
        3: (1755, 1895, 2035),
    },
    "Castleridge": {
        1: (1155, 1300, 1450),
        2: (1450, 1630, 1810),
        3: (1710, 1870, 2035),
    },
    "Rundle": {
        1: (1085, 1220, 1360),
        2: (1270, 1450, 1630),
        3: (1570, 1805, 2035),
    },
    "Pineridge": {
        1: (1085, 1220, 1360),
        2: (1270, 1450, 1630),
        3: (1570, 1805, 2035),
    },
    "Temple": {
        1: (1085, 1220, 1360),
        2: (1270, 1450, 1630),
        3: (1570, 1805, 2035),
    },

    # ── North Calgary ────────────────────────────────────────────────────────
    "Country Hills": {
        1: (1200, 1330, 1460),
        2: (1505, 1700, 1890),
        3: (2020, 2305, 2595),
    },
    "Country Hills Village": {
        1: (1200, 1330, 1460),
        2: (1505, 1700, 1890),
        3: (2020, 2305, 2595),
    },
    "Coventry Hills": {
        1: (1200, 1330, 1460),
        2: (1505, 1700, 1890),
        3: (2115, 2740, 3365),
        4: (2980, 3365, 3845),
    },
    "Beddington Heights": {
        1: (1285, 1420, 1545),
        2: (1460, 1680, 1805),
        3: (1770, 1945, 2115),
    },
    "Thorncliffe": {
        1: (1285, 1555, 1545),
        2: (1460, 1680, 1805),
        3: (1780, 1945, 2115),
    },
    "Huntington Hills": {
        1: (1115, 1245, 1375),
        2: (1335, 1525, 1720),
        3: (1730, 1920, 2115),
    },
    "Carrington": {
        1: (1375, 1500, 1630),
        2: (1720, 1890, 2065),
        3: (2115, 2355, 2595),
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# AIRDRIE — May 2026
# Sources: RentFaster, Zumper, Apartments.com
# ─────────────────────────────────────────────────────────────────────────────

AIRDRIE_RENT_DATA: Dict[str, Dict[int, Tuple[float, float, float]]] = {
    # City-wide fallback (used when community not found)
    "_default": {
        0: (945, 945, 945),
        1: (1155, 1245, 1290),
        2: (1410, 1420, 1430),
        3: (2000, 2065, 2130),
        4: (2400, 2740, 3995),
    },
    "Downtown Airdrie": {
        1: (1245, 1345, 1440),
        2: (1410, 1410, 1415),
        3: (2020, 2020, 2050),
    },
    "King's Heights": {
        1: (1635, 1810, 1990),
        2: (1525, 1605, 1685),
        3: (1905, 2205, 3005),
        4: (2500, 2750, 3005),
    },
    "Bayside": {
        2: (1605, 1905, 2290),
        3: (2365, 2460, 2550),
    },
    "South Point": {
        2: (1885, 1935, 1985),
        3: (2365, 2445, 2525),
    },
    "Cooper's Crossing": {
        1: (945, 945, 945),   # basement
        2: (1845, 1865, 1885),   # duplex
        3: (2505, 2505, 2505),   # house
    },
    "Luxstone": {
        3: (2275, 2640, 3005),
        4: (2730, 3005, 3275),
    },
    "Windsong": {
        2: (1605, 1765, 1925),
        3: (2000, 2230, 2460),
    },
    "Canals": {
        1: (1355, 1475, 1590),
        2: (1605, 1765, 1925),
        3: (1820, 2000, 2185),
    },
    "Morningside": {
        1: (1205, 1460, 1720),
        2: (1365, 1645, 1925),
    },
    "Woodside": {
        1: (945, 1075, 1205),
        2: (1205, 1365, 1525),
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# CHESTERMERE — May 2026
# Sources: RentFaster, Apartments.com, REW, Kijiji
# Note: thin market (6-26 active listings) — treat as directional
# ─────────────────────────────────────────────────────────────────────────────

CHESTERMERE_RENT_DATA: Dict[str, Dict[int, Tuple[float, float, float]]] = {
    "_default": {
        1: (1050, 1120, 1185),
        2: (1345, 1365, 1380),
        3: (1680, 1750, 1815),
        4: (2335, 2335, 2335),
    },
    "Dawson Landing": {
        1: (1190, 1190, 1190),
        2: (1395, 1395, 1395),
        3: (1560, 1645, 1725),
    },
    "Kinniburgh": {
        2: (1315, 1480, 1645),
        3: (1645, 1810, 1970),
    },
    "Chelsea": {
        2: (1685, 1685, 1685),
        3: (1645, 1725, 1810),
    },
    "South Shore": {
        3: (1685, 1705, 1720),
        4: (1970, 2135, 2300),
    },
    "Crystal Shores": {
        3: (1720, 1890, 2055),
        4: (2055, 2465, 2970),
    },
    "Westmere": {
        2: (985, 1725, 2460),
        3: (1560, 1810, 2055),
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# OKOTOKS — May 2026
# Sources: RentFaster, ApartmentHomeLiving, Apartments.com, Kijiji, RentCafe
# ─────────────────────────────────────────────────────────────────────────────

OKOTOKS_RENT_DATA: Dict[str, Dict[int, Tuple[float, float, float]]] = {
    "_default": {
        0: (1375, 1512, 1722),
        1: (1569, 1627, 1679),
        2: (1880, 1970, 2039),
        3: (2144, 2294, 2444),
        4: (2725, 2938, 3150),
    },
    "Drake Landing": {
        0: (1890, 2145, 3400),
        2: (915, 1405, 1895),
        3: (1800, 1900, 2000),
    },
    "Crystal Shores": {
        2: (1700, 1850, 2000),
        3: (2950, 2950, 2950),
    },
    "Cimarron": {
        3: (1800, 2100, 2400),
        4: (2400, 2700, 3000),
    },
    "Drake Landing Blvd Area": {
        3: (1800, 1900, 2000),
    },
    "Air Ranch": {
        3: (2200, 2600, 3000),
        4: (2800, 3200, 3600),
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# CITY ROUTER — maps property city to correct dataset
# ─────────────────────────────────────────────────────────────────────────────

CITY_RENT_MAP = {
    "calgary":     CALGARY_RENT_DATA,
    "airdrie":     AIRDRIE_RENT_DATA,
    "chestermere": CHESTERMERE_RENT_DATA,
    "okotoks":     OKOTOKS_RENT_DATA,
}

# Calgary-wide fallback by bedroom (used when community not found in Calgary table)
CALGARY_DEFAULT_BY_BEDROOM: Dict[int, Tuple[float, float, float]] = {
    # Nov 2026: RentFaster Calgary city averages (studio 1,344 / 1 bed 1,451 / 2 bed 1,824 / 3 bed 2,218 / 4+ bed 2,789)
    0: (1020, 1344, 1630),
    1: (1190, 1451, 1720),
    2: (1550, 1824, 2150),
    3: (1730, 2218, 2510),
    4: (2150, 2789, 3400),
}

# YoY rent change estimates by area type (April 2026 data)
YOY_CHANGE = {
    "inner_city":  -0.06,   # City Centre down ~6% YoY (liv.rent Apr 2026)
    "sw":          -0.05,   # SW down ~5%
    "nw":          -0.10,   # NW down ~10% (highest new supply)
    "se":          -0.08,   # SE net correction
    "ne":          -0.11,   # NE down ~11%
    "suburban":    -0.03,   # Airdrie/satellite cities softer but milder
    "default":     -0.07,
}

INNER_CITY_COMMUNITIES = {
    "Beltline", "Downtown East Village", "Downtown Commercial Core",
    "Downtown Calgary",
    "Eau Claire", "Mission", "Kensington", "Hillhurst", "Bridgeland",
    "Inglewood", "Ramsay", "Cliff Bungalow", "Chinatown",
    "Bankview", "Sunalta", "Lower Mount Royal", "Upper Mount Royal",
    "Crescent Heights", "Mount Pleasant", "Renfrew", "Tuxedo Park",
    "Altadore", "Marda Loop",
}

SW_COMMUNITIES = {
    "Garrison Woods", "South Calgary", "Erlton", "Parkhill", "Windsor Park",
    "Britannia", "Kingsland", "Haysboro", "Oakridge", "Braeside",
    "Glamorgan", "Lakeview", "Signal Hill", "Chinook Park", "Southwood",
    "Applewood Park",
    # SOUTH
    "Bridlewood", "Evergreen", "Shawnessy", "Sundance", "Somerset",
    "Midnapore", "Millrise", "Shawnee Slopes", "Canyon Meadows", "Acadia",
    "Cedarbrae", "Fairview", "Willow Park", "Lake Bonavista", "Woodbine",
    "Woodlands", "Palliser", "Pump Hill", "Yorkville", "Belmont", "Wolf Willow",
    # WEST
    "Aspen Woods", "Coach Hill", "Cougar Ridge", "Discovery Ridge",
    "Springbank Hill", "West Springs", "Glenbrook", "Glendale", "Rosscarrock",
    "Wildwood", "Patterson", "Valley Ridge", "Strathcona Park", "Christie Park",
    "Garrison Green", "Currie Barracks", "Lincoln Park",
}

NW_COMMUNITIES = {
    "Varsity", "Brentwood", "Dalhousie", "Bowness", "Montgomery",
    "Shaganappi",
    "Royal Oak", "Tuscany", "Sage Hill", "Evanston", "Nolan Hill",
    "Panorama Hills", "Sherwood", "Kincora", "Carrington",
    "Country Hills", "Country Hills Village", "Coventry Hills",
    "Beddington Heights", "Thorncliffe", "Huntington Hills",
    "Arbour Lake", "Charleswood", "Citadel", "Collingwood", "Edgemont",
    "Hamptons", "Hawkwood", "Ranchlands", "Rocky Ridge", "Scenic Acres",
    "Silver Springs", "University District",
}

SE_COMMUNITIES = {
    "Mahogany", "Auburn Bay", "Seton", "McKenzie Towne", "Cranston",
    "Copperfield", "New Brighton", "Legacy", "Walden", "Chaparral",
    "Quarry Park", "Douglasdale", "Riverbend", "Forest Lawn", "Albert Park",
    "Silverado",
}


def _nearest_community(lat: float, lng: float, known_communities: set) -> Optional[str]:
    """
    Given a lat/lng, find the closest Calgary community centroid
    that exists in known_communities (i.e. has rent data).
    Returns the community name string, or None if geocodes unavailable.
    """
    if not COMMUNITY_GEOCODES or not lat or not lng:
        return None

    best_name: Optional[str] = None
    best_dist = float("inf")

    for entry in COMMUNITY_GEOCODES.values():
        name = entry.get("name", "")
        if name not in known_communities:
            continue
        clat = entry.get("latitude")
        clng = entry.get("longitude")
        if clat is None or clng is None:
            continue
        # Euclidean distance on lat/lng is fine at city scale
        dist = math.sqrt((lat - clat) ** 2 + (lng - clng) ** 2)
        if dist < best_dist:
            best_dist = dist
            best_name = name

    return best_name


def _get_yoy(community: str) -> float:
    if community in INNER_CITY_COMMUNITIES:
        return YOY_CHANGE["inner_city"]
    if community in SW_COMMUNITIES:
        return YOY_CHANGE["sw"]
    if community in NW_COMMUNITIES:
        return YOY_CHANGE["nw"]
    if community in SE_COMMUNITIES:
        return YOY_CHANGE["se"]
    return YOY_CHANGE["default"]


class RentInsightService:

    def get_rent_estimate(
        self,
        community: str,
        bedrooms: int,
        property_type: str = "Apartment",
        square_footage: Optional[float] = None,
        city: str = "Calgary",
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
    ) -> RentInsightResponse:
        """
        Return rent range for a community + bedroom combo.
        Routes by city first, then community within that city.

        Fallback chain (Calgary):
          1. Exact community name match
          2. Proximity match via lat/lng centroid (if coords provided)
          3. City-wide bedroom average
        """
        community_normalized = community.strip().title()
        city_key = city.lower().strip()

        # Get the right city dataset
        city_data = CITY_RENT_MAP.get(city_key, CALGARY_RENT_DATA)
        community_data = city_data.get(community_normalized, {})
        proximity_used: Optional[str] = None

        # DDF often returns combined names such as "Bridgeland/Riverside".
        # If the full name is not in the table, try each part on its own.
        if not community_data:
            for part in re.split(r"\s*/\s*|\s+-\s+", community.strip()):
                part_norm = part.strip().title()
                if part_norm and city_data.get(part_norm):
                    community_normalized = part_norm
                    community_data = city_data[part_norm]
                    break

        # Try _default key for non-Calgary cities if community not found
        if not community_data and "_default" in city_data:
            community_data = city_data["_default"]
            found = False
        elif community_data:
            found = True
        else:
            # Calgary: try proximity fallback before giving up
            found = False
            if city_key == "calgary" and latitude and longitude:
                known = set(CALGARY_RENT_DATA.keys())
                nearest = _nearest_community(latitude, longitude, known)
                if nearest:
                    community_data = CALGARY_RENT_DATA.get(nearest, {})
                    proximity_used = nearest
            if not community_data:
                community_data = {}

        rent_range = community_data.get(bedrooms)

        if not rent_range:
            # Walk down bedroom count until we find data
            for bd in [bedrooms, max(0, bedrooms - 1), 2, 1]:
                if bd in community_data:
                    rent_range = community_data[bd]
                    break

        if not rent_range:
            rent_range = CALGARY_DEFAULT_BY_BEDROOM.get(bedrooms, (1400, 1800, 2200))

        low, avg, high = rent_range

        # Property type adjustments
        type_multipliers = {
            "House": 1.15,
            "Detached": 1.15,
            "Semi-Detached": 1.08,
            "Townhouse": 1.05,
            "Condo": 1.0,
            "Apartment": 1.0,
            "Basement Suite": 0.78,
        }
        multiplier = type_multipliers.get(property_type, 1.0)
        low = round(low * multiplier)
        avg = round(avg * multiplier)
        high = round(high * multiplier)

        # Square footage premium (above 1,200 sqft)
        if square_footage and square_footage > 1200:
            premium = min((square_footage - 1200) / 1000 * 0.08, 0.15)
            low = round(low * (1 + premium))
            avg = round(avg * (1 + premium))
            high = round(high * (1 + premium))

        yoy_community = proximity_used if proximity_used else community_normalized
        yoy = _get_yoy(yoy_community) if city_key == "calgary" else YOY_CHANGE["suburban"]

        if found:
            label = community_normalized
        elif proximity_used:
            label = f"{community_normalized or 'Unknown'} → {proximity_used} (nearest)"
        else:
            label = f"{community_normalized} (est.)" if community_normalized else "Calgary (city default)"

        return RentInsightResponse(
            community=label,
            bedrooms=bedrooms,
            property_type=property_type,
            avg_rent=float(avg),
            low_rent=float(low),
            high_rent=float(high),
            median_rent=float(round((low + high) / 2)),
            yoy_change_pct=round(yoy * 100, 1),
            sample_size=30 if found else 10,
            last_updated=RENT_DATA_VINTAGE,
            comparable_listings=[],
        )


# Singleton
rent_service = RentInsightService()
