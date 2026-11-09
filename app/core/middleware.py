from starlette.middleware.gzip import GZipMiddleware


class SelectiveGZipMiddleware(GZipMiddleware):
    compressed_asset_suffixes = (
        ".webp",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".avif",
    )

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "").lower()

        if (
            scope["type"] == "http"
            and path.startswith("/static/images/")
            and path.endswith(self.compressed_asset_suffixes)
        ):
            await self.app(scope, receive, send)
            return

        await super().__call__(scope, receive, send)
