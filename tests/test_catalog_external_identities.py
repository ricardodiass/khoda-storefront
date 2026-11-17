import importlib.util
import uuid
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.catalog.models import (
    Brand,
    BrandExternalIdentity,
    Category,
    CategoryExternalIdentity,
    Product,
    ProductExternalIdentity,
    ProductVariant,
    ProductVariantExternalIdentity,
)
from app.modules.supplier_compliance.models import ProductSupplier


@pytest.fixture
def database():
    engine = create_engine("sqlite:///:memory:")
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )
    Brand.__table__.create(engine)
    Category.__table__.create(engine)
    Product.__table__.create(engine)
    ProductVariant.__table__.create(engine)
    BrandExternalIdentity.__table__.create(engine)
    CategoryExternalIdentity.__table__.create(engine)
    ProductExternalIdentity.__table__.create(engine)
    ProductVariantExternalIdentity.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def _create_catalog_entity(database, entity_type, suffix):
    brand = Brand(name=f"Marca {suffix}", slug=f"marca-{suffix}")
    category = Category(name=f"Categoria {suffix}", slug=f"categoria-{suffix}")
    product = Product(
        name=f"Produto {suffix}",
        slug=f"produto-{suffix}",
        brand=brand,
        category=category,
    )
    database.add(product)
    database.flush()

    if entity_type == "product":
        return product

    variant = ProductVariant(
        product=product,
        sku=f"SKU-{suffix.upper()}",
        size_system="BR",
        size_value=42,
        color="Preto",
        price=100,
    )
    database.add(variant)
    database.flush()
    return variant


@pytest.mark.parametrize(
    ("entity_type", "identity_type", "relationship_name"),
    [
        (Brand, BrandExternalIdentity, "brand"),
        (Category, CategoryExternalIdentity, "category"),
    ],
)
def test_external_identity_creation_preserves_local_uuid(
    database, entity_type, identity_type, relationship_name
):
    entity = entity_type(name="Nome inicial", slug="nome-inicial")
    database.add(entity)
    database.flush()
    local_id = entity.id
    identity = identity_type(
        source_system="khoda-admin", source_id="00123", **{relationship_name: entity}
    )

    database.add(identity)
    database.commit()

    assert entity.id == local_id
    assert identity.id is not None
    assert identity.source_id == "00123"
    assert identity.created_at is not None
    assert identity in entity.external_identities


@pytest.mark.parametrize(
    ("entity_type", "identity_type", "relationship_name"),
    [
        (Brand, BrandExternalIdentity, "brand"),
        (Category, CategoryExternalIdentity, "category"),
    ],
)
def test_identity_uniqueness_and_multiple_sources(
    database, entity_type, identity_type, relationship_name
):
    entity = entity_type(name="Exemplo", slug="exemplo")
    database.add(entity)
    database.flush()
    database.add_all(
        [
            identity_type(
                source_system="khoda-admin",
                source_id="123",
                **{relationship_name: entity},
            ),
            identity_type(
                source_system="outro-sistema",
                source_id="123",
                **{relationship_name: entity},
            ),
        ]
    )
    database.commit()

    duplicate_external_pair = identity_type(
        source_system="khoda-admin",
        source_id="123",
        **{relationship_name: entity},
    )
    database.add(duplicate_external_pair)
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="456",
            **{relationship_name: entity},
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("entity_type", "identity_type", "relationship_name"),
    [
        (Brand, BrandExternalIdentity, "brand"),
        (Category, CategoryExternalIdentity, "category"),
    ],
)
def test_external_identity_pair_is_unique_across_different_entities(
    database, entity_type, identity_type, relationship_name
):
    first_entity = entity_type(name="Primeira", slug="primeira")
    second_entity = entity_type(name="Segunda", slug="segunda")
    database.add_all([first_entity, second_entity])
    database.flush()
    assert first_entity.id != second_entity.id

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="123",
            **{relationship_name: first_entity},
        )
    )
    database.commit()

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="123",
            **{relationship_name: second_entity},
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("entity_type", "identity_type", "relationship_name"),
    [
        (Brand, BrandExternalIdentity, "brand"),
        (Category, CategoryExternalIdentity, "category"),
    ],
)
@pytest.mark.parametrize(
    ("source_system", "source_id"),
    [
        ("", "1"),
        ("   ", "1"),
        ("KHODA-ADMIN", "1"),
        ("khoda-admin ", "1"),
        ("khoda-admin", "  "),
    ],
)
def test_identity_rejects_noncanonical_or_empty_identifiers(
    database, entity_type, identity_type, relationship_name, source_system, source_id
):
    entity = entity_type(name="Exemplo", slug="exemplo")
    database.add(entity)
    database.flush()
    database.add(
        identity_type(
            source_system=source_system,
            source_id=source_id,
            **{relationship_name: entity},
        )
    )

    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("entity_type", "identity_type", "relationship_name"),
    [
        (Brand, BrandExternalIdentity, "brand"),
        (Category, CategoryExternalIdentity, "category"),
    ],
)
def test_identity_foreign_key_and_parent_delete_are_restricted(
    database, entity_type, identity_type, relationship_name
):
    missing_id = uuid.uuid4()
    database.add(
        identity_type(
            **{
                f"{relationship_name}_id": missing_id,
                "source_system": "khoda-admin",
                "source_id": "9",
            }
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()

    entity = entity_type(name="Com vínculo", slug="com-vinculo")
    identity = identity_type(source_system="khoda-admin", source_id="10")
    setattr(identity, relationship_name, entity)
    database.add_all([entity, identity])
    database.commit()
    database.delete(entity)

    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("entity_type", "identity_type", "relationship_name"),
    [
        (Brand, BrandExternalIdentity, "brand"),
        (Category, CategoryExternalIdentity, "category"),
    ],
)
def test_external_resolution_survives_renaming(
    database, entity_type, identity_type, relationship_name
):
    entity = entity_type(name="Antes", slug="antes")
    identity = identity_type(source_system="khoda-admin", source_id="77")
    setattr(identity, relationship_name, entity)
    database.add_all([entity, identity])
    database.commit()
    local_id = entity.id

    entity.name = "Depois"
    entity.slug = "depois"
    database.commit()

    resolved = database.scalar(
        select(identity_type).where(
            identity_type.source_system == "khoda-admin",
            identity_type.source_id == "77",
        )
    )
    assert getattr(resolved, f"{relationship_name}_id") == local_id
    assert getattr(resolved, relationship_name).name == "Depois"


def test_external_identity_models_are_registered_in_metadata():
    from app.core.database import Base

    assert "brand_external_identities" in Base.metadata.tables
    assert "category_external_identities" in Base.metadata.tables
    assert ProductSupplier.__tablename__ == "product_suppliers"


def test_migration_upgrade_and_downgrade_preserve_existing_entities():
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "9c3f7a1d2b60_add_catalog_external_identities.py"
    )
    spec = importlib.util.spec_from_file_location(
        "external_identity_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE brands (id CHAR(32) PRIMARY KEY, "
            "name VARCHAR(120), slug VARCHAR(140))"
        )
        connection.exec_driver_sql(
            "CREATE TABLE categories (id CHAR(32) PRIMARY KEY, "
            "name VARCHAR(120), slug VARCHAR(140))"
        )
        brand_id = uuid.uuid4().hex
        category_id = uuid.uuid4().hex
        connection.exec_driver_sql(
            "INSERT INTO brands VALUES (?, ?, ?)", (brand_id, "Existing", "existing")
        )
        connection.exec_driver_sql(
            "INSERT INTO categories VALUES (?, ?, ?)",
            (category_id, "Calçados", "calcados"),
        )
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert set(inspect(connection).get_table_names()) >= {
            "brands",
            "categories",
            "brand_external_identities",
            "category_external_identities",
        }
        assert (
            connection.exec_driver_sql("SELECT id FROM brands").scalar_one() == brand_id
        )
        assert (
            connection.exec_driver_sql("SELECT id FROM categories").scalar_one()
            == category_id
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
        assert "brand_external_identities" not in inspect(connection).get_table_names()
        assert (
            "category_external_identities" not in inspect(connection).get_table_names()
        )
        assert (
            connection.exec_driver_sql("SELECT id FROM brands").scalar_one() == brand_id
        )
        assert (
            connection.exec_driver_sql("SELECT id FROM categories").scalar_one()
            == category_id
        )

    engine.dispose()


@pytest.mark.parametrize(
    ("kind", "identity_type", "relationship"),
    [
        ("product", ProductExternalIdentity, "product"),
        ("variant", ProductVariantExternalIdentity, "variant"),
    ],
)
def test_product_variant_identity_creation_and_uniqueness(
    database, kind, identity_type, relationship
):
    entity = _create_catalog_entity(database, kind, f"unique-{kind}")
    local_id = entity.id

    database.add_all(
        [
            identity_type(
                source_system="khoda-admin",
                source_id="external-001",
                **{relationship: entity},
            ),
            identity_type(
                source_system="outro-sistema",
                source_id="external-001",
                **{relationship: entity},
            ),
        ]
    )
    database.commit()

    assert entity.id == local_id
    assert len(entity.external_identities) == 2

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="external-002",
            **{relationship: entity},
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="external-001",
            **{relationship: entity},
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("kind", "identity_type", "relationship"),
    [
        ("product", ProductExternalIdentity, "product"),
        ("variant", ProductVariantExternalIdentity, "variant"),
    ],
)
def test_product_variant_external_id_cannot_map_to_two_entities(
    database, kind, identity_type, relationship
):
    first = _create_catalog_entity(database, kind, f"first-{kind}")
    second = _create_catalog_entity(database, kind, f"second-{kind}")

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="same-external-id",
            **{relationship: first},
        )
    )
    database.commit()

    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="same-external-id",
            **{relationship: second},
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("kind", "identity_type", "relationship"),
    [
        ("product", ProductExternalIdentity, "product"),
        ("variant", ProductVariantExternalIdentity, "variant"),
    ],
)
@pytest.mark.parametrize(
    ("source_system", "source_id"),
    [
        ("", "1"),
        ("   ", "1"),
        ("KHODA-ADMIN", "1"),
        ("khoda-admin ", "1"),
        ("khoda-admin", "  "),
    ],
)
def test_product_variant_identity_rejects_invalid_identifiers(
    database, kind, identity_type, relationship, source_system, source_id
):
    entity = _create_catalog_entity(database, kind, f"invalid-{kind}")
    database.add(
        identity_type(
            source_system=source_system,
            source_id=source_id,
            **{relationship: entity},
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("kind", "identity_type", "relationship"),
    [
        ("product", ProductExternalIdentity, "product"),
        ("variant", ProductVariantExternalIdentity, "variant"),
    ],
)
def test_product_variant_identity_restricts_missing_and_deleted_parent(
    database, kind, identity_type, relationship
):
    database.add(
        identity_type(
            **{
                f"{relationship}_id": uuid.uuid4(),
                "source_system": "khoda-admin",
                "source_id": "missing-parent",
            }
        )
    )
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()

    entity = _create_catalog_entity(database, kind, f"restricted-{kind}")
    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="existing-parent",
            **{relationship: entity},
        )
    )
    database.commit()

    database.delete(entity)
    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("kind", "identity_type", "relationship"),
    [
        ("product", ProductExternalIdentity, "product"),
        ("variant", ProductVariantExternalIdentity, "variant"),
    ],
)
def test_product_variant_external_resolution_survives_local_changes(
    database, kind, identity_type, relationship
):
    entity = _create_catalog_entity(database, kind, f"changed-{kind}")
    local_id = entity.id
    database.add(
        identity_type(
            source_system="khoda-admin",
            source_id="stable-external-id",
            **{relationship: entity},
        )
    )
    database.commit()

    if kind == "product":
        entity.name = "Produto renomeado"
        entity.slug = "produto-renomeado"
    else:
        entity.sku = "SKU-ALTERADO"
    database.commit()

    resolved = database.scalar(
        select(identity_type).where(
            identity_type.source_system == "khoda-admin",
            identity_type.source_id == "stable-external-id",
        )
    )
    assert getattr(resolved, f"{relationship}_id") == local_id
    if kind == "product":
        assert resolved.product.name == "Produto renomeado"
    else:
        assert resolved.variant.sku == "SKU-ALTERADO"


def test_product_and_variant_identity_models_are_registered_in_metadata():
    from app.core.database import Base

    assert "product_external_identities" in Base.metadata.tables
    assert "product_variant_external_identities" in Base.metadata.tables


def test_product_variant_identity_migration_upgrade_and_downgrade():
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "63dc3234c308_add_product_and_variant_external_.py"
    )
    spec = importlib.util.spec_from_file_location(
        "product_variant_identity_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE products (id CHAR(32) PRIMARY KEY)")
        connection.exec_driver_sql(
            "CREATE TABLE product_variants ("
            "id CHAR(32) PRIMARY KEY, "
            "product_id CHAR(32) NOT NULL REFERENCES products(id) ON DELETE CASCADE)"
        )

        product_id = uuid.uuid4().hex
        variant_id = uuid.uuid4().hex
        connection.exec_driver_sql(
            "INSERT INTO products (id) VALUES (?)", (product_id,)
        )
        connection.exec_driver_sql(
            "INSERT INTO product_variants (id, product_id) VALUES (?, ?)",
            (variant_id, product_id),
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        tables = set(inspect(connection).get_table_names())
        assert "product_external_identities" in tables
        assert "product_variant_external_identities" in tables

        product_fk = inspect(connection).get_foreign_keys("product_external_identities")
        variant_fk = inspect(connection).get_foreign_keys(
            "product_variant_external_identities"
        )
        assert product_fk[0]["options"]["ondelete"] == "RESTRICT"
        assert variant_fk[0]["options"]["ondelete"] == "RESTRICT"

        connection.exec_driver_sql(
            "INSERT INTO product_external_identities "
            "(id, product_id, source_system, source_id) VALUES (?, ?, ?, ?)",
            (uuid.uuid4().hex, product_id, "khoda-admin", "product-001"),
        )
        connection.exec_driver_sql(
            "INSERT INTO product_variant_external_identities "
            "(id, variant_id, source_system, source_id) VALUES (?, ?, ?, ?)",
            (uuid.uuid4().hex, variant_id, "khoda-admin", "variant-001"),
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        tables = set(inspect(connection).get_table_names())
        assert "product_external_identities" not in tables
        assert "product_variant_external_identities" not in tables
        assert (
            connection.exec_driver_sql("SELECT id FROM products").scalar_one()
            == product_id
        )
        assert (
            connection.exec_driver_sql("SELECT id FROM product_variants").scalar_one()
            == variant_id
        )

    engine.dispose()
