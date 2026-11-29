"""Run the ordinary pytest suite with uvloop on Unix development environments."""

import asyncio
import sys

import pytest
import uvloop

if __name__ == "__main__":
    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
    raise SystemExit(pytest.main(sys.argv[1:]))
