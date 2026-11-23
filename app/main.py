import mimetypes
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.csrf import get_or_create_csrf_token, set_csrf_cookie
from app.core.database import engine, get_db
from app.core.middleware import SelectiveGZipMiddleware
from app.modules.cart.routes import router as cart_router
from app.modules.catalog.integration_error_handlers import (
    register_integration_error_handlers,
)
from app.modules.catalog.integration_routes import (
    router as integration_catalog_router,
)
from app.modules.catalog.media_routes import router as media_router
from app.modules.catalog.storefront import (
    get_public_product,
    list_active_categories,
    list_public_products,
)

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.app_debug,
)

register_integration_error_handlers(app)

app.add_middleware(SelectiveGZipMiddleware, minimum_size=500)

mimetypes.add_type("image/webp", ".webp")


@app.middleware("http")
async def add_static_cache_headers(request: Request, call_next):
    response = await call_next(request)

    if request.url.path.startswith("/static/"):
        response.headers.setdefault(
            "Cache-Control",
            "public, max-age=3600, must-revalidate",
        )

    return response


app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

app.include_router(cart_router)
app.include_router(integration_catalog_router)
app.include_router(media_router)


@app.get("/", tags=["Storefront"], include_in_schema=False)
def storefront_home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context={"request": request},
    )


@app.get("/catalogo", tags=["Storefront"])
def catalog_page(
    request: Request,
    database: Annotated[Session, Depends(get_db)],
    categoria: str | None = None,
    busca: str | None = None,
    ordem: str = "recentes",
):
    allowed_orderings = {"recentes", "nome", "menor_preco", "maior_preco"}
    selected_order = ordem if ordem in allowed_orderings else "recentes"

    categories = list_active_categories(database)
    products = list_public_products(
        database,
        category_slug=categoria,
        search=busca,
        sort_by=selected_order,
    )

    return templates.TemplateResponse(
        request=request,
        name="catalog.html",
        context={
            "request": request,
            "categories": categories,
            "products": products,
            "selected_category": categoria,
            "search": busca,
            "selected_order": selected_order,
        },
    )


@app.get("/produto/{slug}", tags=["Storefront"])
def product_page(
    request: Request,
    slug: str,
    database: Annotated[Session, Depends(get_db)],
):
    result = get_public_product(database, slug)

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produto não encontrado.",
        )

    product, variants = result
    starting_price = min(variant.price for variant in variants)

    csrf_token, csrf_cookie_created = get_or_create_csrf_token(
        request,
        settings.csrf_secret_key.get_secret_value(),
    )

    response = templates.TemplateResponse(
        request=request,
        name="product.html",
        context={
            "request": request,
            "product": product,
            "variants": variants,
            "starting_price": starting_price,
            "csrf_token": csrf_token,
        },
    )

    if csrf_cookie_created:
        set_csrf_cookie(
            response,
            csrf_token,
            settings.app_environment == "production",
        )

    return response


@app.get(
    "/robots.txt",
    response_class=PlainTextResponse,
    tags=["SEO"],
    include_in_schema=False,
)
def robots_txt() -> str:
    return """User-agent: *
Allow: /
Disallow: /health
"""


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "khoda-storefront",
    }


@app.get(
    "/health/ready",
    tags=["Health"],
    status_code=status.HTTP_200_OK,
)
def readiness_check() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from exc

    return {
        "status": "ok",
        "database": "connected",
    }
