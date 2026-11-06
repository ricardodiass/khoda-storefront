from sqlalchemy import UniqueConstraint, Uuid

from app.core.database import Base
from app.modules.authentication.models import Role, User, UserRole


def test_authentication_tables_are_registered():
    assert "users" in Base.metadata.tables
    assert "roles" in Base.metadata.tables
    assert "user_roles" in Base.metadata.tables


def test_user_uses_uuid_and_password_hash():
    assert isinstance(User.__table__.c.id.type, Uuid)
    assert "password_hash" in User.__table__.columns
    assert "password" not in User.__table__.columns


def test_user_email_has_unique_and_lowercase_constraints():
    constraints = {item.name for item in User.__table__.constraints}

    assert "uq_users_email" in constraints
    assert "ck_users_email_lowercase" in constraints


def test_role_code_has_unique_constraint():
    constraints = {item.name for item in Role.__table__.constraints}

    assert "uq_roles_code" in constraints
    assert "ck_roles_code_lowercase" in constraints


def test_user_role_prevents_duplicate_assignments():
    constraints = [
        item
        for item in UserRole.__table__.constraints
        if isinstance(item, UniqueConstraint)
    ]

    assert any(
        {column.name for column in item.columns} == {"user_id", "role_id"}
        for item in constraints
    )


def test_user_role_has_foreign_keys():
    foreign_keys = {item.target_fullname for item in UserRole.__table__.foreign_keys}

    assert "users.id" in foreign_keys
    assert "roles.id" in foreign_keys
