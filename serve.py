"""Entry point: a WebSocket server on $PORT that runs `harness.solve` per task."""

import harness
import taskbridge

if __name__ == "__main__":
  taskbridge.run(harness.solve)
