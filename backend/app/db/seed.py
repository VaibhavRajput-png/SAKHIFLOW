"""Idempotent seed script for SakhiFlow demo data (1 SHG, 15 members, 1 buyer, 500-bag order)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import UserRole, hash_pin
from app.db.models import SHG, AppUser, Buyer, Member, Order, OrderLine, Phone
from app.db.session import SessionLocal
from app.ledger import ConsentLevel, LedgerEventInput, LedgerEventType, append

DEMO_MEMBERS = [
    ("Sunita Devi", "leader", "hi", "whatsapp", 20, ["stitching", "printing", "qa"], False, False),
    ("Kavita Sharma", "member", "hi", "whatsapp", 15, ["stitching", "printing"], False, False),
    ("Meena Kumari", "member", "hi", "whatsapp", 15, ["stitching"], False, False),
    ("Rekha Patel", "member", "hi", "whatsapp", 15, ["stitching", "printing"], True, False),
    ("Pooja Yadav", "member", "hi", "whatsapp", 15, ["stitching"], False, False),
    ("Asha Verma", "member", "hi", "keypad", 15, ["stitching", "printing"], False, True),
    ("Sita Rani", "member", "hi", "keypad", 15, ["stitching"], True, False),
    ("Geeta Bai", "member", "hi", "keypad", 15, ["stitching"], False, False),
    ("Lakshmi Gowda", "member", "kn", "whatsapp", 15, ["stitching", "printing"], False, False),
    ("Anitha Kulkarni", "member", "kn", "whatsapp", 15, ["stitching"], False, False),
    ("Deepa Patil", "member", "kn", "keypad", 15, ["stitching", "printing"], True, False),
    ("Manjula Naik", "member", "kn", "keypad", 15, ["stitching"], False, False),
    ("Radha Joshi", "member", "hi", "none", 12, ["stitching"], False, True),
    ("Shanta Bai", "member", "kn", "none", 12, ["stitching"], False, True),
    ("Nirmala Devi", "member", "hi", "none", 12, ["stitching"], True, True),
]


def seed_database(db: Session) -> dict[str, str]:
    """Seed one SHG with 15 members, one buyer, app users, and one 500-bag order."""
    existing_shg = db.scalar(select(SHG).where(SHG.name == "Pragati Mahila SHG"))
    if existing_shg is not None:
        order = db.scalar(select(Order).where(Order.shg_id == existing_shg.id))
        return {
            "shg_id": existing_shg.id,
            "order_id": order.id if order else "",
            "status": "exists",
        }

    shg = SHG(
        name="Pragati Mahila SHG",
        village="Dharwad Rural",
        district="Dharwad",
        state="Karnataka",
        primary_language="hi",
    )
    db.add(shg)
    db.flush()

    pin_hash = hash_pin("1234")
    members: list[Member] = []
    for idx, (name, role, lang, pref, cap, skills, is_hh, is_shared) in enumerate(
        DEMO_MEMBERS, start=1
    ):
        m = Member(
            shg_id=shg.id,
            name=name,
            role_in_shg=role,
            language=lang,
            channel_preference=pref,
            daily_capacity=cap,
            skills=skills,
            availability_days=14,
            current_load=0,
            pin_hash=pin_hash,
        )
        db.add(m)
        db.flush()
        members.append(m)

        phone_num = f"+9198000000{idx:02d}"
        db.add(
            Phone(
                shg_id=shg.id,
                member_id=m.id,
                phone_number=phone_num,
                is_household=is_hh,
                is_shared=is_shared,
                label="shared_shg" if is_shared else ("household" if is_hh else "personal"),
            )
        )

    buyer = Buyer(
        name="GreenEarth Retail",
        contact_phone="+919900000001",
        organization="GreenEarth Eco Goods Pvt Ltd",
        gstin="29AABCG1234F1Z5",
    )
    db.add(buyer)
    db.flush()

    # Seed AppUsers for all roles
    users = [
        AppUser(
            phone_number="+919800000001",
            name="Sunita Devi (Leader)",
            role=UserRole.LEADER.value,
            shg_id=shg.id,
            member_id=members[0].id,
        ),
        AppUser(
            phone_number="+919800000002",
            name="Kavita Sharma (Member)",
            role=UserRole.MEMBER.value,
            shg_id=shg.id,
            member_id=members[1].id,
        ),
        AppUser(
            phone_number="+919900000001",
            name="GreenEarth Buyer",
            role=UserRole.BUYER.value,
            shg_id=shg.id,
        ),
        AppUser(
            phone_number="+919700000001",
            name="Federation Supervisor",
            role=UserRole.FEDERATION.value,
            shg_id=shg.id,
        ),
        AppUser(
            phone_number="+919600000001",
            name="Platform Admin",
            role=UserRole.ADMIN.value,
            shg_id=shg.id,
        ),
    ]
    db.add_all(users)
    db.flush()

    order = Order(
        shg_id=shg.id,
        buyer_id=buyer.id,
        title="500 Organic Cotton Tote Bags",
        status="draft",
        deadline_days=14,
        agreed_price_paise=6_500_000,
    )
    db.add(order)
    db.flush()

    db.add(
        OrderLine(
            order_id=order.id,
            sku="COTTON-TOTE-500",
            description="14oz Organic Cotton Tote Bag with Screen Print",
            quantity=500,
            unit_piece_rate_paise=5000,
            required_skill="stitching",
        )
    )
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=shg.id,
            order_id=order.id,
            event_type=LedgerEventType.ORDER_DRAFTED,
            payload={
                "order_id": order.id,
                "buyer_id": buyer.id,
                "title": order.title,
                "deadline_days": 14,
                "total_quantity": 500,
                "source_channel": "seed",
            },
            actor_id=users[0].id,
            consent_level=ConsentLevel.L1,
        ),
    )
    db.commit()
    return {"shg_id": shg.id, "order_id": order.id, "buyer_id": buyer.id, "status": "seeded"}


def main() -> None:
    """CLI entrypoint for `python -m app.db.seed`."""
    with SessionLocal() as db:
        result = seed_database(db)
        print(f"Seed complete: {result}")


if __name__ == "__main__":
    main()
