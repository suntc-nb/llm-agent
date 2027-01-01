import time

from llm_app.core.metrics import METRICS, Metrics


class MetricsMiddleware:
    def __init__(self, app, metrics: Metrics = METRICS) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope, receive, send) -> None:
        if scope['type'] != 'http' or scope.get('path') == '/metrics':
            await self.app(scope, receive, send)
            return

        status_code = 500
        started = time.perf_counter()

        async def send_wrapper(message) -> None:
            nonlocal status_code
            if message['type'] == 'http.response.start':
                status_code = message['status']
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - started

            method = scope.get('method', 'UNKNOWN')
            route = scope.get('route')
            path = getattr(route, 'path', 'unmatched')

            self.metrics.http_requests.labels(
                method=method, path=path, status=str(status_code)
            ).inc()

            self.metrics.http_request_duration.labels(method=method, path=path).observe(duration)
