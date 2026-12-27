import argparse
import asyncio
import logging
import signal

from aiohttp import web

from . import config as configuration
from .controller import Controller
from .server import build, listen
from .service import Service


async def main():
    parser = argparse.ArgumentParser(prog="mandeye_gateway", description="Connects the phone app to mandeye_controller")
    parser.add_argument("--config", default="/etc/mandeye-gateway.toml")
    parser.add_argument("--demo", action="store_true", help="no scanner: play a simulated one")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = configuration.load(args.config)
    if args.demo:
        from .demo import DemoService
        service = DemoService(config)
    else:
        service = Service(config, Controller(config))
    await service.open()
    runner = web.AppRunner(build(service, config.token), access_log=None)
    await runner.setup()
    await web.SockSite(runner, listen(config.listen_address, config.listen_port)).start()
    logging.info("listening on %s:%d", config.listen_address, config.listen_port)
    stop = asyncio.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(s, stop.set)
    await stop.wait()
    await service.close()
    await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
