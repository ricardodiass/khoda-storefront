from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "44e714c595c9"
down_revision = "7fe0a9fca0c7"
branch_labels = None
depends_on = None


CATEGORIES = [
    {
        "id": UUID("a1100000-0000-4000-8000-000000000001"),
        "name": "Calçados",
        "slug": "calcados",
        "description": "Tênis e calçados para acompanhar seu estilo.",
        "is_active": True,
    },
    {
        "id": UUID("a1100000-0000-4000-8000-000000000002"),
        "name": "Vestuário",
        "slug": "vestuario",
        "description": "Roupas para expressar sua identidade.",
        "is_active": True,
    },
    {
        "id": UUID("a1100000-0000-4000-8000-000000000003"),
        "name": "Acessórios",
        "slug": "acessorios",
        "description": "Acessórios e detalhes que complementam seu estilo.",
        "is_active": True,
    },
]


def upgrade() -> None:
    statement = sa.text(
        """
        INSERT INTO categories (
            id,
            name,
            slug,
            description,
            is_active
        )
        VALUES (
            :id,
            :name,
            :slug,
            :description,
            :is_active
        )
        ON CONFLICT (slug) DO NOTHING
        """
    )

    op.get_bind().execute(statement, CATEGORIES)


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            """
            DELETE FROM categories
            WHERE id IN (
                'a1100000-0000-4000-8000-000000000001',
                'a1100000-0000-4000-8000-000000000002',
                'a1100000-0000-4000-8000-000000000003'
            )
            """
        )
    )
