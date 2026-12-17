"""Check the configured Responses API with one small request and safe output."""

import sys

from app.services.openai_service import OpenAIServiceError, generate_text

SMOKE_PROMPT = "Reply with the single word OK."


def main() -> int:
    try:
        generate_text(SMOKE_PROMPT, max_output_tokens=256)
    except OpenAIServiceError as error:
        print(f"OpenAI connection check failed: {error}", file=sys.stderr)
        return 1
    print("OpenAI Responses API connection: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
