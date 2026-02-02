"""Script to initialize rescue hotline data in the database.

This script seeds rescue hotlines from hardcoded data.
Note: The main application also seeds from hotlines_seed.json automatically on startup.

Usage:
    cd backend && uv run python scripts/init_rescue_data.py
"""

import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.database import SessionLocal, sync_engine
from app.models import RescueHotline, Base

# Ensure table exists
Base.metadata.create_all(bind=sync_engine)

NATIONAL_HOTLINES = [
    {"province": "Toàn quốc", "phone": "112", "agency": "Yêu cầu cứu trợ, tìm kiếm cứu nạn"},
    {"province": "Toàn quốc", "phone": "113", "agency": "Cảnh sát phản ứng nhanh"},
    {"province": "Toàn quốc", "phone": "114", "agency": "Phòng cháy chữa cháy & Cứu nạn"},
    {"province": "Toàn quốc", "phone": "115", "agency": "Cấp cứu y tế"},
]

PROVINCE_HOTLINES = [
    {"province": "TP. Hà Nội", "phone": "0243.3824.507", "agency": "Ban CM PCTT & TKCN"},
    {"province": "TP. Hồ Chí Minh", "phone": "0283.8293.134", "agency": "Ban CM PCTT & TKCN"},
    {"province": "TP. Đà Nẵng", "phone": "0236.3822.131", "agency": "Ban CM PCTT & TKCN"},
    {"province": "TP. Cần Thơ", "phone": "0292.3820.536", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Quảng Ninh", "phone": "0203.3835.549", "agency": "Ban CM PCTT & TKCN"},
    {"province": "TP. Hải Phòng", "phone": "0225.3842.124", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Thanh Hóa", "phone": "0237.3852.126", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Nghệ An", "phone": "0238.3844.755", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Hà Tĩnh", "phone": "0239.3855.514", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Quảng Trị", "phone": "0233.3852.144", "agency": "Ban CM PCTT & TKCN"},
    {"province": "TP. Huế", "phone": "0234.3823.116", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Quảng Ngãi", "phone": "0255.3822.124", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Gia Lai", "phone": "0269.3824.134", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Khánh Hòa", "phone": "0258.3822.131", "agency": "Ban CM PCTT & TKCN"},
    {"province": "Lào Cai", "phone": "0214.3820.124", "agency": "Ban CM PCTT"},
    {"province": "Sơn La", "phone": "0212.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Thái Nguyên", "phone": "0208.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Lạng Sơn", "phone": "0205.3870.124", "agency": "Ban CM PCTT"},
    {"province": "Tuyên Quang", "phone": "0207.3822.124", "agency": "Ban CM PCTT"},
    {"province": "Lai Châu", "phone": "0213.3876.124", "agency": "Ban CM PCTT"},
    {"province": "Điện Biên", "phone": "0215.3824.124", "agency": "Ban CM PCTT"},
    {"province": "Lâm Đồng", "phone": "0263.3822.134", "agency": "Ban CM PCTT"},
    {"province": "Đắk Lắk", "phone": "0262.3852.134", "agency": "Ban CM PCTT"},
    {"province": "Cà Mau", "phone": "0290.3831.134", "agency": "Ban CM PCTT"},
    {"province": "Cao Bằng", "phone": "0206.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Phú Thọ", "phone": "0210.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Bắc Ninh", "phone": "0222.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Hưng Yên", "phone": "0221.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Ninh Bình", "phone": "0229.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Tây Ninh", "phone": "0276.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Đồng Tháp", "phone": "0277.3852.124", "agency": "Ban CM PCTT"},
    {"province": "An Giang", "phone": "0296.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Vĩnh Long", "phone": "0270.3852.124", "agency": "Ban CM PCTT"},
    {"province": "Đồng Nai", "phone": "0251.3852.124", "agency": "Ban CM PCTT"},
]


def init_data():
    """Initialize rescue hotline data in the database."""
    db = SessionLocal()

    print("Clearing existing Rescue data...")
    db.query(RescueHotline).delete()
    db.commit()

    print("Initializing Rescue data...")
    # Add National Hotlines
    for item in NATIONAL_HOTLINES:
        hotline = RescueHotline(
            province=item["province"],
            phone=item["phone"],
            agency=item["agency"],
            address="Liên hệ khẩn cấp toàn quốc",
        )
        db.add(hotline)

    # Add Province Hotlines
    for item in PROVINCE_HOTLINES:
        hotline = RescueHotline(
            province=item["province"],
            phone=item["phone"],
            agency=item["agency"],
            address=f"Trụ sở {item['agency']} - {item['province']}",
        )
        db.add(hotline)

    db.commit()
    print(f"Rescue data initialized successfully. Added {len(NATIONAL_HOTLINES) + len(PROVINCE_HOTLINES)} hotlines.")
    db.close()


if __name__ == "__main__":
    init_data()
