#!/usr/bin/env python3
"""
Launcher script for CubeSat HIL microservices.
Provides CLI interface to start and manage microservice components.
"""

import argparse
import logging
import signal
import sys
import time
import threading
from datetime import datetime
from typing import Dict, Optional, List
from dataclasses import dataclass

try:
    from colorama import init as colorama_init, Fore, Style
    colorama_init(autoreset=True)
    HAS_COLORAMA = True
except ImportError:
    HAS_COLORAMA = False


@dataclass
class ServiceInfo:
    """Information about a running service."""
    name: str
    component_class: any
    config_class: any
    thread: Optional[threading.Thread] = None
    instance: Optional[object] = None
    running: bool = False


LOG_COLORS = {
    "DEBUG": Fore.CYAN if HAS_COLORAMA else "",
    "INFO": Fore.GREEN if HAS_COLORAMA else "",
    "WARNING": Fore.YELLOW if HAS_COLORAMA else "",
    "ERROR": Fore.RED if HAS_COLORAMA else "",
    "CRITICAL": Fore.MAGENTA if HAS_COLORAMA else "",
    "RESET": Style.RESET_ALL if HAS_COLORAMA else "",
}


class ColoredFormatter(logging.Formatter):
    """Custom formatter with colored output."""
    
    def format(self, record):
        if HAS_COLORAMA:
            levelname = record.levelname
            if levelname in LOG_COLORS:
                record.levelname = (
                    f"{LOG_COLORS[levelname]}{levelname}"
                    f"{LOG_COLORS['RESET']}"
                )
        return super().format(record)


class ServiceManager:
    """
    Manages lifecycle of microservice components.
    Handles startup, shutdown, and signal propagation.
    """
    
    def __init__(self):
        self._services: Dict[str, ServiceInfo] = {}
        self._running_services: List[str] = []
        self._lock = threading.Lock()
        self._shutdown_event = threading.Event()
        
        self._setup_signal_handlers()
    
    def _setup_signal_handlers(self) -> None:
        """Setup shutdown signal handlers."""
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _signal_handler(self, signum: int, frame) -> None:
        """Handle shutdown signals."""
        self._shutdown()
    
    def _shutdown(self) -> None:
        """Shutdown all running services."""
        print(f"\n{LOG_COLORS['WARNING']}Shutting down services...{LOG_COLORS['RESET']}")
        self._shutdown_event.set()
        
        with self._lock:
            for name in list(self._running_services):
                self.stop_service(name)
        
        print(f"{LOG_COLORS['INFO']}All services stopped.{LOG_COLORS['RESET']}")
    
    def register_service(
        self,
        name: str,
        component_class: any,
        config_class: any
    ) -> None:
        """Register a service with the manager."""
        self._services[name] = ServiceInfo(
            name=name,
            component_class=component_class,
            config_class=config_class,
        )
    
    def start_service(self, name: str, **kwargs) -> bool:
        """Start a specific service."""
        if name not in self._services:
            print(f"{LOG_COLORS['ERROR']}Unknown service: {name}{LOG_COLORS['RESET']}")
            return False
        
        service = self._services[name]
        
        if service.running:
            print(f"{LOG_COLORS['WARNING']}Service already running: {name}{LOG_COLORS['RESET']}")
            return True
        
        try:
            config = service.config_class(**kwargs)
            service.instance = service.component_class(config)
            
            service.thread = threading.Thread(
                target=self._run_service,
                args=(name,),
                daemon=True
            )
            service.thread.start()
            
            with self._lock:
                service.running = True
                self._running_services.append(name)
            
            print(
                f"{LOG_COLORS['INFO']}[{datetime.now():%H:%M:%S}] "
                f"Started: {name}{LOG_COLORS['RESET']}"
            )
            return True
            
        except Exception as e:
            print(f"{LOG_COLORS['ERROR']}Failed to start {name}: {e}{LOG_COLORS['RESET']}")
            return False
    
    def _run_service(self, name: str) -> None:
        """Run a service with exception handling."""
        try:
            self._services[name].instance.run()
        except Exception as e:
            print(f"{LOG_COLORS['ERROR']}Service {name} crashed: {e}{LOG_COLORS['RESET']}")
        finally:
            with self._lock:
                self._services[name].running = False
                if name in self._running_services:
                    self._running_services.remove(name)
    
    def stop_service(self, name: str) -> bool:
        """Stop a specific service."""
        if name not in self._services:
            return False
        
        service = self._services[name]
        
        if not service.running:
            return True
        
        try:
            if hasattr(service.instance, "disconnect"):
                service.instance.disconnect()
            if hasattr(service.instance, "stop"):
                service.instance.stop()
            
            with self._lock:
                service.running = False
                if name in self._running_services:
                    self._running_services.remove(name)
            
            print(
                f"{LOG_COLORS['INFO']}[{datetime.now():%H:%M:%S}] "
                f"Stopped: {name}{LOG_COLORS['RESET']}"
            )
            return True
            
        except Exception as e:
            print(f"{LOG_COLORS['ERROR']}Error stopping {name}: {e}{LOG_COLORS['RESET']}")
            return False
    
    def get_running_services(self) -> List[str]:
        """Get list of running service names."""
        return list(self._running_services)
    
    def wait_for_shutdown(self) -> None:
        """Wait for shutdown signal."""
        self._shutdown_event.wait()


def setup_logging(verbose: bool = False) -> None:
    """Setup logging configuration."""
    level = logging.DEBUG if verbose else logging.INFO
    
    handler = logging.StreamHandler()
    handler.setFormatter(
        ColoredFormatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S"
        )
    )
    
    logging.basicConfig(
        level=level,
        handlers=[handler]
    )


def import_services():
    """Import service classes from microservices package."""
    try:
        from .config import (
            BrokerConfig, OBCConfig, OrbitalConfig, 
            GroundStationConfig, VisualizerConfig, OrbitalVisualizerConfig
        )
        from .comms_broker import CommsBroker
        from .obc_sim import OBCSimulator
        from .orbital_sim import OrbitalSimulator
        from .gs_server import GroundStationServer
        
        return {
            "broker": (CommsBroker, BrokerConfig),
            "obc": (OBCSimulator, OBCConfig),
            "orbital": (OrbitalSimulator, OrbitalConfig),
            "gs": (GroundStationServer, GroundStationConfig),
            "viewer": (None, VisualizerConfig),
        }
    except ImportError as e:
        print(f"Error importing services: {e}")
        sys.exit(1)


def main():
    """Main entry point for the launcher."""
    parser = argparse.ArgumentParser(
        description="CubeSat HIL Microservices Launcher",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --all              Start all microservices
  %(prog)s --broker          Start only the message broker
  %(prog)s --obc --orbital    Start OBC simulator and orbital propagator
  %(prog)s --gs              Start ground station server
  %(prog)s --all -v          Start all with verbose logging
        """
    )
    
    parser.add_argument(
        "--all",
        action="store_true",
        help="Start all microservices"
    )
    parser.add_argument(
        "--broker",
        action="store_true",
        help="Start the message broker"
    )
    parser.add_argument(
        "--obc",
        action="store_true",
        help="Start the OBC simulator"
    )
    parser.add_argument(
        "--orbital",
        action="store_true",
        help="Start the orbital propagator"
    )
    parser.add_argument(
        "--gs",
        action="store_true",
        help="Start the ground station server"
    )
    parser.add_argument(
        "--viewer",
        action="store_true",
        help="Start the 2D orbital viewer (arcade)"
    )
    parser.add_argument(
        "--viewer3d",
        action="store_true",
        help="Start the 3D orbital viewer (pyvista)"
    )
    parser.add_argument(
        "--viewer3d-port",
        type=int,
        default=8050,
        help="Port for the 3D orbital viewer (default: 8050)"
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging"
    )
    parser.add_argument(
        "--broker-port",
        type=int,
        default=5555,
        help="Broker port (default: 5555)"
    )
    parser.add_argument(
        "--broker-host",
        type=str,
        default="127.0.0.1",
        help="Broker host (default: 127.0.0.1)"
    )
    
    args = parser.parse_args()
    
    if not any([args.all, args.broker, args.obc, args.orbital, args.gs, args.viewer, args.viewer3d]):
        parser.print_help()
        sys.exit(1)
    
    setup_logging(args.verbose)
    logger = logging.getLogger("launcher")
    
    services = import_services()
    manager = ServiceManager()
    
    for name, (component_class, config_class) in services.items():
        manager.register_service(name, component_class, config_class)
    
    to_start = []
    if args.all:
        to_start = ["broker", "orbital", "obc", "gs"]
        if args.viewer3d:
            to_start.append("viewer3d")
        elif args.viewer:
            to_start.append("viewer")
    else:
        if args.broker:
            to_start.append("broker")
        if args.obc:
            to_start.append("obc")
        if args.orbital:
            to_start.append("orbital")
        if args.gs:
            to_start.append("gs")
        if args.viewer:
            to_start.append("viewer")
        if args.viewer3d:
            to_start.append("viewer3d")
    
    if "broker" in to_start:
        manager.start_service(
            "broker",
            host="0.0.0.0",
            port=args.broker_port
        )
        time.sleep(1)
    
    if "orbital" in to_start:
        manager.start_service(
            "orbital",
            broker_host=args.broker_host,
            broker_port=args.broker_port
        )
    
    if "obc" in to_start:
        manager.start_service(
            "obc",
            broker_host=args.broker_host,
            broker_port=args.broker_port
        )
    
    if "gs" in to_start:
        manager.start_service(
            "gs",
            broker_host=args.broker_host,
            broker_port=args.broker_port
        )
    
    if "viewer" in to_start:
        import arcade
        from .orbital_viewer import OrbitalViewer
        from .config import OrbitalVisualizerConfig
        config = OrbitalVisualizerConfig(
            broker_host=args.broker_host,
            broker_port=args.broker_port
        )
        window = OrbitalViewer(config)
        arcade.run()
        return
    
    if "viewer3d" in to_start:
        from .orbital_visualizer_3d import OrbitalVisualizer3D
        visualizer = OrbitalVisualizer3D(
            broker_host=args.broker_host,
            broker_port=args.broker_port,
            viewer_port=args.viewer3d_port
        )
        visualizer.run()
        return
    
    if to_start:
        print(f"\n{LOG_COLORS['INFO']}{'='*50}")
        print(f"  CubeSat HIL Microservices")
        print(f"  Running: {', '.join(manager.get_running_services())}")
        print(f"{'='*50}{LOG_COLORS['RESET']}\n")
        
        try:
            manager.wait_for_shutdown()
        except KeyboardInterrupt:
            manager._shutdown()


if __name__ == "__main__":
    main()
