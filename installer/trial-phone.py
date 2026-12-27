"""The phone's view: the gateway answers, everything else is closed."""
import socket
import sys


def reach(address, port):
    try:
        socket.create_connection((address, port), 2).close()
        return True
    except OSError:
        return False


results = {(a, p): reach(a, p) for a in ("10.55.0.1", sys.argv[1]) for p in (8080, 8081, 8003, 5556, 22)}
opened = [f"{a}:{p}" for (a, p), ok in results.items() if ok]
print("  phone reaches:", *opened)
sys.exit(opened != ["10.55.0.1:8080", "10.55.0.1:8081"])
