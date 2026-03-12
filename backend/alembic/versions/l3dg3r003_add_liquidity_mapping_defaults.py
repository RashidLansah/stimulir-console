"""apply explicit ledger tax defaults for liquidity and control accounts

Revision ID: l3dg3r003
Revises: l3dg3r002
Create Date: 2026-03-12
"""

from alembic import op


revision = "l3dg3r003"
down_revision = "l3dg3r002"
branch_labels = None
depends_on = None


NO_VAT_CODES = (
    "1000",
    "1010",
    "1020",
    "1030",
    "1040",
    "1100",
    "1110",
    "1200",
    "1250",
    "1260",
    "1305",
    "1315",
    "1505",
    "2000",
    "2010",
    "2100",
    "2200",
    "2210",
    "2300",
    "2310",
    "2320",
    "2400",
    "3000",
    "3100",
    "3200",
    "3300",
)

PENDING_REVIEW_CODES = (
    "1300",
    "1310",
    "1500",
)


def upgrade() -> None:
    no_vat_values = ", ".join(f"'{code}'" for code in NO_VAT_CODES)
    pending_review_values = ", ".join(f"'{code}'" for code in PENDING_REVIEW_CODES)
    op.execute(
        f"""
        UPDATE accounts
        SET default_tax_code = 'UK_NO_VAT'
        WHERE default_tax_code IS NULL
          AND code IN ({no_vat_values})
        """
    )
    op.execute(
        f"""
        UPDATE accounts
        SET default_tax_code = 'UK_PENDING_REVIEW'
        WHERE default_tax_code IS NULL
          AND code IN ({pending_review_values})
        """
    )


def downgrade() -> None:
    no_vat_values = ", ".join(f"'{code}'" for code in NO_VAT_CODES)
    pending_review_values = ", ".join(f"'{code}'" for code in PENDING_REVIEW_CODES)
    op.execute(
        f"""
        UPDATE accounts
        SET default_tax_code = NULL
        WHERE default_tax_code = 'UK_NO_VAT'
          AND code IN ({no_vat_values})
        """
    )
    op.execute(
        f"""
        UPDATE accounts
        SET default_tax_code = NULL
        WHERE default_tax_code = 'UK_PENDING_REVIEW'
          AND code IN ({pending_review_values})
        """
    )
