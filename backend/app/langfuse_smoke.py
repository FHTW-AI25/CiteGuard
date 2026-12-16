"""Send a single synthetic span to the configured LangFuse project."""

import os

from langfuse import Langfuse

DEFAULT_LANGFUSE_HOST = "https://cloud.langfuse.com"
SMOKE_SPAN_NAME = "citeguard.langfuse_smoke"


def main() -> None:
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    if not public_key or not secret_key:
        print("LangFuse tracing skipped because both project keys are required.")
        return

    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        base_url=os.getenv("LANGFUSE_HOST") or DEFAULT_LANGFUSE_HOST,
        sample_rate=1.0,
        tracing_enabled=True,
    )
    try:
        try:
            authenticated = client.auth_check()
        except Exception as exc:
            raise SystemExit(
                "LangFuse authentication failed. Check the endpoint and project keys."
            ) from exc
        if not authenticated:
            raise SystemExit("LangFuse authentication failed. Check the endpoint and project keys.")

        with client.start_as_current_observation(as_type="span", name=SMOKE_SPAN_NAME) as span:
            trace_id = span.trace_id
    finally:
        # Shutdown flushes pending spans before the process exits.
        client.shutdown()

    print(f"LangFuse smoke trace ID: {trace_id}. Check the project to confirm receipt.")


if __name__ == "__main__":
    main()
